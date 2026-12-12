from contextlib import nullcontext
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]/"scripts"
sys.path.insert(0, str(SCRIPTS))
import launcher
import local_server
import portable_tasks as tasks
from pocketagent import cli
from pocketagent.paths import PocketError
from pocketagent.state import Capsule


@pytest.mark.parametrize(("system", "machine", "key"), [
    ("Darwin", "arm64", "macos-arm64"), ("Windows", "AMD64", "windows-x64"), ("Windows", "x86_64", "windows-x64")])
def test_supported_platform(system, machine, key):
    assert local_server.platform_key(system, machine) == key


def test_unsupported_platform():
    with pytest.raises(ValueError, match="Unsupported runtime"):
        local_server.platform_key("Darwin", "x86_64")


def test_task_volume_probe_and_unsafe_lock(tmp_path, monkeypatch):
    assert all(launcher.storage_check(tmp_path).values())
    assert not list(tmp_path.iterdir())
    monkeypatch.setattr(launcher, "exclusive_lock", lambda _: nullcontext())
    with pytest.raises(ValueError, match="two capsule owners"):
        launcher.storage_check(tmp_path)


def test_entry_uses_script_location_and_requires_its_own_interpreter(tmp_path):
    root = tmp_path/"bundle with spaces"
    shutil.copytree(SCRIPTS, root/"scripts")
    result = subprocess.run([sys.executable, "-I", "-S", "-B", str(root/"scripts/portable_entry.py"), "--check"],
                            cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode != 0
    assert "bundled interpreter" in result.stderr or "Unsupported runtime" in result.stderr


def test_immutable_payload_inventory_detects_changed_file(tmp_path, monkeypatch):
    payload = tmp_path/"Read Me.md"
    payload.write_bytes(b"original")
    index = tmp_path/"files.sha256.json"
    index.write_text(json.dumps({payload.name:hashlib.sha256(payload.read_bytes()).hexdigest()}))
    (tmp_path/"portable-manifest.json").write_text(json.dumps({"payload_files":1,
        "files_index_sha256":hashlib.sha256(index.read_bytes()).hexdigest()}))
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(local_server, "platform_key", lambda *args: "macos-arm64")
    assert launcher.main(["--verify-files"]) == 0
    payload.write_bytes(b"changed")
    assert launcher.main(["--verify-files"]) == 2
    assert not (tmp_path/"tasks").exists()


def test_missing_and_changed_bundled_assets_fail_closed(tmp_path, monkeypatch):
    root = tmp_path/"portable media"
    folder = root/"runtime/macos-arm64/backend"
    folder.mkdir(parents=True)
    binary = folder/"llama-server"
    expected = hashlib.sha256(b"pinned").hexdigest()
    metadata = {"archive_sha256":local_server.ASSETS["macos-arm64"][1], "files":{binary.name:expected}}
    index = json.dumps(metadata["files"], sort_keys=True, separators=(",", ":")).encode()
    monkeypatch.setitem(local_server.BACKEND_FILE_INDEX, "macos-arm64", hashlib.sha256(index).hexdigest())
    (root/"portable-manifest.json").write_text(json.dumps({"platforms":{"macos-arm64":{"backend":metadata}}}))
    with pytest.raises(FileNotFoundError):
        local_server.verified_assets(root, "macos-arm64")
    binary.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Digest"):
        local_server.verified_assets(root, "macos-arm64")
    binary.write_bytes(b"pinned")
    with pytest.raises(FileNotFoundError):
        local_server.verified_assets(root, "macos-arm64")
    (root/"models").mkdir()
    model = root/"models"/local_server.MODEL
    model.write_bytes(b"other")
    with pytest.raises(ValueError, match="Digest"):
        local_server.verified_assets(root, "macos-arm64")
    monkeypatch.setattr(local_server, "MODEL_SHA", hashlib.sha256(b"other").hexdigest())
    assert local_server.verified_assets(root, "macos-arm64")[1:] == (binary, model)


def test_fresh_workspaces_and_discovery_survive_a_move(tmp_path):
    store = tmp_path/"first location"
    store.mkdir()
    first, second = tasks.fresh_demo(store), tasks.fresh_demo(store)
    assert first != second
    ids = [Capsule.create(root, tasks.GARDEN_GOAL, []) for root in (first, second)]
    before = tasks.transfer_hashes(store)
    moved = store.rename(tmp_path/"different mount")
    assert tasks.transfer_hashes(moved) == before
    assert {r[1] for r in tasks.discover(moved)} == set(ids)
    with Capsule.open(moved/first.name, ids[0]):
        with pytest.raises(PocketError, match="lock"):
            tasks.transfer_hashes(moved)
    assert not list(moved.rglob("*.gguf"))


def test_authorized_import_is_bounded_and_isolated(tmp_path):
    store = tmp_path/"tasks"
    store.mkdir()
    source = tmp_path/"selected sources"
    source.mkdir()
    (source/"sample.md").write_text("Only this source.\n")
    root = tasks.import_source(store, source)
    assert (root/"workspace/source/sample.md").read_bytes() == (source/"sample.md").read_bytes()
    with pytest.raises(PocketError, match="separate"):
        tasks.import_source(store, tmp_path)
    (source/"unsupported.bin").write_bytes(b"x")
    with pytest.raises(PocketError, match="Unsupported"):
        tasks.import_source(store, source)


def test_damaged_task_does_not_hide_healthy_task(tmp_path, capsys):
    good = tasks.fresh_demo(tmp_path)
    good_id = Capsule.create(good, "Good task", [])
    bad = tasks.fresh_demo(tmp_path)
    bad_id = Capsule.create(bad, "Damaged task", [])
    (bad/"capsules"/bad_id/"state.sqlite").write_bytes(b"invalid")
    assert [row[1] for row in tasks.discover(tmp_path)] == [good_id]
    assert "Unavailable capsule" in capsys.readouterr().out


def test_menu_resume_inspection_and_rejection(tmp_path, scripted, monkeypatch, capsys):
    store = tmp_path/"tasks"
    store.mkdir()
    root = tasks.import_source(store, SCRIPTS.parent/"data/fixtures/risk")
    monkeypatch.setattr(cli, "LocalModel", lambda endpoint: scripted)
    row = tasks.run_cli(["start", "--root", str(root), "--goal", "Inspect the transfer", "--target", "audit.md",
                         "--pause-after", "2"])
    assert row["status"] == "PAUSED"
    commands = iter(["2", "1", "0"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(commands))
    launcher.menu(store, None, {})
    with Capsule.open(root, row["task"]) as cap:
        state = cap.load()
        assert state.status == "WAITING_APPROVAL" and state.run_id != row["run"]
        approval = state.approval
    commands = iter(["4", "1", "", "4", "1", "reject", "reject "+approval, "0"])
    launcher.menu(store, None, {})
    with Capsule.open(root, row["task"]) as cap:
        assert cap.load().status == "CANCELLED" and cap.effect_ledger() == []
    assert not (root/"workspace/output/audit.md").exists()
    assert launcher.history(store, unfinished=True) == []
    assert "Previously stored evidence still valid" in capsys.readouterr().out


def test_borrowed_server_stays_with_its_owner(tmp_path, monkeypatch):
    monkeypatch.setattr(local_server, "health", lambda _: "ready")
    monkeypatch.setattr(launcher, "identity", lambda _: {"model":"fixture"})
    monkeypatch.setattr("builtins.input", lambda _: "reuse")
    monkeypatch.setattr(local_server, "managed_server", lambda *a, **k: pytest.fail("unowned process"))
    with launcher.session(tmp_path/"unused", tmp_path/"model", tmp_path) as (child, metadata):
        assert child is None and metadata["model"] == "fixture"
    monkeypatch.setattr("builtins.input", lambda _: "")
    with pytest.raises(PocketError, match="Port occupied"), launcher.session(None, None, tmp_path):
        pytest.fail()


def test_mismatched_server_refused(tmp_path, monkeypatch):
    class WrongPath:
        def __init__(self, endpoint):
            assert endpoint == tasks.ENDPOINT
        def probe(self):
            return {"backend":"b13023-7258196bf", "template_sha256":launcher.TEMPLATE, "server_window":8192}
        def request(self, path):
            return {"model_path":str(tmp_path/"other"/local_server.MODEL)}
    monkeypatch.setattr(launcher, "LocalModel", WrongPath)
    with pytest.raises(PocketError, match="Incompatible"):
        launcher.identity(tmp_path/local_server.MODEL)


@pytest.mark.parametrize("interrupt",[False, True])
def test_managed_child_is_reaped_on_exit_and_interrupt(tmp_path, monkeypatch, interrupt):
    def refused(*args, **kwargs):
        raise ConnectionRefusedError
    monkeypatch.setattr(local_server.socket, "create_connection", refused)
    with pytest.raises(KeyboardInterrupt) if interrupt else nullcontext():
        with local_server.managed_server([sys.executable, "-c", "import time; time.sleep(30)"],
                                         tmp_path, 18799, check=lambda _: "ready", log=tmp_path/"local.log") as child:
            assert child.poll() is None
            assert json.loads((tmp_path/"server-18799.json").read_bytes())["child"] == child.pid
            if interrupt:
                raise KeyboardInterrupt
    assert child.poll() is not None
    assert not (tmp_path/"server-18799.json").exists()


def test_unexpected_exit_and_bounded_logs(tmp_path, monkeypatch):
    exited = subprocess.run([sys.executable, "-c", "pass"])
    class Dead:
        returncode = exited.returncode
        def poll(self):
            return self.returncode
    monkeypatch.setattr("builtins.input", lambda _: "5")
    with pytest.raises(RuntimeError, match="exited"):
        launcher.menu(tmp_path, Dead(), {})
    local_server.bounded_log(io.BufferedReader(io.BytesIO(b"abcd"*1024)), tmp_path/"test.log", limit=512)
    assert sorted(p.stat().st_size for p in tmp_path.glob("test.log*")) == [512, 512]
