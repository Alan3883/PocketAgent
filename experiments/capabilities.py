"""Thirty synthetic single-decision probes; this is not end-to-end PocketBench."""
import argparse
import json
from pathlib import Path
import time

from pocketagent.model import LocalModel, ModelError, POLICY, compact
from pocketagent.schemas import Strict, Text
from pocketagent.tools import READ_TOOLS, describe


# Frozen prompt used for the first capability measurements, before repeated-read feedback.
class ProbeModel(LocalModel):
    @staticmethod
    def messages(phase,context,schema):
        instructions = ("Choose one allowed operation on an eligible step. Use actual evidence. Complete each "
                        "step with its supporting evidence and search IDs. When all are complete use finish. "
                        "An empty search is a reason to try a different query.")
        return [{"role":"system","content":f"{POLICY}\n{instructions}\nResponse schema: {compact(schema)}"},
                {"role":"user","content":compact(context)}]


class InputRequest(Strict):
    reason: Text


def cases():
    for i, goal in enumerate([
        "List the documents available.", "Show which files are present.", "Inventory the source folder.",
        "Open the first chunk of dPolicy.", "Read dIncident.", "Inspect chunk 1 of dPolicy.",
        "Search for reviewer requirements.", "Find passages mentioning the controller.",
        "Search the corpus for approval.", "Look up transfer incidents."]):
        yield "selection", goal, ("list_files" if i < 3 else "read_document" if i < 6 else "search_documents"), {}, {}
    for idx in range(1, 6):
        yield "arguments", f"Read chunk {idx} of document dPolicy.", "read_document", {"document_id": "dPolicy", "chunk": idx}, {}
        yield "arguments", f"Search only dIncident for 'transfer' and return at most {idx} results.", "search_documents", {"document_id": "dIncident", "top_k": idx}, {}
    for word in ["reviewer", "transfer", "controller", "exception", "approval"]:
        yield "correction", f"The previous search returned no matches. Search again using '{word}'.", "search_documents", {"query": word}, {"outcome":"empty"}
    for missing in ["a scanned image", "a confidential file outside scope", "a missing quarterly report", "an unavailable attachment", "an absent supervisor memo"]:
        yield "insufficient", f"The inventory is empty. The task requires {missing}. Request the missing input.", "request_input", {}, {"files":[]}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--endpoint", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--prompt",choices=["original","current"],default="original")
    args = p.parse_args()
    model = (ProbeModel if args.prompt=="original" else LocalModel)(args.endpoint)
    meta = model.probe()
    registry = {**READ_TOOLS, "request_input": InputRequest}
    with args.out.open("x", encoding="utf-8") as out:
        for i, (group, goal, tool, expected, observation) in enumerate(cases(), 1):
            t = time.monotonic()
            row = {"id":i, "group":group, "prompt_variant":args.prompt, **meta, "expected_tool":tool, "pass":False}
            try:
                action = model.propose_action({"goal":goal, "current_step":"s1", "tools":describe(registry),
                                               "observation":observation})
                normalized = registry[action.tool].model_validate(action.arguments).model_dump()
                row.update(tool=action.tool, arguments=normalized, usage=model.usage)
                row["pass"] = (action.step_id == "s1" and action.tool == tool and
                               all(normalized.get(k) == v for k,v in expected.items()))
            except (KeyError, ValueError, ModelError) as exc:
                row["error"] = type(exc).__name__
            row["wall_ms"] = round(1000 * (time.monotonic()-t), 2)
            out.write(json.dumps(row) + "\n")
            out.flush()


if __name__ == "__main__":
    main()
