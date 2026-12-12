from contextlib import closing
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from pocketagent import sqlite_bootstrap
from pocketagent.engine import Engine
from pocketagent.graph import run_graph
from pocketagent.paths import PocketError
from pocketagent.state import Capsule


@pytest.fixture
def macos_seed(monkeypatch):
    monkeypatch.setattr(sqlite_bootstrap, "sys", SimpleNamespace(platform="darwin"))


def test_capsule_opens_seeded_files_before_first_sqlite_write(root, scripted, macos_seed, monkeypatch):
    connect = sqlite3.connect
    opened = set()

    def require_seed(database, *args, **kwargs):
        # Emulate the exFAT prerequisite even on hosts with a different filesystem.
        if isinstance(database, Path) and database.name in {"state.sqlite", "graph.sqlite"}:
            with database.open("rb") as stream:
                assert stream.read(16) == b"SQLite format 3\0"
            opened.add(database.name)
        return connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", require_seed)
    task = Capsule.create(root, "Compare policy and incident", [])
    with Capsule.open(root, task) as cap:
        paused = run_graph(Engine(cap, scripted), steps=2)
        assert paused.status == "PAUSED"
        assert cap.db.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        graph = cap.folder / "graph.sqlite"
    with Capsule.open(root, task) as cap:
        resumed = run_graph(Engine(cap, scripted), steps=1)
        assert resumed.run_id != paused.run_id
        assert resumed.usage.iterations == paused.usage.iterations + 1
    with closing(connect(graph)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert opened == {"state.sqlite", "graph.sqlite"}


def test_seed_preserves_existing_file_and_refuses_orphaned_journal(tmp_path, macos_seed):
    path = tmp_path / "state.sqlite"
    path.write_bytes(b"preserve existing bytes for inspection")
    sqlite_bootstrap.prepare_database(path)
    assert path.read_bytes() == b"preserve existing bytes for inspection"
    path = tmp_path / "graph.sqlite"
    journal = path.with_suffix(".sqlite-wal")
    journal.write_bytes(b"preserve journal")
    with pytest.raises(PocketError, match="remaining journal"):
        sqlite_bootstrap.prepare_database(path)
    assert not path.exists() and journal.read_bytes() == b"preserve journal"
