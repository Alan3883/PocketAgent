"""Educational handwritten baseline. Production orchestration belongs to LangGraph."""
from pathlib import Path

from pydantic import ValidationError
import pytest

from pocketagent.documents import Corpus
from pocketagent.paths import PocketError
from pocketagent.schemas import Action
from pocketagent.tools import execute_read


def teaching_loop(decide, corpus, limit=6):
    trace, seen = [], set()
    repeated = 0
    for _ in range(limit):
        try:
            action = Action.model_validate(decide(trace))
            obs = execute_read(corpus, action)
        except (ValidationError, PocketError):
            obs = {"outcome": "rejected"}
        trace.append(obs)
        ids = {p["evidence_id"] for p in obs.get("passages", [])}
        repeated = 0 if ids - seen else repeated + 1
        seen.update(ids)
        if repeated >= 3:
            break
    return trace


@pytest.fixture
def corpus():
    return Corpus(Path(__file__).parents[1] / "data/fixtures/risk")


def test_reformulates_after_empty(corpus):
    def decide(trace):
        if not trace:
            tool, args = "search_documents", {"query": "nonexistentterm"}
        elif trace[-1]["outcome"] == "empty":
            tool, args = "search_documents", {"query": "reviewer"}
        else:
            tool, args = "read_document", {"document_id": trace[-1]["passages"][0]["document_id"]}
        return {"tool": tool, "step_id": "s", "arguments": args}
    trace = teaching_loop(decide, corpus, 3)
    assert [o["outcome"] for o in trace] == ["empty", "found", "found"]
    assert len({p["document_id"] for p in trace[1]["passages"]}) == 2


@pytest.mark.parametrize("tool,args", [("execute_shell", {}), ("search_documents", {"query":"x","top_k":100}),
                                       ("read_document", {"document_id":"../../file"})])
def test_rejection_stops_without_progress(corpus, tool, args):
    trace = teaching_loop(lambda _: {"tool":tool, "step_id":"s","arguments":args}, corpus)
    assert trace == [{"outcome":"rejected"}] * 3


def test_read_uses_actual_distinct_ids_and_rejects_unknown_or_missing(corpus):
    for doc_id,doc in corpus.docs.items():
        action=Action(tool="read_document",step_id="read",arguments={"document_id":doc_id})
        assert execute_read(corpus,action)["passages"][0]["path"]==doc["path"]
    for args in ({},{"document_id":"dAbsent"},{"document_id":"policy.md"}):
        with pytest.raises((ValidationError,PocketError)):
            execute_read(corpus,Action(tool="read_document",step_id="read",arguments=args))
