import importlib.util
import errno
from pathlib import Path
import socket
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

spec=importlib.util.spec_from_file_location("local_server",Path(__file__).parents[1]/"scripts/local_server.py")
server=importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


def test_startup_timeout_reaps_only_own_child(tmp_path,monkeypatch):
    def refused(*_args,**_kwargs):
        raise ConnectionRefusedError
    monkeypatch.setattr(socket,"create_connection",refused)
    handles=[]
    real_popen=subprocess.Popen
    def start(*args,**kwargs):
        child=real_popen(*args,**kwargs)
        handles.append(child)
        return child
    monkeypatch.setattr(server.subprocess,"Popen",start)
    with pytest.raises(RuntimeError,match="startup"):
        server.supervise([sys.executable,"-c","import time; time.sleep(30)"],tmp_path,18799,startup_timeout=0)
    assert len(handles)==1 and handles[0].poll() is not None
    assert not (tmp_path/"server-18799.json").exists()


def test_existing_listener_prevents_launch(tmp_path,monkeypatch):
    from contextlib import nullcontext
    monkeypatch.setattr(socket,"create_connection",lambda *a,**k:nullcontext())
    with pytest.raises(ValueError,match="already in use"):
        server.supervise(["unused"],tmp_path,18799)
    assert not (tmp_path/"server-18799.json").exists()


@pytest.mark.parametrize("occupied", [False, True])
def test_windows_port_preflight_uses_exclusive_bind(tmp_path, monkeypatch, occupied):
    monkeypatch.setattr(server, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(socket, "SO_EXCLUSIVEADDRUSE", -5, raising=False)
    probe = MagicMock()
    monkeypatch.setattr(socket, "socket", lambda *args: probe)
    # The old preflight surfaced this exception before spawning the backend.
    monkeypatch.setattr(socket, "create_connection", MagicMock(side_effect=TimeoutError("timed out")))
    if occupied:
        probe.__enter__.return_value.bind.side_effect = OSError(errno.EADDRINUSE, "already in use")
        spawn = MagicMock()
        monkeypatch.setattr(subprocess, "Popen", spawn)
        with pytest.raises(RuntimeError, match="Loopback port preflight"):
            with server.managed_server(["unused"], tmp_path, 18766, log=tmp_path/"llama-server.log"):
                pytest.fail("unexpected child")
        spawn.assert_not_called()
        assert "already in use" in (tmp_path/"launcher-startup.log").read_text()
    else:
        server.check_port(18766)
    probe.__enter__.return_value.setsockopt.assert_called_once_with(socket.SOL_SOCKET, -5, 1)
    probe.__enter__.return_value.bind.assert_called_once_with(("127.0.0.1", 18766))
    socket.create_connection.assert_not_called()


def test_readiness_retries_timeout_and_logs_loading(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "check_port", lambda port: None)
    outcomes = iter(("timeout", "loading", "ready"))
    with server.managed_server([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, 18799,
                               check=lambda port: next(outcomes), log=tmp_path/"llama-server.log") as child:
        assert child.poll() is None
    log = (tmp_path/"launcher-startup.log").read_text()
    assert all(f"HTTP /health: {value}" in log for value in ("timeout", "loading", "ready"))
    assert child.poll() is not None


def test_windows_native_loader_exit_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(server, "check_port", lambda port: None)
    child = SimpleNamespace(pid=99, poll=lambda: 0xC0000135)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: child)
    with pytest.raises(RuntimeError, match="0xC0000135.*missing native DLL"):
        with server.managed_server(["unused"], tmp_path, 18766):
            pytest.fail("unexpected readiness")
