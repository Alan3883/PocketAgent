"""Build bounded decisions from valid records only. Fixed sections must fit intact."""
from __future__ import annotations

from collections import defaultdict, deque

from .memory import Recall, eligible_evidence, recall, terms
from .model import MARGIN, OUTPUT, Overflow
from .schemas import Action, ClaimAssessment, CoverageAssessment, Draft, Plan, Review


def build(engine, s, phase, base):
    model = engine.model
    spec = {"act": Action, "plan": Plan, "replan": Plan, "synthesize": Draft, "review": CoverageAssessment, "check_claim":ClaimAssessment}[phase]
    def count():
        return model.count_tokens(model.messages(phase, base, spec.model_json_schema()))

    limit = model.window - OUTPUT - MARGIN
    if phase == "check_claim":
        tokens = count()
        if tokens > limit:
            raise Overflow("Cited passages exceed the isolated review budget")
        selected = [p["evidence_id"] for p in base["cited_passages"]]
        engine.packing = {"phase":phase,"selected":selected,"omitted":[],"tokens":tokens,"input_limit":limit,"window":model.window}
        return base
    base["files"] = []
    base["evidence"] = []
    base["document_count"] = len(engine.corpus.docs)
    if count() > limit:
        raise Overflow("Contract, state and safety rules exceed input budget")
    for doc in list(engine.corpus.docs.values())[:48]:
        base["files"].append({k: doc[k] for k in ("document_id","path","chunks","pages")})
    while base["files"] and count() > limit:
        base["files"].pop()
    eligible = eligible_evidence(engine.cap,engine.corpus)
    objective = s.contract.original_request + " " + " ".join(st.objective for st in s.plan.steps
                if st.step_id in base["eligible_steps"]) if s.plan else s.contract.original_request
    query_terms = terms(objective)
    relevant = sorted(reversed(eligible),key=lambda eid:-len(query_terms & terms(eligible[eid]["text"])))
    if phase in {"act","replan","synthesize"}:
        base["related_claims"] = []
        for claim in recall(engine.cap,engine.corpus,Recall(query=objective[:512],kind="claim",top_k=4)):
            base["related_claims"].append(claim)
            if count() > limit:
                base["related_claims"].pop()
                break
    referenced = {eid for result in s.completed.values() for eid in (engine.cap.get(result, "step") or {}).get("evidence_ids", [])}
    recent = s.observation.get("evidence_ids", [])
    priority = list(dict.fromkeys([*recent, *sorted(referenced), *relevant]))
    groups = defaultdict(deque)
    for eid in priority:
        if eid in eligible:
            groups[eligible[eid]["document_id"]].append(eid)
    selected = []
    if phase not in {"plan", "replan", "review"}:
        while groups and len(selected) < 24:
            for key in list(groups):
                eid = groups[key].popleft()
                if not groups[key]:
                    del groups[key]
                v = eligible[eid]
                base["evidence"].append({k: v[k] for k in ("evidence_id","document_id","path","locator","text")})
                if count() <= limit:
                    selected.append(eid)
                else:
                    base["evidence"].pop()
                if len(selected) >= 24:
                    break
    engine.packing = {"phase": phase, "selected": selected, "omitted": sorted(set(eligible)-set(selected)),
                      "tokens": count(), "input_limit":limit, "window":model.window}
    return base
