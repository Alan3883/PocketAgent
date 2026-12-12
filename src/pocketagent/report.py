"""Ground model findings in task-local evidence and render an auditable report."""
import html
import re
import unicodedata

from .paths import PocketError
from .schemas import Review


OBLIGATION = re.compile(
    r"\b(?:must|shall|mandatory|compulsory|prohibited|forbidden|obligatory|"
    r"require(?:s|d|ment|ments)?|need(?:s)? to|ha(?:s|ve) to|may only)\b", re.I)


def guard_cited_obligation(statement: str, passages: list[dict], verdict: Review) -> Review:
    """A stated obligation needs some directive language in its own cited English text."""
    if verdict.supported and OBLIGATION.search(statement) and not any(OBLIGATION.search(p["text"]) for p in passages):
        return verdict.model_copy(update={"supported": False,
            "reason": "The finding asserts an obligation, but its cited excerpts contain no explicit obligation language."})
    return verdict


def plain(value):
    value = "".join(x if unicodedata.category(x) != "Cc" else " " for x in value)
    return re.sub(r"([\\\[\]*_\x60#|])", r"\\\1", html.escape(" ".join(value.split())))


def render(cap, corpus, s, draft):
    if not s.plan or set(s.completed) != {x.step_id for x in s.plan.steps}:
        raise PocketError("All plan steps must have verified support")
    if {f.requirement_id for f in draft.findings} != set(s.contract.requirements):
        raise PocketError("Draft does not cover the task requirements")
    support = {}
    for step in s.plan.steps:
        result = cap.get(s.completed[step.step_id], "step")
        if not result:
            raise PocketError("Completed step is stale")
        for r in step.requirement_ids:
            support.setdefault(r,set()).update(result["evidence_ids"])
    lines = ["# " + plain(draft.title), "", "## Findings", ""]
    used = {}
    for f in draft.findings:
        if not set(f.evidence_ids) <= support[f.requirement_id]:
            raise PocketError("Draft cites evidence outside its requirement or step")
        for eid in f.evidence_ids:
            p = corpus.chunks.get(eid)
            e = cap.get(eid, "evidence")
            if not p or not e or (p.version,p.locator,p.text) != (e["version"],e["locator"],e["text"]):
                raise PocketError("Citation does not match current source text and locator")
            corpus.verify(p.document_id)
            used[eid] = p
        lines.append(f"- [{f.requirement_id}] {plain(f.statement)} " + " ".join(f"[{eid}]" for eid in dict.fromkeys(f.evidence_ids)))
    lines.extend(["","## Sources",""])
    for eid,p in used.items():
        lines.append(f"- [{eid}] {plain(p.path)}, {p.locator} (SHA-256 {p.version})")
    return ("\n".join(lines) + "\n").encode()
