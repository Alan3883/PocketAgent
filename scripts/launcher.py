"""Single-window task management. Domain changes always go through the PocketAgent CLI."""
import argparse
from contextlib import closing, contextmanager
import json
from pathlib import Path
import platform
import signal
import sqlite3
import sys
import tempfile

import local_server
from pocketagent import cli
from pocketagent.model import LocalModel
from pocketagent.paths import PocketError, checked_name, checked_path
from pocketagent.sqlite_bootstrap import prepare_database
from pocketagent.state import Capsule, exclusive_lock
from portable_tasks import (ENDPOINT, GARDEN_GOAL, TERMINAL, discover, fresh_demo, import_source,
                            inspect_task, run_cli, safe_text, transfer_hashes)

ROOT = Path(__file__).resolve().parents[1]
PORT = 18766
TEMPLATE = "a4aee8afcf2e0711942cf848899be66016f8d14a889ff9ede07bca099c28f715"
MENU = """
1  Start a new document task       2  Resume an unfinished task
3  View task history               4  Inspect task, draft and approval
5  Start a fresh Garden demo       6  Diagnostics
0  Save and exit"""


def identity(model):
    client = LocalModel(ENDPOINT)
    metadata = client.probe()
    path = Path(client.request("/props")["model_path"])
    if (not path.is_absolute() or path.resolve() != model.resolve()
            or metadata["backend"] != "b13023-7258196bf" or metadata["template_sha256"] != TEMPLATE
            or metadata["server_window"] != 8192):
        raise PocketError("Incompatible listener on port 18766. Inspect its owning application.")
    return metadata


def storage_check(cache):
    """Exercise the same file lock and two SQLite writers on the selected task volume."""
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        probe = Path(temp)
        with exclusive_lock(probe/"owner.lock"):
            try:
                with exclusive_lock(probe/"owner.lock"):
                    raise ValueError("This volume allowed two capsule owners")
            except PocketError:
                pass
        db = probe/"probe.sqlite"
        prepare_database(db)
        with closing(sqlite3.connect(db, timeout=0)) as first, closing(sqlite3.connect(db, timeout=0)) as second:
            first.execute("PRAGMA journal_mode=DELETE")
            first.execute("PRAGMA synchronous=FULL")
            first.execute("CREATE TABLE example(value INTEGER)")
            first.execute("INSERT INTO example VALUES (1)")
            try:
                second.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode not in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
                    raise
            else:
                raise ValueError("This volume allowed two SQLite writers")
            first.commit()
        with closing(sqlite3.connect(db)) as reopened:
            if reopened.execute("SELECT value FROM example").fetchone() != (1,):
                raise ValueError("SQLite data failed the reopen check")
    return {"exclusive_owner":True, "sqlite_writer_exclusion":True, "committed_row_reopened":True}


@contextmanager
def session(binary, model, logs, *, announce_owner=True):
    log = logs/"llama-server.log"

    def verified_identity():
        try:
            return identity(model)
        except (PocketError, KeyError, ValueError) as exc:
            message = f"Server answered /health but failed /props identity validation: {exc}."
            local_server.startup_note(log, message)
            raise PocketError(f"{message} See {log.with_name('launcher-startup.log')}.") from exc

    if local_server.health(PORT) == "ready":
        metadata = verified_identity()
        if input("Compatible existing server. Type reuse to borrow it: ").strip() != "reuse":
            raise PocketError("Port occupied. Exit its owning application before starting here.")
        print("Borrowed server. Its owner must stop it before ejecting the drive.")
        yield None, metadata
        return
    command = local_server.server_command(binary, model, PORT)
    with local_server.managed_server(command, logs, PORT, log=log) as child:
        metadata = verified_identity()
        if announce_owner:
            print(f"Ready. Launcher owns server PID {child.pid}.")
        yield child, metadata


def history(tasks, unfinished=False):
    rows = [row for row in discover(tasks) if not unfinished or row[2].status not in TERMINAL]
    for i, (root, task, state) in enumerate(rows, 1):
        steps = len(state.plan.steps) if state.plan else 0
        print(f"[{i}] {safe_text(state.contract.original_request)}\n    {state.status}  {task}  "
              f"{len(state.completed)}/{steps} steps  {state.updated}  {safe_text(root.name)}")
    if not rows:
        print("No matching tasks.")
    return rows


def choose_task(rows):
    if rows:
        choice = input("Task number (Enter to return): ").strip()
        if choice:
            if not choice.isascii() or not choice.isdigit() or not 1 <= int(choice) <= len(rows):
                raise PocketError("Choose a listed task number")
            return rows[int(choice)-1]
    return None


def review(root, task):
    state = inspect_task(root, task, detail=True)
    if state.status == "WAITING_APPROVAL":
        decision = input("Review action [approve / reject / Enter to leave pending]: ").strip()
        if decision in {"approve", "reject"}:
            code = run_cli([decision, "--root", str(root), "--task", task, "--approval", state.approval])
            if code == 0:
                inspect_task(root, task, detail=True)
        elif decision:
            raise PocketError("Unrecognized review action")


def prepare_task(tasks, demo):
    if demo:
        root = fresh_demo(tasks)
        goal, requirements, target, pause = GARDEN_GOAL, [GARDEN_GOAL], "synthetic-review.md", 2
    else:
        selected = input("Authorized source directory to copy into this task: ").strip()
        goal = input("Goal: ").strip()
        if not goal or not selected:
            raise PocketError("Provide a goal and a specific source directory")
        print("Enter one requirement per line. With no entries the displayed goal is the sole requirement.")
        requirements = []
        while line := input("Requirement (Enter to finish): ").strip():
            requirements.append(line)
        requirements = requirements or [goal]
        target = checked_name(input("New Markdown output filename: ").strip())
        if not target.lower().endswith(".md"):
            raise PocketError("Choose a .md output filename")
        boundary = input("Pause after how many graph decisions? (Enter for normal execution): ").strip()
        pause = int(boundary) if boundary else None
        if pause is not None and pause < 1:
            raise PocketError("Pause boundary must be positive")
        root = import_source(tasks, Path(selected))
    return root, goal, requirements, target, pause


def task_arguments(root, goal, requirements, target, pause):
    args = ["start", "--root", str(root), "--goal", goal, "--target", target, "--endpoint", ENDPOINT]
    for req in requirements:
        args.extend(["--requirement", req])
    if pause is not None:
        args.extend(["--pause-after", str(pause)])
    return args


def start(tasks, demo):
    root, goal, requirements, target, pause = prepare_task(tasks, demo)
    print(f"Workspace: {root.name}\nGoal: {safe_text(goal)}\nRequirements: {json.dumps(requirements)}\n"
          f"Target: workspace/output/{safe_text(target)}", flush=True)
    result = run_cli(task_arguments(root, goal, requirements, target, pause))
    inspect_task(root, result["task"])


def menu(tasks, child, diagnostics):
    while True:
        print(MENU)
        action = input("Select: ").strip()
        if child is not None and child.poll() is not None:
            raise RuntimeError(f"Model process exited with status {child.returncode}. Inspect logs and restart.")
        if action == "0":
            return
        try:
            if action in {"1", "5"}:
                start(tasks, action == "5")
            elif action == "3":
                history(tasks)
            elif action in {"2", "4"}:
                row = choose_task(history(tasks, unfinished=action == "2"))
                if row:
                    root, task, state = row
                    if action == "4" or state.status == "WAITING_APPROVAL":
                        review(root, task)
                    else:
                        with Capsule.open(root, task) as cap:
                            previous = {key for key, _ in cap.objects("evidence")}
                        run_cli(["resume", "--root", str(root), "--task", task, "--endpoint", ENDPOINT])
                        inspect_task(root, task, previous)
            elif action == "6":
                print(json.dumps(dict(diagnostics, health=local_server.health(PORT)), indent=2))
            else:
                print("Choose a listed option.")
        except (PocketError, OSError, ValueError, sqlite3.Error) as exc:
            print("Task operation stopped:", safe_text(exc), file=sys.stderr)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--development", action="store_true", help="use the prepared source checkout")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="check local packages, filesystem and assets")
    group.add_argument("--verify-files", action="store_true", help="compare every immutable packaged file with its build digest")
    group.add_argument("--transfer-hashes", action="store_true", help="hash closed tasks before opening them")
    group.add_argument("--classic", action="store_true", help="use the original numbered launcher menu")
    args = p.parse_args(argv)
    prior = signal.getsignal(signal.SIGTERM)
    def stop(_signum, _frame):
        raise SystemExit(130)
    signal.signal(signal.SIGTERM, stop)
    try:
        target = local_server.platform_key(platform.system(), platform.machine())
        bundled = (ROOT/"portable-manifest.json").is_file()
        if bundled == args.development:
            raise PocketError("Use the packaged Start entry point, or --development in a prepared checkout")
        if args.verify_files:
            if not bundled:
                raise PocketError("File inventory is available in a prepared distribution")
            manifest = json.loads((ROOT/"portable-manifest.json").read_bytes())
            index = checked_path(ROOT, "files.sha256.json")
            local_server.verify(index, manifest["files_index_sha256"])
            entries = json.loads(index.read_bytes())
            if len(entries) != manifest["payload_files"]:
                raise PocketError("Incomplete immutable file inventory")
            for rel, expected in entries.items():
                local_server.verify(checked_path(ROOT, rel), expected)
            print(json.dumps({"verified_files":len(entries), "index_sha256":manifest["files_index_sha256"]}))
            return 0
        home = ROOT if bundled else checked_path(ROOT, ".local/launcher-demo")
        home.mkdir(parents=True, exist_ok=True)
        tasks = checked_path(home, "tasks")
        tasks.mkdir(exist_ok=True)
        if args.transfer_hashes:
            print(json.dumps(transfer_hashes(tasks), indent=2, sort_keys=True))
            return 0
        report = cli.doctor(home, storage=True)
        if not report["exclusive_create"] or not report["fts5"]:
            raise PocketError("Storage exclusive creation and SQLite FTS5 are required")
        report["task_volume"] = storage_check(checked_path(home, "cache"))
        import pymupdf
        from langgraph.checkpoint.sqlite import SqliteSaver
        from pydantic_core import SchemaValidator
        report["native_imports"] = [pymupdf.__name__, SqliteSaver.__name__, SchemaValidator.__name__]
        assets, binary, model = local_server.verified_assets(ROOT, target)
        report.update(assets=assets, interpreter=sys.executable, packages_mode="bundled" if bundled else "development",
                      task_root=str(tasks), endpoint=ENDPOINT)
        if args.check:
            print(json.dumps(report, indent=2))
            return 0
        logs = checked_path(home, "logs")
        logs.mkdir(exist_ok=True)
        if args.classic:
            print(f"\nPocketAgent | {target} | {report['packages_mode']} Python {report['python']}\n"
                  f"{assets['model']} | {ENDPOINT}\nTasks: {tasks}\nStarting local inference…", flush=True)
        else:
            from terminal_view import startup, terminal
            startup()
        with session(binary, model, logs, announce_owner=args.classic) as (child, metadata):
            report["model_server"] = metadata
            (menu if args.classic else terminal)(tasks, child, report)
        print("Session closed. Owned model process and capsule handles released.", flush=True)
        return 0
    except (KeyboardInterrupt, EOFError):
        print("\nSession closed. Pending tasks remain on disk.", flush=True)
        return 0
    except (PocketError, OSError, ValueError, KeyError, RuntimeError, sqlite3.Error) as exc:
        print("Launcher stopped:", safe_text(exc), file=sys.stderr)
        return 2
    finally:
        signal.signal(signal.SIGTERM, prior)


if __name__ == "__main__":
    raise SystemExit(main())
