"""Discover and inspect existing capsules. The domain database is the only task catalog."""
from contextlib import redirect_stdout
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import sqlite3
import uuid

from pocketagent import cli
from pocketagent.documents import Corpus, digest
from pocketagent.paths import PocketError, checked_path, read_regular, workspace_root
from pocketagent.publication import draft_bytes
from pocketagent.state import Capsule, exclusive_lock

from init_demo import create_fixture

GARDEN_GOAL = "Compare the scheduled watering start and the observed irrigation time. Cite each."
ENDPOINT = "http://127.0.0.1:18766"
TERMINAL = {"COMPLETED", "CANCELLED", "FAILED"}


def safe_text(value):
    """Keep controls in untrusted source text from acting as terminal instructions."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode("ascii") for c in str(value))


def show_markdown(data):
    # Preserve line breaks for reading; escape other controls in untrusted report text.
    print("\n".join(safe_text(line) for line in data.decode("utf-8").split("\n")))


def workspace_name(tasks, label):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return checked_path(tasks, f"{label}-{stamp}-{uuid.uuid4().hex[:12]}")


def fresh_demo(tasks, fixture="garden"):
    root = workspace_name(tasks, "financial" if fixture == "risk" else fixture)
    create_fixture(root, fixture)
    return root


def import_source(tasks, selected):
    source = workspace_root(selected)
    if tasks.is_relative_to(source):
        raise PocketError("Select a document folder separate from the task store itself")
    corpus = Corpus(source)
    try:
        if not corpus.docs:
            raise PocketError("The selected document folder is empty")
        root = workspace_name(tasks, "analysis")
        dest = checked_path(root, "workspace/source")
        dest.mkdir(parents=True, exist_ok=False)
        for doc in corpus.docs.values():
            data = read_regular(checked_path(source, doc["path"]), 8_000_000)
            if digest(data) != doc["version"]:
                raise PocketError("Selected source changed during import")
            out = checked_path(dest, doc["path"])
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("xb") as f:
                f.write(data)
        return root
    finally:
        corpus.close()


def capsule_paths(tasks, *, skip_unavailable=False):
    for entry in sorted(tasks.iterdir()):
        try:
            root = checked_path(tasks, entry.name)
            if not root.is_dir():
                continue
            directory = checked_path(root, "capsules")
            if directory.is_dir():
                for item in sorted(directory.iterdir()):
                    if re.fullmatch(r"t[0-9a-f]{32}", item.name):
                        yield root, item.name
        except (OSError, PocketError) as exc:
            if not skip_unavailable:
                raise
            print(f"Unavailable workspace {safe_text(entry.name)}: {safe_text(exc)}")


def discover(tasks):
    rows = []
    for root, task in capsule_paths(tasks, skip_unavailable=True):
        try:
            with Capsule.open(root, task) as cap:
                s = cap.load()
                rows.append((root, task, s))
        except (OSError, sqlite3.Error, ValueError, PocketError) as exc:
            print(f"Unavailable capsule {safe_text(root.name)}/{task}: {safe_text(exc)}")
    return sorted(rows, key=lambda row: row[2].updated, reverse=True)


def run_cli(args):
    """Start and resume return the public CLI summary. Approval always uses the real terminal."""
    if args[0] in {"approve", "reject"}:
        return cli.main(args)
    output = io.StringIO()
    with redirect_stdout(output):
        code = cli.main(args)
    if code not in {0, 3}:
        raise PocketError("CLI command failed; inspect the error and preserved task")
    return json.loads(output.getvalue())


def inspect_task(root, task, prior_evidence=None, *, detail=False):
    with Capsule.open(root, task) as cap:
        s = cap.load()
        print(f"\n{safe_text(s.contract.original_request)}\n[{s.status}]  Task {task}  Run {s.run_id}  Revision {s.revision}")
        if s.reason:
            print("Reason:", safe_text(s.reason))
        print("Requirements:", json.dumps(s.contract.requirements, ensure_ascii=True))
        print(f"Budget: {s.usage.iterations}/{s.limits.iterations} decisions, "
              f"{s.usage.tools}/{s.limits.tools} tools, {s.usage.replans}/{s.limits.replans} replans, "
              f"{s.usage.active_ms}/{s.limits.active_ms} active ms; authorized review extension {s.additional_review_calls}.")
        if s.plan:
            for step in s.plan.steps:
                status = "completed" if step.step_id in s.completed else "pending"
                print(f"  [PLAN {status}] {step.step_id}  {safe_text(step.objective)}")
        evidence = dict(cap.objects("evidence"))
        for eid, e in evidence.items():
            print(f"  [EVIDENCE] {eid}  {safe_text(e['path'])} {safe_text(e['locator'])}  {e['version'][:12]}")
            if detail:
                print("    " + safe_text(e["text"][:480]))
        for cid, c in cap.objects("claim"):
            print(f"  [CLAIM] {cid}  {safe_text(c['statement'])}  {', '.join(c['evidence_ids'])}")
        if s.recovery:
            r = s.recovery
            print(f"[RECOVERY] {r.get('prior_run') or '(first run)'} -> {r.get('new_run')}  route={r.get('route')}")
            print("  Preserved steps:", r.get("preserved_steps", []), " Invalidated:", r.get("invalidated", []))
            print("  Manifest delta:", {k:r.get(k, []) for k in ("added","modified","deleted")})
            if prior_evidence is not None:
                print("  Previously stored evidence still valid:", sorted(prior_evidence & evidence.keys()))
        print("Approval:", s.approval or "(none)")
        events = cap.db.execute("SELECT rev,kind,data FROM events ORDER BY rev DESC LIMIT 12").fetchall()
        for rev, kind, data in reversed(events):
            event = json.loads(data)
            print(f"  [rev {rev}] {kind} {safe_text(event.get('tool', ''))} {safe_text(event.get('outcome', ''))}")
        if detail:
            artifact = cap.get(s.artifact, "artifact") if s.artifact else None
            if artifact:
                print("Draft and cited passages:", json.dumps(cli.summary(cap, show=True)["cited_passages"], ensure_ascii=True))
                print(f"Version {artifact['version']}  SHA-256 {artifact['sha256']}  workspace/output/{safe_text(s.contract.target)}")
                show_markdown(draft_bytes(cap, artifact))
            for action in cap.effect_ledger():
                print("[LEDGER]", json.dumps(action, ensure_ascii=True))
                receipt = action.get("receipt")
                if receipt:
                    output = checked_path(root, "workspace/output/" + s.contract.target)
                    data = read_regular(output, 1_000_000)
                    print("  Current output SHA-256:", digest(data), "receipt matches:", digest(data) == receipt["sha256"])
                    show_markdown(data)
        return s


def transfer_hashes(tasks):
    """Hash closed, locked workspace files without opening either SQLite database."""
    result = {}
    for root, task in capsule_paths(tasks):
        folder = checked_path(root, f"capsules/{task}")
        with exclusive_lock(checked_path(folder, "owner.lock")):
            hashes = {}
            for base in (checked_path(root, "workspace"), folder):
                for path in sorted(base.rglob("*")):
                    rel = path.relative_to(root).as_posix()
                    verified = checked_path(root, rel)
                    if rel in {"workspace/identity.lock", f"capsules/{task}/owner.lock"} or verified.is_dir():
                        continue
                    if not verified.is_file():
                        raise PocketError("Unexpected file type in closed task")
                    with verified.open("rb") as stream:
                        hashes[rel] = hashlib.file_digest(stream, "sha256").hexdigest()
            result[f"{root.name}/{task}"] = hashes
    return result
