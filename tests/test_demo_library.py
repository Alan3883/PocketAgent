import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO/"scripts"))

from pocketagent import cli
from pocketagent.schemas import Action, Draft
from pocketagent.state import Capsule
from portable_tasks import GARDEN_GOAL, discover
import terminal_view as ui


@pytest.mark.parametrize(("choice", "case_id", "bundle", "pause"), [
    ("1", None, "garden", "2"), ("2", "PB07", "library", None), ("3", "PB15", "archive", "3"),
])
def test_demo_routing_and_fixture_integrity(tmp_path, monkeypatch, capsys, choice, case_id, bundle, pause):
    benchmark = json.loads((REPO/"experiments/pocketbench-v1.json").read_bytes())
    case = next((case for case in benchmark["cases"] if case["id"] == case_id), None)
    goal = case["goal"] if case else GARDEN_GOAL
    requirements = case["requirements"] if case else [GARDEN_GOAL]
    tasks = tmp_path/"tasks"
    tasks.mkdir()
    assert discover(tasks) == []

    calls = []
    monkeypatch.setattr("builtins.input", lambda _: choice)
    monkeypatch.setattr(cli, "main", lambda args, **_: calls.append(args))
    ui.start_task(tasks, ui.TaskView(), "/demo", "")
    ui.start_task(tasks, ui.TaskView(), "/demo", "")
    menu = capsys.readouterr().out
    for name in ("Cross-Device Recovery · Garden", "Autonomous Document Analysis · Library",
                 "Version-Aware Recovery · Archive"):
        assert name in menu
    assert "Financial Document Review" not in menu
    roots = [Path(args[args.index("--root")+1]) for args in calls]
    assert len(roots) == 2 and roots[0] != roots[1]
    for root, args in zip(roots, calls):
        assert args[args.index("--goal")+1] == goal
        assert [args[i+1] for i, arg in enumerate(args) if arg == "--requirement"] == requirements
        if pause:
            assert args[args.index("--pause-after")+1] == pause
        else:
            assert "--pause-after" not in args
        fixtures = {p.name: p.read_bytes() for p in (root/"workspace/source").iterdir()}
        assert fixtures == {name: body.encode() for name, body in benchmark["documents"][bundle].items()}


@pytest.mark.parametrize("rules_read", [True, False])
def test_archive_guidance_and_recovery(tmp_path, monkeypatch, capsys, scripted, rules_read):
    def act(context):
        if context["completed_steps"]:
            return Action(tool="finish", step_id="inspect", arguments={})
        if context["evidence"]:
            return Action(tool="complete_step", step_id="inspect",
                          arguments={"evidence_ids": [p["evidence_id"] for p in context["evidence"]]})
        source = "rules.md" if rules_read else "shift.txt"
        doc = next(doc for doc in context["files"] if doc["path"] == source)
        return Action(tool="read_document", step_id="inspect", arguments={"document_id": doc["document_id"]})

    def synthesize(context):
        evidence, = context["evidence"]
        return Draft.model_validate({"title": "Archive limit", "findings": [{
            "requirement_id": "R1", "statement": evidence["text"].splitlines()[1],
            "evidence_ids": [evidence["evidence_id"]],
        }]})

    monkeypatch.setattr(scripted, "propose_action", act)
    monkeypatch.setattr(scripted, "synthesize", synthesize)
    view = ui.TaskView()
    monkeypatch.setattr(view, "model", lambda _: scripted)
    monkeypatch.setattr("builtins.input", lambda _: "3")
    ui.start_task(tmp_path, view, "/demo", "")
    root, task = view.selected
    source = root/"workspace/source/rules.md"
    output = root/"workspace/output/synthetic-review.md"
    preview = capsys.readouterr().out
    with Capsule.open(root, task) as cap:
        before = cap.load()
        old_evidence, = dict(cap.objects("evidence"))
        assert before.status == "PAUSED" and before.usage.iterations == 3
        assert before.completed and not cap.effect_ledger()
    assert "18 degrees Celsius" in source.read_text()
    if not rules_read:
        assert "Archive checkpoint incomplete" in preview and str(source) not in preview
        return

    assert "Archive evidence saved" in preview and str(source) in preview and "/resume" in preview
    # Simulate the operator editing only the disposable source.
    source.write_text(source.read_text().replace("18 degrees", "16 degrees"))
    assert cli.main(["resume", "--root", str(root), "--task", task], display=view) == 0
    with Capsule.open(root, task) as cap:
        after = cap.load()
        review = cli.summary(cap, show=True)
        assert after.contract.task_id == before.contract.task_id and after.run_id != before.run_id
        assert after.recovery["modified"] and old_evidence in after.recovery["invalidated"]
        assert cap.get(old_evidence) is None and not after.recovery["preserved_steps"]
        assert after.status == "WAITING_APPROVAL"
        assert "16 degrees Celsius" in review["draft"] and "18 degrees" not in review["draft"]
        assert not output.exists() and not cap.effect_ledger()
    assert "18 degrees Celsius" in (REPO/"data/fixtures/archive/rules.md").read_text()
