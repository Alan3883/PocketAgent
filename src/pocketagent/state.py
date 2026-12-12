"""Authoritative domain state, transactions and capsule locking."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from graphlib import CycleError, TopologicalSorter
import json
import os
from pathlib import Path
import sqlite3
from typing import Literal
import uuid

from pydantic import Field

from .model import compact
from .paths import PocketError, checked_name, checked_path, read_regular, workspace_root
from .schemas import Goal, Key, Plan, Strict, Text
from .sqlite_bootstrap import prepare_database


def uid(prefix: str) -> str:
    return prefix + uuid.uuid4().hex


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Contract(Strict):
    task_id: Key
    workspace_id: Key
    version: Literal[1] = 1
    original_request: Goal
    requirements: dict[Key, Text]
    target: str
    scope: Literal["workspace/source"] = "workspace/source"
    operation: Literal["create-only-markdown"] = "create-only-markdown"


class Limits(Strict):
    iterations: int = Field(20, ge=1, le=100)
    tools: int = Field(30, ge=1, le=150)
    replans: int = Field(3, ge=0, le=10)
    repairs: int = Field(2, ge=0, le=5)
    no_progress: int = Field(3, ge=1, le=10)
    active_ms: int = Field(600000, ge=1000, le=3600000)


class Usage(Strict):
    iterations: int = 0
    tools: int = 0
    replans: int = 0
    repairs: int = 0
    no_progress: int = 0
    active_ms: int = 0
    lease_ms: int = 0


class Snapshot(Strict):
    contract: Contract
    limits: Limits = Field(default_factory=Limits)
    usage: Usage = Field(default_factory=Usage)
    status: str = "CREATED"
    revision: int = 0
    run_id: str = ""
    plan_version: int = 0
    plan: Plan | None = None
    completed: dict[str, str] = Field(default_factory=dict)  # Step -> versioned result ID
    observation: dict = Field(default_factory=dict)
    manifest: dict[str, str] = Field(default_factory=dict)
    corpus_revision: str = ""
    artifact: str | None = None
    approval: str | None = None
    intent: str | None = None
    reason: str = ""
    additional_review_calls: int = Field(0,ge=0,le=10)
    model_identity: dict = Field(default_factory=dict)
    return_to: str = ""
    recovery: dict = Field(default_factory=dict)
    created: str = Field(default_factory=now)
    updated: str = Field(default_factory=now)


TRANSITIONS = {
    "CREATED": {"PLANNING", "RECOVERING"}, "PLANNING": {"RUNNING", "PAUSED", "BLOCKED", "RECOVERING"},
    "RUNNING": {"PLANNING", "VERIFYING", "PAUSED", "BLOCKED", "RECOVERING"},
    "VERIFYING": {"WAITING_APPROVAL", "RUNNING", "PAUSED", "BLOCKED", "RECOVERING"},
    "WAITING_APPROVAL": {"VERIFYING", "COMMITTING", "BLOCKED", "CANCELLED", "RECOVERING"},
    "COMMITTING": {"COMPLETED", "BLOCKED", "RECOVERING"},
    "RECOVERING": {"PLANNING", "RUNNING", "VERIFYING", "WAITING_APPROVAL", "COMMITTING", "PAUSED", "BLOCKED", "COMPLETED"},
    "PAUSED": {"RECOVERING","VERIFYING"}, "BLOCKED": {"RECOVERING"}, "COMPLETED": set(),
    "CANCELLED": set(), "FAILED": set(),
}


def validate_plan(plan: Plan, contract: Contract) -> None:
    steps = {s.step_id: s for s in plan.steps}
    reqs = {r for s in plan.steps for r in s.requirement_ids}
    if len(steps)!=len(plan.steps):
        raise PocketError("Each step_id must be unique")
    if reqs!=set(contract.requirements):
        raise PocketError("Plan requirement_ids must cover exactly: "+", ".join(contract.requirements))
    if any(set(s.depends_on)-steps.keys() for s in plan.steps):
        raise PocketError("depends_on must contain only step_id values in the proposed plan")
    try:
        tuple(TopologicalSorter({s.step_id: s.depends_on for s in plan.steps}).static_order())
    except CycleError as exc:
        raise PocketError("Plan contains a cycle") from exc


@contextmanager
def exclusive_lock(path: Path):
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags, 0o600), "r+b", buffering=0) as stream:
        try:
            if os.name == "nt":
                import msvcrt
                if os.fstat(stream.fileno()).st_size == 0:
                    stream.write(b"0")
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise PocketError("Another process owns the capsule lock") from exc
        yield  # Closing releases the OS lock, including after process termination.


DDL = """
CREATE TABLE task (one INTEGER PRIMARY KEY CHECK(one=1), rev INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE events (rev INTEGER PRIMARY KEY, run TEXT, kind TEXT, data TEXT, utc TEXT);
CREATE TABLE objects (id TEXT PRIMARY KEY, kind TEXT NOT NULL, body TEXT NOT NULL, valid INTEGER NOT NULL DEFAULT 1);
CREATE TABLE edges (parent TEXT REFERENCES objects(id), child TEXT REFERENCES objects(id),
                    reason TEXT, PRIMARY KEY(parent,child,reason));
CREATE INDEX edges_child ON edges(child);
PRAGMA user_version=1;
"""


def put(db, obj_id: str, kind: str, data: dict, parents=()) -> None:
    db.execute("INSERT INTO objects(id,kind,body) VALUES(?,?,?)", (obj_id, kind, compact(data)))
    db.executemany("INSERT OR IGNORE INTO edges VALUES(?,?,?)", [(p, obj_id, why) for p, why in parents])


class Capsule:
    def __init__(self, root: Path, folder: Path, db: sqlite3.Connection):
        self.root, self.folder, self.db = root, folder, db

    @classmethod
    def create(cls, raw: Path, goal: str, requirements: list[str], target: str | None = None, limits: Limits | None = None) -> str:
        root = workspace_root(raw)
        if not checked_path(root, "workspace/source").is_dir():
            raise PocketError("Create workspace/source with authorized documents first")
        if len(requirements) > 8:
            raise PocketError("At most eight acceptance requirements are supported")
        identity = checked_path(root, "workspace/identity")
        with exclusive_lock(checked_path(root, "workspace/identity.lock")):
            if not identity.exists():
                with identity.open("x", encoding="utf-8") as out:
                    out.write(uid("w"))
            workspace_id = read_regular(identity, 128).decode()
        task_id = uid("t")
        name = checked_name(target if target is not None else f"report-{task_id[1:9]}.md")
        if not name.lower().endswith(".md"):
            raise PocketError("The deliverable must be a Markdown filename")
        req = requirements or ["Answer the original request with source-backed findings."]
        contract = Contract(task_id=task_id, workspace_id=workspace_id, original_request=goal,
                            requirements={f"R{i}": r for i, r in enumerate(req, 1)}, target=name)
        snap = Snapshot(contract=contract, limits=limits or Limits())
        folder = checked_path(root, f"capsules/{task_id}")
        folder.mkdir(parents=True, exist_ok=False)
        (folder / "drafts").mkdir()
        with cls.open(root, task_id, initializing=True) as cap:
            cap.db.executescript("BEGIN IMMEDIATE;\n" + DDL)
            cap.db.execute("INSERT INTO task VALUES(1,0,?)", (snap.model_dump_json(),))
            cap.db.execute("INSERT INTO events VALUES(0,'','created','{}',?)", (snap.created,))
            cap.db.commit()
            with (folder / "manifest.json").open("x", encoding="utf-8") as stream:
                stream.write(compact({"schema": 1, "task_id": task_id, "workspace_id": workspace_id}))
        return task_id

    @classmethod
    @contextmanager
    def open(cls, raw: Path, task_id: str, *, initializing: bool = False):
        import re
        if not re.fullmatch(r"t[0-9a-f]{32}", task_id):
            raise PocketError("Invalid task ID")
        root = workspace_root(raw)
        folder = checked_path(root, f"capsules/{task_id}")
        if not folder.is_dir():
            raise PocketError("Task capsule does not exist")
        with exclusive_lock(checked_path(folder, "owner.lock")):
            for base in ("state.sqlite", "graph.sqlite"):
                for suffix in ("", "-wal", "-shm", "-journal"):
                    leaf = checked_path(folder, base + suffix)
                    if leaf.exists() and (not leaf.is_file() or leaf.stat().st_nlink != 1):
                        raise PocketError("Unsafe database file identity")
            path = folder / "state.sqlite"
            if not initializing and not path.is_file():
                raise PocketError("Missing domain database")
            if initializing:
                prepare_database(path)
            db = sqlite3.connect(path, isolation_level=None, timeout=2)
            db.row_factory = sqlite3.Row
            try:
                if not initializing:
                    if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                        raise PocketError("Unsupported capsule schema; preserve original for migration")
                    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
                        raise PocketError("Capsule integrity check failed")
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("PRAGMA journal_mode=DELETE")
                db.execute("PRAGMA synchronous=FULL")
                cap = cls(root, folder, db)
                if not initializing:
                    m = json.loads(read_regular(checked_path(folder, "manifest.json"), 4096))
                    snap = cap.load()
                    identity = read_regular(checked_path(root, "workspace/identity"), 128).decode()
                    if (snap.contract.task_id != task_id or snap.contract.workspace_id != identity or
                            m != {"task_id": task_id, "workspace_id": identity, "schema": 1}):
                        raise PocketError("Workspace/capsule identity mismatch")
                yield cap
            finally:
                db.close()

    def load(self) -> Snapshot:
        row = self.db.execute("SELECT rev,body FROM task WHERE one=1").fetchone()
        if not row:
            raise PocketError("Missing domain state")
        s = Snapshot.model_validate_json(row["body"])
        if s.revision != row["rev"] or s.status not in TRANSITIONS:
            raise PocketError("Invalid domain state revision or status")
        return s

    @contextmanager
    def change(self, old: Snapshot, kind: str, data: dict | None = None):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            current = self.load()
            if current.revision != old.revision:
                raise PocketError("Stale decision revision")
            new = current.model_copy(deep=True)
            yield new
            if new.status != current.status and new.status not in TRANSITIONS[current.status]:
                raise PocketError(f"Illegal transition {current.status} -> {new.status}")
            if new.contract != current.contract or new.limits != current.limits:
                raise PocketError("Immutable contract or limits changed")
            if new.additional_review_calls != current.additional_review_calls and (
                    kind != "human_review_budget" or new.additional_review_calls <= current.additional_review_calls):
                raise PocketError("Review budget increases require an explicit human grant")
            for counter in ("iterations", "tools", "replans", "active_ms"):
                if getattr(new.usage, counter) < getattr(current.usage, counter):
                    raise PocketError("Budget usage cannot decrease")
            if new.plan:
                validate_plan(new.plan, new.contract)
            if new.status == "COMPLETED" and (not new.intent or not self.get("receipt"+new.intent, "receipt", current=False)):
                raise PocketError("Verified effect receipt required")
            if new.status == "PAUSED" and current.status not in {"PAUSED","RECOVERING"}:
                new.return_to = current.status
            new.revision, new.updated = current.revision + 1, now()
            Snapshot.model_validate(new.model_dump())
            self.db.execute("UPDATE task SET rev=?,body=? WHERE one=1 AND rev=?",
                            (new.revision, new.model_dump_json(), current.revision))
            self.db.execute("INSERT INTO events VALUES(?,?,?,?,?)",
                            (new.revision, new.run_id, kind, compact(data or {}), new.updated))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def get(self, obj_id: str | None, kind: str | None = None, *, current=True) -> dict | None:
        row = self.db.execute("SELECT kind,body,valid FROM objects WHERE id=?", (obj_id,)).fetchone()
        if not row or (kind and row["kind"] != kind) or (current and not row["valid"]):
            return None
        return json.loads(row["body"])

    def objects(self, kind: str, *, current=True):
        return [(r[0], json.loads(r[1])) for r in self.db.execute(
            "SELECT id,body FROM objects WHERE kind=? AND (valid=1 OR ?=0) ORDER BY rowid", (kind, int(current)))]

    def effect_ledger(self):
        rows=[]
        snap=self.load()
        for iid,intent in self.objects("intent",current=False):
            receipt=self.get("receipt"+iid,"receipt",current=False)
            status="SUCCEEDED" if receipt else "BLOCKED" if snap.status=="BLOCKED" else "PREPARED"
            rows.append({"action_id":iid,"status":status,"tool":intent["tool"],"approval":intent["approval"],
                         "target":intent["target"],"expected_sha256":intent["sha256"],"receipt":receipt})
        return rows

    def pause(self, reason: str):
        with self.change(self.load(), "paused") as s:
            s.return_to = s.status
            s.status, s.reason = "PAUSED", reason
