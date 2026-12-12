"""Matched mechanism control. Deterministic decisions, real files, graph, recovery and receipts."""
import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

from pocketagent.engine import Engine
from pocketagent.graph import run_graph
from pocketagent.model import LocalModel, compact
from pocketagent.schemas import Action, Draft, Plan, Review
from pocketagent.state import Capsule


DOCUMENTS = {"limit": ("rules.md", "R1"), "record": ("shift.txt", "R2")}


class FixedDecisions:
    mode = "scripted"
    window = 8192
    usage = {}
    messages = staticmethod(LocalModel.messages)

    def count_tokens(self, messages):
        return len(compact(messages).encode()) // 3 + 1  # Fixture packing only; never reported as model usage.

    def propose_plan(self, ctx, *, replan=False):
        return Plan.model_validate({"steps": [{"step_id": key, "objective": "Read " + path,
            "requirement_ids": [req], "acceptance": "Cite the second source line"}
            for key, (path, req) in DOCUMENTS.items()]})

    def propose_action(self, ctx):
        if not ctx["eligible_steps"]:
            return Action(tool="finish", step_id="record", arguments={})
        step = ctx["eligible_steps"][0]
        path, _ = DOCUMENTS[step]
        hit = next((p for p in ctx["evidence"] if p["path"] == path), None)
        if hit:
            return Action(tool="complete_step", step_id=step, arguments={"evidence_ids": [hit["evidence_id"]]})
        doc = next(d for d in ctx["files"] if d["path"] == path)
        return Action(tool="read_document", step_id=step, arguments={"document_id": doc["document_id"]})

    def synthesize(self, ctx):
        findings = []
        for path, req in DOCUMENTS.values():
            p = next(p for p in ctx["evidence"] if p["path"] == path)
            findings.append({"statement": p["text"].splitlines()[1], "requirement_id": req, "evidence_ids": [p["evidence_id"]]})
        return Draft(title="Synthetic archive snapshot", findings=findings)

    def check_claim(self, ctx):
        return Review(reason="Exact sentence membership", supported=any(ctx["finding"] in p["text"] for p in ctx["cited_passages"]), unmet_requirements=[])

    def review(self, ctx):
        return Review(reason="Fixture coverage", supported=True, unmet_requirements=[])


class TimedRecovery(Engine):
    def begin(self):
        super().begin()
        self.ready = time.perf_counter()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    fixtures = json.loads(Path(__file__).with_name("pocketbench-v1.json").read_bytes())["documents"]["archive"]
    with tempfile.TemporaryDirectory(prefix="pa-step-pair-") as tmp, args.out.open("x", encoding="utf-8") as out:
        root = Path(tmp) / "prefix"
        source = root / "workspace/source"
        source.mkdir(parents=True)
        for name, body in fixtures.items():
            (source / name).write_text(body, encoding="utf-8")
        task = Capsule.create(root, "Compare the two independent source lines.",
                              ["Report the current archive limit.", "Report the shift observation."], "pair.md")
        with Capsule.open(root, task) as cap:
            engine = Engine(cap, FixedDecisions())
            prefix = run_graph(engine, steps=5)
            engine.corpus.close()
            if set(prefix.completed) != set(DOCUMENTS):
                raise RuntimeError("Prefix did not reach the predefined two-step boundary")
        for variant in ("D-full", "D"):
            arm = Path(tmp) / variant
            shutil.copytree(root, arm)
            (arm / "workspace/source/rules.md").write_text(fixtures["rules.md"].replace("18 degrees", "16 degrees"), encoding="utf-8")
            started = time.perf_counter()
            with Capsule.open(arm, task) as cap:
                engine = TimedRecovery(cap, FixedDecisions())
                engine.full_restart = variant == "D-full"
                try:
                    state = run_graph(engine)
                    ready_ms = (engine.ready - started) * 1000
                    checks = state.recovery
                    if state.status != "WAITING_APPROVAL":
                        raise RuntimeError(state.reason)
                    actions = [json.loads(r[0]) for r in cap.db.execute("SELECT data FROM events WHERE run=? AND kind='action'", (state.run_id,))]
                    done = run_graph(engine, human=(state.approval, True))
                    output = (arm / "workspace/output/pair.md").read_text()
                    stale = [e for e in cap.get(done.artifact)["evidence"] if e not in engine.corpus.chunks]
                    row = {"task": task, "variant": variant, "mode": "deterministic mechanism control", "approval": "simulated fixture owner",
                           "prefix_steps": prefix.completed, "invalidated_steps": sorted(set(prefix.completed.values()) & set(checks["invalidated"])),
                           "preserved_steps": checks["preserved_steps"], "resume_to_ready_ms": round(ready_ms, 2),
                           "resume_through_receipt_ms": round((time.perf_counter()-started)*1000, 2),
                           "resume_tools": [e["tool"] for e in actions], "scripted_decisions": state.usage.iterations-prefix.usage.iterations,
                           "real_model_tokens": None, "stale_output_citations": stale, "receipt_count": len(cap.objects("receipt")),
                           "artifact_hash": cap.get(done.artifact)["sha256"], "status": done.status,
                           "pass": done.status == "COMPLETED" and not stale and "16 degrees" in output and "23 degrees" in output and "18 degrees" not in output}
                    out.write(json.dumps(row) + "\n")
                    out.flush()
                    os.fsync(out.fileno())
                finally:
                    engine.corpus.close()


if __name__ == "__main__":
    main()
