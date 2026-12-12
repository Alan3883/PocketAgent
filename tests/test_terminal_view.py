import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))

from pocketagent import cli
from pocketagent.model import LocalModel
from pocketagent.paths import PocketError
from pocketagent.state import Capsule
from portable_tasks import discover, fresh_demo
import terminal_view as ui


def test_terminal_approval_keeps_exact_human_gate(root, scripted, monkeypatch, capsys):
    view = ui.TaskView()
    monkeypatch.setattr(view, "model", lambda _: scripted)
    assert cli.main(["start", "--root", str(root), "--goal", "Compare records.",
                     "--target", "review.md", "--pause-after", "2"], display=view) == 0
    first = capsys.readouterr().out
    assert all(text in first for text in ("Plan", "Search documents", "Passage collected", "Paused"))
    _, task = view.selected
    with Capsule.open(root, task) as cap:
        before = cap.load()
        evidence_count = len(cap.objects("evidence"))
    assert cli.main(["resume", "--root", str(root), "--task", task], display=view) == 0
    resumed = capsys.readouterr().out
    assert f"Valid evidence retained  {evidence_count}" in resumed and before.run_id[:9] in resumed
    assert "Documents  No changes" in resumed and "Step complete" in resumed
    with Capsule.open(root, task) as cap:
        state = cap.load()
        assert state.run_id != before.run_id and state.status == "WAITING_APPROVAL"
        assert not cap.effect_ledger()
    output = root/"workspace/output/review.md"
    assert not output.exists()
    command = ["approve", "--root", str(root), "--task", task, "--approval", state.approval]

    def confirm(_):
        review = capsys.readouterr().out
        assert "Control review" in review and "Sources" in review
        assert "workspace/output/review.md" in review and state.approval in review
        return "approve"  # The short menu choice alone does not authorize publication.

    monkeypatch.setattr("builtins.input", confirm)
    assert cli.main(command, display=view) == 2
    assert not output.exists()
    monkeypatch.setattr("builtins.input", lambda _: "/back")
    assert cli.main(command, display=view) == 0
    assert not output.exists()
    monkeypatch.setattr("builtins.input", lambda _: f"approve {state.approval}")
    assert cli.main(command, display=view) == 0
    capsys.readouterr()
    monkeypatch.setattr("builtins.input", lambda _: "2")
    ui.result_screen(root, task)
    finished = capsys.readouterr().out
    assert "Report published" in finished and "Control review" in finished and "Saved to" in finished
    assert all(item not in finished for item in ("SHA-256", task, state.approval, "[R1]"))
    with Capsule.open(root, task) as cap:
        assert len(cap.effect_ledger()) == 1
        assert ui.verified_report(cap, cap.load())[0] == output
        output.write_bytes(b"conflict")
        with pytest.raises(PocketError, match="bounded regular file|differs"):
            ui.verified_report(cap, cap.load())


def test_terminal_waits_once_per_phase_on_actual_completion_requests(monkeypatch, capsys):
    monkeypatch.setattr(LocalModel, "request", lambda _self, path, _payload: {"path": path})
    view = ui.TaskView()
    view.phase, view.last_wait = "PLANNING", None
    model = view.model(ui.ENDPOINT)
    assert model.request("/props") == {"path": "/props"}
    assert not capsys.readouterr().out
    model.request("/v1/chat/completions")
    model.request("/v1/chat/completions")
    assert capsys.readouterr().out.count("waiting for the local model") == 1
    view.phase = "RUNNING"
    model.request("/v1/chat/completions")
    assert "Analyzing documents" in capsys.readouterr().out


def test_financial_library_uses_fresh_copies_of_the_existing_fixture(tmp_path):
    source = Path(__file__).resolve().parents[1]/"data/fixtures/risk"
    first, second = fresh_demo(tmp_path, "risk"), fresh_demo(tmp_path, "risk")
    assert first != second
    for name in ("policy.md", "incidents.txt"):
        for task in (first, second):
            assert (task/"workspace/source"/name).read_bytes() == (source/name).read_bytes()


def test_prompt_first_can_cancel_and_review_later_without_exiting(tmp_path, scripted, monkeypatch, capsys):
    store = tmp_path/"tasks"
    store.mkdir()
    source = Path(__file__).resolve().parents[1]/"data/fixtures/risk"
    monkeypatch.setattr(ui.TaskView, "model", lambda _self, _endpoint: scripted)
    commands = iter(["Skip this task", "/cancel", "/demo", "/back", "Compare the Reviewer Counts",
                     str(source), "2", "/resume", "/back", "/history", "/back", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(commands))
    ui.terminal(store, None, {})
    output = capsys.readouterr().out
    home, rest = output.split("Task\n", 1)
    assert all(command in home for command in ("/resume", "/demo", "/help", "/exit"))
    assert "/new" not in home and "/details" not in home
    assert "Approve and publish" in rest and "Review pending" in rest
    (root, task, state), = discover(store)
    assert state.contract.original_request == "Compare the Reviewer Counts"
    assert state.status == "WAITING_APPROVAL"
    with Capsule.open(root, task) as cap:
        assert not cap.effect_ledger()
    output_path = root/"workspace/output/report.md"
    assert not output_path.exists()

    commands = iter(["/history", "1", "1", f"approve {state.approval}", "2", "/exit"])
    ui.terminal(store, None, {})
    finished = capsys.readouterr().out
    assert "Report published" in finished and "Back to home" in finished
    assert output_path.is_file()
    with Capsule.open(root, task) as cap:
        assert len(cap.effect_ledger()) == 1


def test_interrupt_during_execution_saves_pause_and_returns_home(tmp_path, scripted, monkeypatch, capsys):
    store = tmp_path/"tasks"
    store.mkdir()
    monkeypatch.setattr(ui.TaskView, "model", lambda _self, _endpoint: scripted)

    def interrupt(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(scripted, "propose_plan", interrupt)
    commands = iter(["/demo", "2", "/history", "/back", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(commands))
    ui.terminal(store, None, {})
    output = capsys.readouterr().out
    assert "Paused · progress saved" in output and "Task history" in output
    assert discover(store)[0][2].status == "PAUSED"


def test_report_wraps_and_numbers_citations_without_changing_source(monkeypatch, capsys):
    monkeypatch.setattr(ui.shutil, "get_terminal_size", lambda _: os.terminal_size((36, 24)))
    markdown = ("# Report\n\n## Findings\n"
                "- [R1] A longer claim that wraps \x1b[31m and uses [eB] before [eA].\n\n"
                "## Sources\n- [eB] policy.md (SHA-256 hidden)\n")
    passages = {"eA": {"path": "note.txt", "locator": "L1-L2"},
                "eB": {"path": "policy.md", "locator": "L4"}}
    ui.render_report(markdown, passages)
    rendered = capsys.readouterr().out
    assert "\x1b" not in rendered and "[eB]" not in rendered and "SHA-256" not in rendered
    flattened = " ".join(rendered.split())
    assert "[1] before [2]" in flattened and "[1] policy.md" in flattened
    assert max(len(row) for row in rendered.splitlines()) < 36
    assert "SHA-256 hidden" in markdown


@pytest.mark.parametrize(("columns", "os_name", "term", "ansi"), [
    (88, "posix", "xterm-256color", True),
    (36, "posix", "dumb", False),
    (36, "nt", "xterm-256color", False),
])
def test_home_screen_renders_header_and_aligned_shortcuts(monkeypatch, capsys, columns, os_name, term, ansi):
    monkeypatch.setattr(ui.shutil, "get_terminal_size", lambda _: os.terminal_size((columns, 24)))
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(ui, "os", SimpleNamespace(name=os_name, environ=os.environ))
    monkeypatch.setenv("TERM", term)
    monkeypatch.delenv("WT_SESSION", raising=False)
    monkeypatch.delenv("NO_COLOR", raising=False)
    prompts = []
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or "/exit")
    storage = r"F:\PocketAgentUSB\tasks" if os_name == "nt" else "/Volumes/ESD-USB/PocketAgentUSB/tasks"
    platform = "windows-x64" if os_name == "nt" else "macos-arm64"
    ui.terminal(None, None, {
        "assets": {"model": "Llama-3.2-Q8_0.gguf", "platform": platform}, "task_root": storage,
    })
    output = capsys.readouterr().out
    for sgr in ("1;36", "32", "2"):
        assert (f"\x1b[{sgr}m" in output) == ansi
    plain = re.sub(r"\x1b\[[0-9;]*m", "", output)
    frame = [row for row in plain.splitlines() if row.startswith(("+", "|"))]
    assert frame[0] == frame[-1]
    assert all(row.startswith("| ") and row.endswith(" |") and len(row) == len(frame[0])
               for row in frame[1:-1])
    body = " ".join(" ".join(row[2:-2].split()) for row in frame[1:-1])
    assert "PocketAgent" in body and "Portable intelligence. Persistent progress." in body
    assert "Llama-3.2 (Q8_0)" in body and platform in body and "Local inference ready" in body
    assert storage in "".join(body.split())
    actions = plain.split("  QUICK ACTIONS\n", 1)[1].splitlines()[:4]
    assert actions == [
        "  /resume    Continue a saved task",
        "  /demo      Explore sample tasks",
        "  /help      View all commands",
        "  /exit      Close session",
    ]
    assert "·" not in plain
    assert "Describe a document task in your own words." in " ".join(plain.split())
    assert max(len(row) for row in plain.splitlines()) < columns
    assert prompts == ["\n  Task or shortcut > "]


def test_home_screen_keeps_diagnostics_available(capsys):
    diagnostics = {
        "assets": {"model": "local-test-model.gguf", "platform": "macos-arm64"},
        "platform": "Darwin", "architecture": "arm64", "packages_mode": "bundled", "python": "3.13.9",
        "task_root": "/example/tasks", "endpoint": "http://127.0.0.1:18766",
        "model_server": {"backend": "fixture-backend"},
    }
    ui.startup()
    startup = capsys.readouterr().out
    assert "Checking local inference" in startup and "ready" not in startup
    ui.show_home(diagnostics)
    home = capsys.readouterr().out
    assert "local-test-model" in home and "macos-arm64" in home and "/example/tasks" in home
    ui.show_environment(diagnostics)
    details = capsys.readouterr().out
    for value in ("3.13.9", "127.0.0.1", "fixture-backend"):
        assert value in details and value not in home
