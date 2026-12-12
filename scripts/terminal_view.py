"""Foreground views for the existing PocketAgent CLI and task records."""
from html import unescape
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import textwrap

from pocketagent import cli
from pocketagent.documents import digest
from pocketagent.model import LocalModel
from pocketagent.paths import PocketError, checked_path, read_regular
from pocketagent.state import Capsule
from portable_tasks import ENDPOINT, TERMINAL, discover, fresh_demo, import_source, safe_text, show_markdown

LIBRARY_GOAL = "Compare the standard camera loan duration and the actual C8 return duration. Cite each."
ARCHIVE_GOAL = "Use the current record to report the maximum permitted archive temperature."
ARCHIVE_PAUSE_AFTER = 3
SHORTCUTS = (
    ("/resume", "Continue a saved task"),
    ("/demo", "Explore sample tasks"),
    ("/help", "View all commands"),
    ("/exit", "Close session"),
)
HELP = (
    "Type a document task to begin. PocketAgent will ask for the source folder.",
    "/resume   Continue a saved task",
    "/demo     Choose a synthetic demo with the local model",
    "/history  Find a past task or report",
    "/status   View the selected task",
    "/approve  Review and approve the selected draft",
    "/reject   Review and reject the selected draft",
    "/details  Show task JSON, revisions, budgets and ledger",
    "/details logs   Show runtime information and logs",
    "/open [folder]  Open a verified result or its folder",
    "/new      Ask for a task first",
    "/back or /cancel  Return home without taking an action",
    "Ctrl+C during execution requests a saved pause. /exit closes the session.",
)
BACK = {"", "/back", "/cancel"}
PHASES = {"PLANNING": "Planning", "RUNNING": "Analyzing documents", "VERIFYING": "Drafting and checking citations"}
READ_TOOLS = {
    "list_files": "List source files", "search_documents": "Search documents",
    "read_document": "Read a document",
}


def screen_width():
    return max(16, min(100, shutil.get_terminal_size((88, 24)).columns - 1))


def ansi_enabled():
    return (sys.stdout.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"
            and (os.name != "nt" or bool(os.environ.get("WT_SESSION"))))


def line(content="", *, indent="", continuation=None, strong=False):
    """Wrap terminal-safe text using the current screen width."""
    text = textwrap.fill(safe_text(content), width=screen_width(), initial_indent=indent,
                         subsequent_indent=indent if continuation is None else continuation)
    print(f"\x1b[1;36m{text}\x1b[0m" if strong and ansi_enabled() else text, flush=True)


def heading(title):
    print()
    line(title, strong=True)


def label(stage, content):
    line(f"{stage}  {content}", indent="  ")


def ask(prompt):
    """Treat navigation input as cancel without changing task state."""
    value = input(prompt).strip()
    return None if value.casefold() in BACK else value


def startup():
    line("Checking local inference…", indent="  ")


def home_header(diagnostics):
    assets = diagnostics.get("assets", {})
    model = assets.get("model", "Unknown")
    if model.lower().endswith(".gguf"):
        model = model[:-5]
        if match := re.fullmatch(r"(.+)[.-]((?:I?Q\d[\d_A-Z]*|BF16|F16|F32))", model, re.IGNORECASE):
            model = f"{match[1]} ({match[2]})"
    width = min(screen_width(), 72) - 4
    color = ansi_enabled()

    def paint(text, sgr):
        return f"\x1b[{sgr}m{text}\x1b[0m" if color else text

    rule = paint("+" + "-"*(width+2) + "+", "2")
    side = paint("|", "2")
    rows = (
        ("PocketAgent", "1;36"),
        ("Portable intelligence. Persistent progress.", "2"),
        ("", "2"),
        (f"Model     {model}", "2"),
        (f"Platform  {assets.get('platform') or diagnostics.get('platform', 'Unknown')}", "2"),
        (f"Storage   {diagnostics.get('task_root', 'Unknown')}", "2"),
        ("Local inference ready", "32"),
    )
    print(rule)
    for content, sgr in rows:
        for segment in textwrap.wrap(safe_text(content), width, break_on_hyphens=False) or [""]:
            print(f"{side} {paint(segment.ljust(width), sgr)} {side}")
    print(rule, flush=True)


def show_home(diagnostics):
    print()
    home_header(diagnostics)
    print()
    line("QUICK ACTIONS", indent="  ", strong=True)
    for command, description in SHORTCUTS:
        line(description, indent=f"  {command:<11}", continuation=" "*13)
    print()
    line("Describe a document task in your own words.", indent="  ")


def show_environment(diagnostics):
    heading("Local runtime")
    label("Model", diagnostics["assets"]["model"])
    label("Platform", f"{diagnostics['platform']} {diagnostics['architecture']} · "
          f"{diagnostics['packages_mode']} Python {diagnostics['python']}")
    label("Task storage", diagnostics["task_root"])
    label("Inference", f"{diagnostics['endpoint']} · {diagnostics['model_server']['backend']}")


class WaitingModel(LocalModel):
    def __init__(self, endpoint, waiting):
        super().__init__(endpoint)
        self.waiting = waiting

    def request(self, path, payload=None):
        if path == "/v1/chat/completions":
            self.waiting()
        return super().request(path, payload)


def render_report(markdown, passages):
    """Render the generated report format, with a display-only citation index."""
    numbers = {}

    def citation(match):
        key = match[1]
        if key not in passages:
            return match[0]
        return f"[{numbers.setdefault(key, len(numbers)+1)}]"

    for row in markdown.splitlines():
        if row == "## Sources":
            # Render this generated metadata section below from its bound source records.
            break
        if row.startswith(("# ", "## ")):
            heading(row.lstrip("# "))
        elif row:
            text = re.sub(r"(?<!\\)\[([a-zA-Z0-9]+)\]", citation, row)
            if text.startswith("- "):
                text = re.sub(r"^\[R[0-9]+\] ", "", text[2:])
                line(unescape(re.sub(r"\\([\\\[\]*_`#|])", r"\1", text)),
                     indent="  • ", continuation="    ")
            else:
                line(unescape(text), indent="  ")
    if numbers:
        heading("Sources")
        for key, number in numbers.items():
            passage = passages[key]
            label(f"[{number}]", f"{passage['path']} · {passage['locator']}")


def verified_report(cap, state):
    """Match current output bytes against the successful, consumed publication receipt."""
    action = next((a for a in cap.effect_ledger() if a["action_id"] == state.intent), None)
    receipt = action and action["receipt"]
    artifact = cap.get(state.artifact, "artifact", current=False)
    target = "workspace/output/" + (state.contract.target or "")
    if (state.status != "COMPLETED" or not receipt or not receipt["consumed"] or not artifact
            or action["target"] != target or action["approval"] != receipt["approval"]
            or action["expected_sha256"] != receipt["sha256"] or artifact["sha256"] != receipt["sha256"]):
        raise PocketError("No matching verified publication receipt; see /details")
    output = checked_path(cap.root, target)
    data = read_regular(output, artifact["size"])
    if digest(data) != receipt["sha256"]:
        raise PocketError("Output differs from the verified receipt; see /details")
    return output, data, artifact


class TaskView:
    def __init__(self):
        self.selected = None
        self.preview = None

    def model(self, endpoint):
        return WaitingModel(endpoint, self.waiting)

    def waiting(self):
        if self.phase != self.last_wait:
            label(PHASES[self.phase], "waiting for the local model…")
            self.last_wait = self.phase

    @staticmethod
    def error(exc):
        print(f"  Task stopped · {safe_text(exc)}", file=sys.stderr, flush=True)

    def attach(self, cap):
        state = cap.load()
        self.selected = cap.root, state.contract.task_id
        self.revision = state.revision
        self.previous_steps = dict(state.completed)
        self.completed = set(state.completed)
        self.evidence = {key for key, _ in cap.objects("evidence")}
        self.phase = self.last_wait = None
        self.last_rejection = None

    def recovery(self, cap, report, evidence):
        heading("Recovery")
        label("Task", f"{self.selected[1][:9]}… · run {report['prior_run'][:9]}… → {report['new_run'][:9]}…")
        saved = self.evidence & evidence.keys()
        label("Valid evidence retained", len(saved))
        for key in sorted(saved):
            item = evidence[key]
            label("•", f"{item['path']} · {item['locator']}")
        preserved = set(report["preserved_steps"])
        affected = self.previous_steps.keys() - preserved
        invalidated = {step for step in affected if self.previous_steps[step] in report["invalidated"]}
        label("Steps", f"{len(preserved)} kept · {len(invalidated)} invalidated"
              + (f" · {len(affected - invalidated)} reopened" if affected - invalidated else ""))
        for step in sorted(preserved | invalidated):
            label("Kept" if step in preserved else "Invalidated", step)
        names = {d["document_id"]: d["path"] for _, manifest in cap.objects("manifest", current=False)
                 for d in manifest["documents"]}
        changes = [f"{kind}: {names.get(doc, doc)}" for kind in ("added", "modified", "deleted") for doc in report[kind]]
        label("Documents", "; ".join(changes) or "No changes")
        label("Recovery status", PHASES.get(report["route"], report["route"].replace("_", " ").title()))

    def checkpoint(self, cap):
        state = cap.load()
        self.phase = state.status
        if state.revision == self.revision:
            return
        events = cap.db.execute("SELECT kind,data FROM events WHERE rev>? ORDER BY rev", (self.revision,)).fetchall()
        evidence = dict(cap.objects("evidence"))
        steps = {step.step_id: step.objective for step in state.plan.steps} if state.plan else {}
        for kind, raw in events:
            event = json.loads(raw)
            if kind == "environment_checked" and state.recovery.get("prior_run"):
                self.recovery(cap, state.recovery, evidence)
            elif kind == "plan":
                heading("Plan")
                for i, objective in enumerate(steps.values(), 1):
                    label(f"{i}.", objective)
            elif kind == "action":
                tool = READ_TOOLS.get(event["tool"])
                if tool:
                    label(tool, event["outcome"].replace("_", " "))
            elif kind == "rejected":
                reason = state.observation.get("message", event["error"])
                if reason != self.last_rejection:
                    label("Check", reason)
                    self.last_rejection = reason
        for key in sorted(evidence.keys() - self.evidence):
            item = evidence[key]
            label("Passage collected", f"{item['path']} · {item['locator']}")
        for step in sorted(state.completed.keys() - self.completed):
            label("Step complete", steps.get(step, step))
        self.revision, self.evidence, self.completed = state.revision, set(evidence), set(state.completed)

    def review(self, review):
        binding = tuple(review[field] for field in ("task", "approval", "version", "sha256", "target", "operation"))
        if binding != self.preview:
            heading("Review draft")
            render_report(review["draft"], review["cited_passages"])
            label("Destination", review["target"])
            self.preview = binding

    def confirm(self, phrase):
        _, _, version, sha256, _, operation = self.preview
        label("Approval binding", f"v{version} · {operation}")
        label("SHA-256", sha256)
        line(f"Type exactly: {phrase}")
        return ask("confirm (/back to cancel) > ") or ""

    def finish(self, cap):
        self.checkpoint(cap)
        state = cap.load()
        if state.status not in {"WAITING_APPROVAL", "COMPLETED"}:
            show_status(state)


def show_status(state):
    heading("Paused · progress saved" if state.status == "PAUSED" else state.status.replace("_", " ").title())
    if state.reason:
        line(state.reason, indent="  ")
    if state.status == "PAUSED":
        line("Use /resume to continue, or /exit before moving the task.", indent="  ")


def open_report(output):
    if os.name == "nt":
        os.startfile(str(output))
    elif sys.platform == "darwin":
        subprocess.run(["/usr/bin/open", str(output)], check=True)
    else:
        raise PocketError("Open this path using your file manager")


def show_details(cap):
    state = cap.load()
    details = cli.summary(cap, show=bool(cap.get(state.artifact, "artifact")))
    details["snapshot"] = state.model_dump(mode="json")
    details["effect_ledger"] = cap.effect_ledger()
    details["events"] = [{"revision": rev, "run": run, "kind": kind, "data": json.loads(data), "utc": utc}
                         for rev, run, kind, data, utc in cap.db.execute("SELECT * FROM events ORDER BY rev")]
    print(json.dumps(details, ensure_ascii=True, indent=2))


def select_task(tasks, *, unfinished=False):
    rows = [row for row in discover(tasks) if not unfinished or row[2].status not in TERMINAL]
    heading("Resume a task" if unfinished else "Task history")
    for i, (_, _, state) in enumerate(rows, 1):
        label(f"{i}.", f"{state.contract.original_request} · {state.status.replace('_', ' ').title()}")
    if not rows:
        line("No saved tasks here yet.", indent="  ")
        return None
    choice = ask("Task number (/back to return) > ")
    if choice is None:
        return None
    if not choice.isascii() or not choice.isdigit() or not 1 <= int(choice) <= len(rows):
        raise PocketError("Choose a listed task number.")
    return rows[int(choice)-1][:2]


def result_screen(root, task):
    with Capsule.open(root, task) as cap:
        state = cap.load()
        output, data, artifact = verified_report(cap, state)
        passages = {key: cap.get(key, "evidence", current=False) for key in artifact["evidence"]}
        fresh = bool(cap.get(state.artifact, "artifact"))
    heading("Report published")
    render_report(data.decode("utf-8"), passages)
    label("Saved to", output.relative_to(root.parent).as_posix())
    if not fresh:
        line("Historical report. Source dependencies changed.", indent="  ")
    line("1  Open report    2  Back to home    3  Technical details", indent="  ")
    choice = ask("Result > ")
    if choice in {"1", "3"}:
        with Capsule.open(root, task) as cap:
            if choice == "1":
                path, _, _ = verified_report(cap, cap.load())
                open_report(path)
            else:
                show_details(cap)


def review_screen(view, root, task, *, action=None):
    with Capsule.open(root, task) as cap:
        if cap.load().status != "WAITING_APPROVAL":
            raise PocketError("This task has no pending approval.")
        review = cli.summary(cap, show=True)
    view.preview = None
    view.review(review)
    if action is None:
        line("1  Approve and publish    2  Review later    3  Reject", indent="  ")
        line("/exact  Original Markdown and approval binding", indent="  ")
        choice = ask("Review > ")
        if choice == "/exact":
            heading("Exact draft")
            label("SHA-256", review["sha256"])
            label("Operation", review["operation"])
            show_markdown(review["draft"].encode("utf-8"))
            choice = ask("Review [1 approve, 2 later, 3 reject] > ")
        action = {"1": "approve", "3": "reject"}.get(choice)
    if action is None:
        label("Saved", "Review pending. Open it again with /resume or /history.")
        return
    cli.main([action, "--root", str(root), "--task", task, "--approval", review["approval"]], display=view)
    with Capsule.open(root, task) as cap:
        status = cap.load().status
    if status == "COMPLETED":
        result_screen(root, task)


def task_screen(view, *, after_run=False, action=None):
    root, task = view.selected
    with Capsule.open(root, task) as cap:
        state = cap.load()
    if state.status == "WAITING_APPROVAL":
        review_screen(view, root, task, action=action)
    elif action:
        raise PocketError("This task has no pending approval.")
    elif state.status == "COMPLETED":
        result_screen(root, task)
    elif not after_run:
        show_status(state)


def archive_pause_instructions(root, task):
    with Capsule.open(root, task) as cap:
        state = cap.load()
        if state.status != "PAUSED":
            return
        evidence_saved = any(
            passage["path"] == "rules.md" and "18 degrees Celsius" in passage["text"]
            for _, passage in cap.objects("evidence")
        )
    if state.reason != "Requested safe boundary" or not evidence_saved:
        line("Archive checkpoint incomplete. The three-decision pause can occur before the rule is saved. "
             "Check /details before editing.", indent="  ")
        return
    heading("Archive evidence saved")
    line("Open this task's source file in a text editor:", indent="  ")
    print("  " + safe_text(checked_path(root, "workspace/source/rules.md")), flush=True)
    line("Replace 18 degrees Celsius with 16 degrees Celsius, then save and use /resume.", indent="  ")


def start_task(tasks, view, command, goal):
    from launcher import prepare_task, task_arguments

    if command == "/demo":
        heading("Demo library · synthetic documents")
        label("1.", "Cross-Device Recovery · Garden")
        line("Portable memory and durable execution", indent="     ")
        label("2.", "Autonomous Document Analysis · Library")
        line("Planning, document tools and grounded reporting · PB07", indent="     ")
        label("3.", "Version-Aware Recovery · Archive")
        line("Source-change detection and dependency invalidation · PB15", indent="     ")
        choice = ask("Demo number (/back to return) > ")
        if choice is None:
            return
        if choice == "1":
            setup = prepare_task(tasks, True)
        elif choice == "2":
            setup = (fresh_demo(tasks, "library"), LIBRARY_GOAL, [LIBRARY_GOAL], "synthetic-review.md", None)
        elif choice == "3":
            setup = (fresh_demo(tasks, "archive"), ARCHIVE_GOAL, [ARCHIVE_GOAL], "synthetic-review.md", ARCHIVE_PAUSE_AFTER)
        else:
            raise PocketError("Choose demo 1, 2 or 3.")
    else:
        if command == "/new":
            goal = ask("Document task (/back to return) > ")
            if goal is None:
                return
        selected = ask("Authorized source folder (/back to return) > ")
        if selected is None:
            return
        setup = (import_source(tasks, Path(selected)), goal, [goal], "report.md", None)
    heading("Task")
    line(setup[1], indent="  ")
    view.selected = None
    cli.main(task_arguments(*setup), display=view)
    if view.selected:
        task_screen(view, after_run=True)
        if command == "/demo" and choice == "3":
            archive_pause_instructions(*view.selected)


def show_logs(tasks):
    for name in ("launcher-startup.log", "llama-server.log"):
        path = checked_path(tasks.parent, "logs/"+name)
        label("Log", path)
        if path.is_file():
            with path.open("rb") as stream:
                stream.seek(max(0, os.fstat(stream.fileno()).st_size - 8192))
                for entry in stream.read(8192).decode("utf-8", errors="replace").splitlines()[-20:]:
                    line(entry)


def terminal(tasks, child, diagnostics):
    show_home(diagnostics)
    view = TaskView()
    while True:
        try:
            goal = input("\n  Task or shortcut > ").strip()
            command = goal.casefold()
            if command == "/exit":
                return
            if child is not None and child.poll() is not None:
                raise RuntimeError(f"Model process exited with status {child.returncode}. Inspect logs and restart.")
            if command in BACK:
                continue
            if command in {"/help", "?"}:
                heading("Help")
                for item in HELP:
                    line(item, indent="  ")
            elif command in {"/new", "/demo"} or not command.startswith("/"):
                start_task(tasks, view, command, goal)
            elif command in {"/resume", "/history"}:
                if selection := select_task(tasks, unfinished=command == "/resume"):
                    view.selected = selection
                    if command == "/resume":
                        root, task = selection
                        cli.main(["resume", "--root", str(root), "--task", task, "--endpoint", ENDPOINT], display=view)
                    task_screen(view, after_run=command == "/resume")
            elif command == "/details logs":
                show_environment(diagnostics)
                show_logs(tasks)
            elif command in {"/status", "/details", "/approve", "/reject", "/open", "/open folder"}:
                view.selected = view.selected or select_task(tasks)
                if view.selected is None:
                    continue
                root, task = view.selected
                if command in {"/status", "/approve", "/reject"}:
                    task_screen(view, action=command[1:] if command != "/status" else None)
                else:
                    with Capsule.open(root, task) as cap:
                        if command == "/details":
                            show_details(cap)
                        else:
                            output, _, _ = verified_report(cap, cap.load())
                            open_report(output.parent if command == "/open folder" else output)
            else:
                line("Unknown command. Use /help.")
        except KeyboardInterrupt:
            line("Back at home.")
        except (PocketError, OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as exc:
            view.error(exc)
