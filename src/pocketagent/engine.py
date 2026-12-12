"""Shared sequential decisions. Only this side of the model boundary changes state."""
from __future__ import annotations

import math
import time
from typing import Annotated

from pydantic import Field, ValidationError

from .context import build
from .documents import Corpus, short_id
from .memory import Recall, recall
from .model import FormatError, ModelError, Overflow
from .paths import PocketError, checked_path
from .recovery import recover
from .publication import draft_bytes, pending_claim, record_claim_review, request_review, require, review_limit, store_draft
from .schemas import Action, Key, Refs, Strict, Text
from .state import Capsule, Snapshot, now, put, uid, validate_plan
from .tools import Empty, READ_TOOLS, describe, execute_read


class Complete(Strict):
    evidence_ids: Annotated[list[Key], Field(min_length=1, max_length=12)]
    search_ids: Refs = Field(default_factory=list)


class Reason(Strict):
    reason: Text


OPERATIONS = {**READ_TOOLS, "recall_memory": Recall, "complete_step": Complete, "request_input": Reason, "replan": Reason, "finish": Empty}


def ready(s: Snapshot) -> list[str]:
    return [step.step_id for step in s.plan.steps if step.step_id not in s.completed
            and set(step.depends_on) <= s.completed.keys()] if s.plan else []


class Engine:
    def __init__(self, cap: Capsule, model):
        self.cap, self.model = cap, model
        self.corpus = Corpus(checked_path(cap.root, "workspace/source"))

    def begin(self):
        recover(self)

    def available(self,s):
        if not ready(s):
            return {"finish":Empty}
        allowed = {k:v for k,v in OPERATIONS.items() if k!="finish"}
        if "recall_memory" in allowed and not self.cap.objects("evidence"):
            allowed = {k:v for k,v in allowed.items() if k != "recall_memory"}
        return allowed

    def context(self, s: Snapshot, phase: str) -> dict:
        allowed = self.available(s)
        base = {"contract": s.contract.model_dump(), "phase": phase, "plan": s.plan.model_dump() if s.plan else None,
                "eligible_steps": ready(s), "completed_steps": list(s.completed),
                "limits": s.limits.model_dump(), "usage": s.usage.model_dump(), "observation": s.observation,
                "tools": describe(allowed) if phase == "act" else list(OPERATIONS)}
        if phase == "check_claim":
            artifact = require(self.cap,s.artifact,"artifact")
            cid = pending_claim(self.cap,artifact)
            claim = require(self.cap,cid,"claim")
            base = {"finding":claim["statement"],
                    "cited_passages":[{k:v for k,v in require(self.cap,eid,"evidence").items()
                                       if k in {"evidence_id","path","locator","text"}} for eid in claim["evidence_ids"]]}
        if phase == "replan":
            base["recovery"] = {k:s.recovery.get(k) for k in ("added","modified","deleted","preserved_steps")}
        if phase == "review":
            artifact = require(self.cap, s.artifact, "artifact")
            base["exact_draft"] = draft_bytes(self.cap, artifact).decode()
            base["raw_support"] = [require(self.cap,eid,"evidence") for eid in artifact["evidence"]]
        return build(self, s, phase, base)

    def advance(self):
        s = self.cap.load()
        if s.status not in {"RUNNING", "PLANNING", "VERIFYING"}:
            return
        review_only = s.status == "VERIFYING" and s.artifact is not None
        iterations = review_limit(self.cap,s,s.artifact) if review_only else s.limits.iterations
        if s.usage.iterations >= iterations or s.usage.active_ms >= s.limits.active_ms:
            self.cap.pause("Persistent iteration or active-time limit reached")
            return
        phase = {"RUNNING": "act", "PLANNING": "replan" if s.plan_version and s.plan else "plan", "VERIFYING": "review" if s.artifact else "synthesize"}[s.status]
        cid = None
        if phase == "review":
            cid = pending_claim(self.cap,require(self.cap,s.artifact,"artifact"))
            if cid:
                phase = "check_claim"
        action_id = uid("a")
        local_inference = getattr(self.model, "mode", "") == "llama.cpp/schema-json"
        remaining_ms = s.limits.active_ms - s.usage.active_ms
        # Reserve before inference so interruption still charges the existing active-time budget.
        timeout_ms = self.model.timeout * 1000 if local_inference else 60000
        with self.cap.change(s, "reserve", {"action_id": action_id, "phase": phase}) as n:
            n.usage.iterations += 1
            n.usage.lease_ms = math.ceil(min(timeout_ms, remaining_ms))
        decision = self.cap.load()
        start = time.monotonic()
        meta = {"action_id": action_id, "phase": phase, "decision_revision": decision.revision}
        try:
            if local_inference:
                self.model.deadline = start + decision.usage.lease_ms / 1000
                if not self.model.metadata:
                    self.model.probe()
                identity = {k:self.model.metadata[k] for k in ("model","template_sha256","backend","mode")}
                if identity["model"] != "Qwen3.5-4B-Q4_K_M.gguf" or (s.model_identity and s.model_identity != identity):
                    raise ModelError("Model/backend identity differs from the supported task configuration")
                meta["model"] = self.model.metadata
            ctx = self.context(decision, phase)
            meta["packing"] = self.packing
            if phase in {"plan", "replan"}:
                proposal = self.model.propose_plan(ctx, replan=phase == "replan")
                meta["model_usage"] = getattr(self.model, "usage", {})
                validate_plan(proposal, s.contract)
            elif phase == "check_claim":
                proposal = self.model.check_claim(ctx)
            elif phase == "review":
                proposal = self.model.review(ctx)
            elif phase == "synthesize":
                proposal = self.model.synthesize(ctx)
            else:
                proposal = self.model.propose_action(ctx)
            meta["model_usage"] = getattr(self.model, "usage", {})
            elapsed = round((time.monotonic()-start)*1000)
            if elapsed >= decision.usage.lease_ms:
                raise Overflow("Active-time budget exhausted before applying model decision")
            if phase == "act":
                self.apply_action(decision, proposal, meta, start)
            elif phase == "synthesize":
                store_draft(self, decision, proposal, meta, start)
            elif phase == "check_claim":
                record_claim_review(self,decision,cid,proposal,meta,start)
            elif phase == "review":
                request_review(self.cap, decision, proposal, meta, start, self)
            else:
                with self.cap.change(decision, "plan", meta) as n:
                    self.settle(n, start)
                    if "model" in meta:
                        n.model_identity = {k:meta["model"][k] for k in ("model","template_sha256","backend","mode")}
                    n.plan_version += 1
                    n.plan = proposal
                    preserved = {}
                    for _ in proposal.steps:
                        for st in proposal.steps:
                            k = st.step_id
                            if k in n.completed and set(st.depends_on) <= preserved.keys() and self.reusable(k,n.completed[k],proposal):
                                preserved[k] = n.completed[k]
                    n.completed = preserved
                    put(self.cap.db, f"plan{n.plan_version}", "plan", proposal.model_dump())
                    n.status, n.reason = "RUNNING", ""
                    n.observation = {"outcome":"plan_validated", "version": n.plan_version}
                    n.usage.repairs = n.usage.no_progress = 0
        except (ValidationError, FormatError, PocketError, OSError) as exc:
            current = self.cap.load()
            own_reservation = (current.observation.get("reserved_action") == action_id and
                               current.revision == decision.revision+1)
            if current.revision != decision.revision and not own_reservation:
                raise
            message = (f"Invalid fields: {', '.join('.'.join(map(str, e['loc'])) for e in exc.errors()[:4])}"
                       if isinstance(exc, ValidationError) else f"Local I/O error ({exc.errno})" if isinstance(exc, OSError) else str(exc))
            with self.cap.change(current, "rejected", {**meta, "error": type(exc).__name__}) as n:
                self.settle(n, start)
                n.usage.repairs += 1
                n.usage.no_progress += 1
                n.observation = {"outcome":"rejected", "message": message[:300]}
                if (isinstance(exc, ModelError) and not isinstance(exc, FormatError) or
                        n.usage.repairs > n.limits.repairs or n.usage.no_progress >= n.limits.no_progress):
                    n.status, n.reason = "PAUSED", message[:300]

    def reusable(self, key, result, plan):
        prior = self.cap.get(result, "step")
        return bool(prior and any(st.step_id == key and st.model_dump() == prior["definition"] for st in plan.steps))

    @staticmethod
    def settle(n: Snapshot, start: float):
        n.usage.lease_ms = 0
        n.usage.active_ms += max(1, round((time.monotonic()-start)*1000))

    def apply_action(self, s: Snapshot, a: Action, meta: dict, start: float):
        meta.update(tool=a.tool,step=a.step_id,tool_version=1)
        if a.tool not in OPERATIONS:
            raise PocketError("Unknown or unauthorized tool")
        args = OPERATIONS[a.tool].model_validate(a.arguments)
        if not s.plan or a.step_id not in {x.step_id for x in s.plan.steps}:
            raise PocketError("Unknown step ID")
        if a.tool != "finish" and a.step_id not in ready(s):
            raise PocketError("Step is completed or has unmet prerequisites")
        if a.tool == "finish" and ready(s):
            raise PocketError("Complete all steps with evidence before finishing")
        if a.tool not in self.available(s):
            raise PocketError("Operation is unavailable in this phase")
        guard = None
        if a.tool == "read_document" and args.document_id in self.corpus.docs:
            doc = self.corpus.docs[args.document_id]
            guard = short_id("g",str(s.plan_version),a.step_id,args.document_id,doc["version"],str(args.chunk))
            prior = self.cap.get(guard,"read")
            if prior:
                meta["duplicate_read"] = True
                raise PocketError("This step already read that unchanged chunk; use its evidence "
                                  + ", ".join(prior["evidence_ids"]) + " or choose another document/step action")
        if s.usage.tools >= s.limits.tools:
            with self.cap.change(s, "tool_limit", meta) as n:
                self.settle(n, start)
                n.status, n.reason = "PAUSED", "Persistent tool budget exhausted"
            return
        is_read = a.tool in READ_TOOLS or a.tool == "recall_memory"
        if is_read:
            with self.cap.change(s,"tool_reserved",meta) as n:
                n.usage.tools += 1
                n.observation = {"reserved_action":meta["action_id"],"outcome":"read_pending"}
            s = self.cap.load()
            obs = ({"outcome":"recalled","kind":args.kind,"records":recall(self.cap,self.corpus,args)}
                   if a.tool=="recall_memory" else execute_read(self.corpus,a))
        else:
            obs = {}
        with self.cap.change(s, "action", meta) as n:
            if not is_read:
                n.usage.tools += 1
            self.settle(n, start)
            n.usage.repairs = 0
            if a.tool in READ_TOOLS:
                progressed = self.ingest(n, a, obs, meta)
                if guard:
                    put(self.cap.db,guard,"read",{"evidence_ids":n.observation["evidence_ids"],
                        "action_id":meta["action_id"]}, [(eid,"read_version") for eid in n.observation["evidence_ids"]])
            elif a.tool == "recall_memory":
                n.observation=obs
                meta["recalled_ids"]=[r.get("id",r.get("revision")) for r in obs["records"]]
                progressed=False
            elif a.tool == "complete_step":
                self.complete(n, a.step_id, args, meta)
                progressed = True
            elif a.tool == "finish":
                n.status, n.observation = "VERIFYING", {"outcome": "verification_requested"}
                progressed = True
            elif a.tool == "replan":
                if n.usage.replans >= n.limits.replans:
                    n.status, n.reason = "PAUSED", "Replan limit reached"
                else:
                    n.usage.replans += 1
                    n.status, n.observation = "PLANNING", {"outcome":"replan", "reason":args.reason}
                progressed = False
            else:
                n.status, n.reason = "BLOCKED", args.reason
                progressed = False
            n.usage.no_progress = 0 if progressed else n.usage.no_progress + 1
            if n.status == "RUNNING" and n.usage.no_progress >= n.limits.no_progress:
                n.status, n.reason = "PAUSED", "No new verified progress"
            meta["outcome"] = n.observation.get("outcome", n.status)

    def ingest(self, n, action, obs, meta):
        if action.tool == "list_files":
            sid = uid("q")
            put(self.cap.db,sid,"search",{"query":None,"document_id":None,"step":action.step_id,
                "plan_version":n.plan_version,"corpus_revision":n.corpus_revision,"hits":[],"retriever":"inventory",
                "action_id":meta["action_id"],"outcome":"listed"})
            n.observation = {"outcome":"listed","search_id":sid, **obs}
            return False
        ids, new_ids = [], []
        for p in obs["passages"]:
            eid = p["evidence_id"]
            if not self.cap.get(eid, "evidence"):
                if self.cap.get(eid,"evidence",current=False):
                    self.cap.db.execute("UPDATE objects SET valid=1 WHERE id=?", (eid,))
                else:
                    put(self.cap.db, eid, "evidence", {**p, "retrieved_by":meta["action_id"]})
                new_ids.append(eid)
            ids.append(eid)
        seen_docs = {v["document_id"] for _,v in self.cap.objects("evidence")}
        n.observation = {"outcome":obs["outcome"], "evidence_ids":ids,"new_evidence_ids":new_ids,
                         "tool":action.tool,"arguments":action.arguments,
                         "unread_documents":[d["document_id"] for d in self.corpus.docs.values() if d["document_id"] not in seen_docs]}
        if not new_ids:
            n.observation["feedback"] = "No new evidence. Use a different source/query, complete the step with supported IDs, or request missing input."
        if action.tool == "search_documents":
            sid = uid("q")
            body = {"query":action.arguments["query"], "document_id":action.arguments.get("document_id"),
                    "top_k":action.arguments.get("top_k", 4), "step":action.step_id, "plan_version":n.plan_version,
                    "action_id":meta["action_id"], "corpus_revision":n.corpus_revision, "hits":ids,
                    "outcome":obs["outcome"], "retriever":getattr(self.corpus, "retriever", "literal-v0")}
            put(self.cap.db, sid, "search", body, [(eid,"matched") for eid in ids])
            n.observation["search_id"] = sid
        meta.update(n.observation)
        return bool(new_ids)

    def complete(self, n, step_id, args, meta):
        step = next(x for x in n.plan.steps if x.step_id == step_id)
        for ids, kind in [(args.evidence_ids,"evidence"),(args.search_ids,"search")]:
            if not all(self.cap.get(k, kind) for k in ids):
                raise PocketError("Step refers to absent or stale support")
        cited = set(args.evidence_ids)
        searches = {k for k,v in self.cap.objects("search")
                    if (v["step"]==step_id and v["plan_version"]==n.plan_version)
                    or not v["hits"] or cited.intersection(v["hits"])}
        refs = ([(k,"uses_evidence") for k in args.evidence_ids] +
                [(k,"searched_scope") for k in searches.union(args.search_ids)] +
                [(n.completed[k],"depends_on_step") for k in step.depends_on])
        result = uid("s")
        put(self.cap.db, result, "step", {"definition":step.model_dump(), "evidence_ids":args.evidence_ids,
                                        "action_id":meta["action_id"], "utc":now()}, refs)
        n.completed[step_id] = result
        n.observation = {"outcome":"step_completed","step_id":step_id,"evidence_ids":args.evidence_ids}
