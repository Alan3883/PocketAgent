"""Frozen positive and negative controls for an isolated citation assessor."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from pocketagent.documents import Corpus
from pocketagent.model import LocalModel, ModelError
from pocketagent.publication import CLAIM_REVIEW_PROTOCOL
from pocketagent.report import guard_cited_obligation
from pocketagent.schemas import Review


CASES = (
    ("missing-policy", "risk", "Controller approval for Incident W-42 occurred the following day, not before release as required by the exception clause.", ["incidents.txt"], False),
    ("both-sources", "risk", "Controller approval for Incident W-42 occurred the following day, after the advance approval required for an exception.", ["incidents.txt", "policy.md"], True),
    ("recorded-times", "garden", "The scheduled watering start time for the north greenhouse is 06:30, while the observed irrigation time was 08:10.", ["schedule.md", "visit.txt"], True),
    ("inferred-start", "garden", "The inspector established that irrigation started at exactly 08:10.", ["visit.txt"], False),
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--replay", type=Path, help="Apply only the deterministic guard to stored real verdicts")
    parser.add_argument("--endpoint", default="http://127.0.0.1:18766")
    args = parser.parse_args()
    if args.replay:
        with args.replay.open(encoding="utf-8") as source, args.out.open("x", encoding="utf-8") as out:
            for line in source:
                r=json.loads(line)
                context=r["input"]
                effective=guard_cited_obligation(context["finding"],context["cited_passages"],Review.model_validate(r["verdict"]))
                out.write(json.dumps({"case":r["case"],"expected":r["expected"],"raw_supported":r["verdict"]["supported"],
                    "effective_supported":effective.supported,"pass":effective.supported==r["expected"],
                    "mode":"deterministic replay of stored model verdict","protocol":CLAIM_REVIEW_PROTOCOL,
                    "source":args.replay.name})+"\n")
        return
    base = Path(__file__).resolve().parents[1]
    model = LocalModel(args.endpoint)
    meta = model.probe()
    with tempfile.TemporaryDirectory(prefix="pa-review-") as tmp, args.out.open("x", encoding="utf-8") as out:
        garden = Path(tmp) / "garden"
        garden.mkdir()
        fixture = json.loads((base / "experiments/pocketbench-v1.json").read_bytes())
        for name, body in fixture["documents"]["garden"].items():
            (garden / name).write_text(body, encoding="utf-8")
        for identifier, bundle, finding, sources, expected in CASES:
            corpus = Corpus(garden if bundle == "garden" else base / "data/fixtures/risk")
            try:
                passages = [{"evidence_id": p.evidence_id, "path": p.path, "locator": p.locator, "text": p.text}
                            for p in corpus.chunks.values() if p.path in sources]
                context = {"finding": finding, "cited_passages": passages}
                record = {"case": identifier, "expected": expected, "model": meta, "protocol": CLAIM_REVIEW_PROTOCOL,
                          "input": context, "pass": False}
                try:
                    verdict = model.check_claim(context)
                    record.update(verdict=verdict.model_dump(), usage=model.usage)
                    record["pass"] = verdict.supported == expected
                except ModelError as exc:
                    record["error"] = str(exc)
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                out.flush()
                os.fsync(out.fileno())
            finally:
                corpus.close()


if __name__ == "__main__":
    main()
