"""Immutable drafts, human decisions, and recoverable create-only file effects."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .documents import Corpus, digest
from .model import compact
from .paths import PocketError, checked_path, name_key, probe_create_only, read_regular
from .report import guard_cited_obligation, render
from .schemas import Draft, Finding
from .state import now, put, uid


def require(cap, obj_id, kind):
    value = cap.get(obj_id, kind)
    if value is None:
        raise PocketError(f"Missing or stale {kind}")
    return value


def store_draft(engine, s, proposal, meta, start, *, supersedes=None):
    cap = engine.cap
    data = render(cap, engine.corpus, s, proposal)
    aid = uid("v")
    rel = "drafts/" + aid + ".md"
    with checked_path(cap.folder, rel).open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    with cap.change(s, "draft", meta) as n:
        engine.settle(n, start)
        if supersedes:
            old = require(cap, supersedes, "artifact")
            cap.db.executemany("UPDATE objects SET valid=0 WHERE id=?", [(k,) for k in (supersedes,s.approval,*old["claims"])])
            n.status, n.reason = "VERIFYING", ""
            n.run_id = uid("r")
        claims = []
        for finding in proposal.findings:
            cid = uid("c")
            parents = [(e,"uses_evidence") for e in finding.evidence_ids]
            for st in s.plan.steps:
                if finding.requirement_id in st.requirement_ids:
                    parents.append((s.completed[st.step_id],"produced_by_step"))
            put(cap.db, cid, "claim", {**finding.model_dump(),"origin":"model inference",
                                      "verification":"source references checked"}, parents)
            claims.append(cid)
        version = len(cap.objects("artifact", current=False)) + 1
        put(cap.db, aid, "artifact", {"id":aid, "version":version, "path":rel, "sha256":digest(data),
            "size":len(data), "title":proposal.title, "supersedes":supersedes, "claims":claims, "evidence":sorted({e for f in proposal.findings for e in f.evidence_ids}),
            "target":s.contract.target, "corpus_revision":s.corpus_revision},
            [(c,"uses_claim") for c in claims] + [(v,"uses_step") for v in s.completed.values()])
        n.artifact, n.approval = aid, None
        n.observation = {"outcome":"drafted","version":version,"artifact":aid}


def draft_bytes(cap, artifact):
    data = read_regular(checked_path(cap.folder, artifact["path"]), 64000)
    if len(data) != artifact["size"] or digest(data) != artifact["sha256"]:
        raise PocketError("Immutable draft content changed")
    return data


def revise_citations(engine, artifact_id, finding_number, evidence_id):
    cap = engine.cap
    s = cap.load()
    if s.status != "WAITING_APPROVAL" or s.artifact != artifact_id or s.intent:
        raise PocketError("Citation revision requires this exact unpublished pending artifact")
    old, raw = validate(cap,s,s.approval)
    fields = Finding.model_fields
    findings = [Finding.model_validate({k:v for k,v in require(cap,c,"claim").items() if k in fields}) for c in old["claims"]]
    # Older capsules did not store the title separately. Accept a reconstruction only if byte-exact.
    title = old.get("title",raw.decode().splitlines()[0].removeprefix("# "))
    draft = Draft(title=title,findings=findings)
    if render(cap,engine.corpus,s,draft) != raw:
        raise PocketError("Cannot reconstruct the old draft exactly")
    if not 1 <= finding_number <= len(findings):
        raise PocketError("Finding number outside draft")
    finding = draft.findings[finding_number-1]
    require(cap,evidence_id,"evidence")
    if evidence_id in finding.evidence_ids:
        raise PocketError("Finding already cites this evidence")
    finding.evidence_ids.append(evidence_id)
    draft = Draft.model_validate(draft.model_dump())
    store_draft(engine,s,draft,{"source":"owner_requested_citation_revision","finding":finding_number,
                "added_evidence":evidence_id,"supersedes":artifact_id},time.monotonic(),supersedes=artifact_id)


def amend_draft(engine, artifact_id, expected_hash, proposal):
    cap = engine.cap
    s = cap.load()
    artifacts = cap.objects("artifact")
    if (s.intent or s.status not in {"PAUSED","WAITING_APPROVAL"} or not artifacts or
            artifacts[-1][0] != artifact_id or s.artifact not in (None,artifact_id)):
        raise PocketError("Amendment requires the latest unpublished reviewed draft")
    old = require(cap,artifact_id,"artifact")
    previous = draft_bytes(cap,old)
    if expected_hash != digest(previous) or old["corpus_revision"] != engine.corpus.revision:
        raise PocketError("Draft identity or source snapshot changed before amendment")
    if render(cap,engine.corpus,s,proposal) == previous:
        raise PocketError("Amendment would duplicate the existing version")
    store_draft(engine,s,proposal,{"source":"trusted_editor","supersedes":artifact_id},
                time.monotonic(),supersedes=artifact_id)


CLAIM_REVIEW_PROTOCOL = "citation-support-4"


def check_id(claim, protocol=None):
    return (protocol or CLAIM_REVIEW_PROTOCOL) + claim


def recheck_draft(engine, artifact_id, expected_hash):
    cap = engine.cap
    s = cap.load()
    artifacts = cap.objects("artifact")
    if (s.status != "PAUSED" or s.intent or s.observation.get("outcome") != "claim_review_failed" or
            not artifacts or artifacts[-1][0] != artifact_id):
        raise PocketError("Only the latest unpublished failed claim review can be rechecked")
    artifact = require(cap,artifact_id,"artifact")
    if digest(draft_bytes(cap,artifact)) != expected_hash or artifact["corpus_revision"] != engine.corpus.revision:
        raise PocketError("Draft or source snapshot changed")
    if any((cap.get(check_id(c),"claim_review") or {}).get("verdict",{}).get("supported") is False for c in artifact["claims"]):
        raise PocketError("This review protocol already rejected these unchanged bytes; amend the finding")
    with cap.change(s,"recheck_requested",{"artifact":artifact_id,"protocol":CLAIM_REVIEW_PROTOCOL}) as n:
        n.status,n.artifact,n.reason = "VERIFYING",artifact_id,""


def review_limit(cap, s, artifact_id):
    """An unused grant belongs to the reviewed draft, including across process restarts."""
    limit = s.limits.iterations
    if not s.additional_review_calls or not artifact_id:
        return limit
    for (raw,) in cap.db.execute("SELECT data FROM events WHERE kind='human_review_budget' ORDER BY rev"):
        grant = json.loads(raw)
        if grant["artifact"] == artifact_id:
            # Older grants recorded only a delta against the original task budget.
            limit = grant.get("iteration_ceiling", limit + grant["additional_calls"])
    return limit


def grant_review_calls(engine, artifact_id, expected_hash, count):
    cap = engine.cap
    s = cap.load()
    latest = cap.objects("artifact")
    if (not 1 <= count <= 3 or s.status != "PAUSED" or s.intent or not latest or latest[-1][0] != artifact_id or
            s.observation.get("outcome") not in {"review_failed","claim_review_failed"} or s.additional_review_calls+count>10):
        raise PocketError("A review grant requires a paused, unpublished review and at most three calls per grant")
    a = latest[-1][1]
    if digest(draft_bytes(cap,a)) != expected_hash or a["corpus_revision"] != engine.corpus.revision:
        raise PocketError("Cannot grant review budget for changed content")
    ceiling = max(s.usage.iterations, review_limit(cap,s,artifact_id)) + count
    with cap.change(s,"human_review_budget",{"artifact":artifact_id,"sha256":expected_hash,
                    "additional_calls":count,"iteration_ceiling":ceiling}) as n:
        n.additional_review_calls += count
        n.status,n.artifact,n.reason = "VERIFYING",artifact_id,""


def pending_claim(cap, artifact):
    return next((cid for cid in artifact["claims"] if not cap.get(check_id(cid),"claim_review")),None)


def record_claim_review(engine,s,cid,verdict,meta,start):
    cap = engine.cap
    raw_verdict = verdict
    claim = require(cap,cid,"claim")
    passages = [require(cap,eid,"evidence") for eid in claim["evidence_ids"]]
    verdict = guard_cited_obligation(claim["statement"],passages,raw_verdict)
    with cap.change(s,"claim_review",{**meta,"claim":cid,"supported":verdict.supported}) as n:
        engine.settle(n,start)
        put(cap.db,check_id(cid),"claim_review",{"claim":cid,"protocol":CLAIM_REVIEW_PROTOCOL,"verdict":verdict.model_dump(),
            "model_verdict":raw_verdict.model_dump()},
            [(cid,"checks_cited_passages")])
        if not verdict.supported or verdict.unmet_requirements:
            n.status, n.reason = "PAUSED", "Finding lacks cited support: "+verdict.reason
            n.observation = {"outcome":"claim_review_failed","finding":require(cap,cid,"claim")["statement"],
                             "feedback":verdict.reason}
            n.artifact = None


def binding(s, a):
    return {"task_id":s.contract.task_id, "contract_version":s.contract.version, "artifact_id":a["id"],
            "artifact_version":a["version"], "sha256":a["sha256"], "target":"workspace/output/" + s.contract.target,
            "operation":s.contract.operation, "corpus_revision":s.corpus_revision}


def request_review(cap, s, verdict, meta, start, engine):
    a = require(cap,s.artifact,"artifact")
    draft_bytes(cap,a)
    for cid in a["claims"]:
        verdict_record = require(cap,check_id(cid),"claim_review")["verdict"]
        if not verdict_record["supported"] or verdict_record["unmet_requirements"]:
            raise PocketError("Each finding requires a passing citation-isolated review")
    with cap.change(s,"review",meta) as n:
        engine.settle(n,start)
        if verdict.requested_input:
            n.status, n.reason = "BLOCKED", verdict.requested_input
            n.observation = {"outcome":"input_requested","reason":verdict.requested_input}
            n.artifact = None
            return
        if not verdict.supported or verdict.unmet_requirements:
            n.status, n.reason = "PAUSED", "Semantic review requires revision: " + verdict.reason
            n.artifact = None
            n.observation = {"outcome":"review_failed","reason":verdict.reason}
            return
        ap = uid("h")
        put(cap.db,ap,"approval", {**binding(s,a),"requested":now(),"claim_review_protocol":CLAIM_REVIEW_PROTOCOL,
            "semantic_review":verdict.model_dump()},
            [(s.artifact,"approves_artifact")])
        n.approval, n.status, n.reason = ap, "WAITING_APPROVAL", ""
        n.observation = {"outcome":"approval_requested","approval":ap}


def validate(cap, s, approval_id):
    if s.approval != approval_id:
        raise PocketError("Approval ID does not match this pending artifact")
    a = require(cap, s.artifact, "artifact")
    approval = require(cap, approval_id, "approval")
    expected = binding(s,a)
    if a["target"] != s.contract.target or any(approval.get(k) != v for k,v in expected.items()):
        raise PocketError("Approval binding changed")
    current = Corpus(checked_path(cap.root,"workspace/source"))
    try:
        if current.revision != expected["corpus_revision"]:
            raise PocketError("Source scope changed; resume for fresh review")
    finally:
        current.close()
    return a, draft_bytes(cap,a)


def decide(cap, approval_id, approve):
    s = cap.load()
    if s.status != "WAITING_APPROVAL" or s.approval != approval_id:
        raise PocketError("No matching pending approval")
    if approve:
        artifact,_=validate(cap,s,approval_id)
        protocol = require(cap,approval_id,"approval").get("claim_review_protocol","citation-support-2")
        for cid in artifact["claims"]:
            verdict=require(cap,check_id(cid,protocol),"claim_review")["verdict"]
            if not verdict["supported"] or verdict["unmet_requirements"]:
                raise PocketError("Citation review is incomplete for this pending artifact")
    with cap.change(s,"human_decision",{"approval":approval_id,"approved":approve}) as n:
        n.run_id = uid("r")
        put(cap.db,"decision"+approval_id,"decision",{"approval":approval_id,"approved":approve,"utc":now()},
            [(approval_id,"decides")])
        n.status = "COMMITTING" if approve else "CANCELLED"


def output_path(cap, s) -> Path:
    folder = checked_path(cap.root,"workspace/output")
    folder.mkdir(exist_ok=True)
    name = s.contract.target
    if any(p.name != name and name_key(p.name) == name_key(name) for p in folder.iterdir()):
        raise PocketError("Output name collides on a portable filesystem")
    return checked_path(folder,name)


def sync_directory(folder):
    if os.name == "posix":
        fd = os.open(folder, os.O_RDONLY | getattr(os,"O_DIRECTORY",0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def publish(cap, *, hook=None):
    """The optional callable is injected only by fault tests. No production crash switch."""
    s = cap.load()
    if s.status != "COMMITTING":
        raise PocketError("Publication requires a trusted decision")
    try:
        a, data = validate(cap,s,s.approval)
        decision = require(cap, "decision"+s.approval, "decision")
        if decision["approved"] is not True:
            raise PocketError("Missing affirmative human decision")
        path = output_path(cap,s)
        if path.parent.stat().st_dev != cap.folder.stat().st_dev or not probe_create_only(cap.folder):
            raise PocketError("Cannot verify exclusive creation on the authorized output filesystem")
        recovering = bool(s.intent)
        if not recovering:
            if path.exists():
                raise PocketError("Target already exists before prepare")
            if s.usage.tools >= s.limits.tools:
                raise PocketError("Tool budget exhausted before prepare")
            iid = uid("a")
            with cap.change(s,"prepared",{"action_id":iid,"approval":s.approval}) as n:
                put(cap.db,iid,"intent",{**binding(s,a), "approval":s.approval,"expected":"absent",
                    "tool":"commit_artifact","tool_version":1,"prepare_revision":s.revision+1,"utc":now()},
                    [(s.approval,"authorized_by")])
                n.intent = iid
                n.usage.tools += 1
            s = cap.load()
            if hook:
                hook("after_prepare")
        intent = require(cap,s.intent,"intent")
        if intent["approval"] != s.approval or any(intent.get(k) != v for k,v in binding(s,a).items()):
            raise PocketError("Prepared intent identity is ambiguous")
        a, data = validate(cap,s,s.approval)
        path = output_path(cap,s)
        if not recovering or not path.exists():
            with path.open("xb") as stream:
                if hook:
                    hook("after_create")
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            sync_directory(path.parent)
            if hook:
                hook("after_effect")
            outcome = "created"
        else:
            outcome = "expected_bytes_present"
        if read_regular(path,len(data)) != data:
            raise PocketError("Target contains partial or conflicting bytes; preserve for inspection")
        validate(cap,s,s.approval)
        with cap.change(s,"effect_verified",{"action_id":s.intent, "outcome":outcome}) as n:
            put(cap.db, "receipt"+s.intent, "receipt", {"action_id":s.intent, "sha256":a["sha256"],
                "approval":s.approval,"outcome":outcome,"utc":now(),"consumed":True}, [(s.intent,"verifies")])
            n.status, n.reason = "COMPLETED", ""
            if recovering:
                n.recovery["reconciled_actions"] = [{"action_id":s.intent,
                    "outcome":outcome if outcome=="expected_bytes_present" else "retried_absent_target"}]
            n.observation = {"outcome":outcome,"target":intent["target"],"sha256":a["sha256"]}
        if hook:
            hook("after_commit")
    except (OSError, PocketError) as exc:
        current = cap.load()
        if current.status == "COMMITTING":
            with cap.change(current,"publication_blocked",{"action_id":current.intent}) as n:
                n.status, n.reason = "BLOCKED", (f"Publication I/O error ({exc.errno})" if isinstance(exc,OSError) else str(exc)[:300])
        return
