"""Observation-driven real-model probe using the development fixture and production read tools."""
import argparse
import json
import os
from pathlib import Path

from pocketagent.documents import Corpus
from pocketagent.model import LocalModel, ModelError
from pocketagent.paths import PocketError
from pocketagent.tools import READ_TOOLS, describe, execute_read


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", default="http://127.0.0.1:18766")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    model = LocalModel(args.endpoint)
    meta = model.probe()
    corpus = Corpus(Path(__file__).resolve().parents[1] / "data/fixtures/risk")
    context = {
        "goal": "Find the evidence about who reviewed the wire transfer. First search for the supplied index term velvetpiano. If it yields nothing, choose your own more informative search terms. After finding a match, open its document by ID.",
        "eligible_steps": ["investigate"],
        "tools": describe(READ_TOOLS),
        "files": list(corpus.docs.values()),
        "document_count": len(corpus.docs),
        "observations": [],
    }
    empty_query = None
    matched = set()
    passed = False
    try:
        with args.out.open("x", encoding="utf-8") as stream:
            for turn in range(1, 7):
                record = {"turn": turn, "model": meta, "fixture": "risk", "mode": "real", "pass": False}
                try:
                    action = model.propose_action(context)
                    result = execute_read(corpus, action)
                    observation = {"tool": action.tool, "arguments": action.arguments,
                                   "outcome": result.get("outcome", "inventory"),
                                   "passages": [{key: p[key] for key in ("evidence_id", "document_id", "locator", "text")}
                                                for p in result.get("passages", [])]}
                    query = str(action.arguments.get("query", "")).casefold().strip()
                    if action.tool == "search_documents" and observation["outcome"] == "empty":
                        empty_query = query
                    elif action.tool == "search_documents" and empty_query and query != empty_query:
                        matched.update(p["document_id"] for p in observation["passages"])
                    elif action.tool == "read_document" and action.arguments.get("document_id") in matched:
                        passed = True
                    context["observations"].append(observation)
                    record.update(observation=observation, usage=model.usage, **{"pass": passed})
                except (ModelError, PocketError, ValueError) as exc:
                    record["error"] = str(exc)
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
                if passed or "error" in record:
                    break
    finally:
        corpus.close()
    return 0 if passed else 3


if __name__ == "__main__":
    raise SystemExit(main())
