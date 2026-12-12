"""Prepare pinned assets explicitly, or verify and launch them without network access."""
import argparse
from contextlib import contextmanager
import hashlib
import http.client
import io
import json
import os
from pathlib import Path, PurePosixPath
import platform
import subprocess
import sys
import signal
import socket
import tempfile
import time
import tarfile
import threading
import urllib.request
import zipfile

BUILD = "b13023"
CRT_SHA = "8291fefd950b3cab8770327ce3db243bb9c6cbe9a4fb9e635dd260bb2bb514d7"
CRT_FILE_INDEX = "9bc05a95bab57bed42305521207bc282815dd899409816de8cda18b696f90bd8"
BACKEND_FILE_INDEX = {
    "macos-arm64": "1a9c4a3e1061aa7462f78b102e5134aa9d4877c1842b446f23b134d61304a9fe",
    "windows-x64": "ae8b710e5c9041c855933609e539c7b90b14a4431ded1499fed78450fb6df292",
}
MODEL = "Qwen3.5-4B-Q4_K_M.gguf"
MODEL_SHA = "217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14"
REV = "8d43d974efc48399cb58957ad49c8b26bf5a109c"
ASSETS = {
    "macos-arm64": ("llama-b13023-bin-macos-arm64.tar.gz","aa01858e84cb7fd320f0f99283acdccc39e715d3b49c3fc3c93649bfb1ed76a4"),
    "windows-x64": ("llama-b13023-bin-win-cpu-x64.zip","f82fe1590fae667387a3700be3f91430d489ef65ae8855db50af7112c7e903dd"),
}


def verify(path, expected):
    with path.open("rb") as stream:
        result = hashlib.file_digest(stream,"sha256").hexdigest()
    if result != expected:
        raise ValueError(f"Digest mismatch for {path.name}; preserve for inspection")
    return result


def fetch(path,url,expected):
    if path.exists():
        verify(path,expected)
        return
    part = path.with_name(path.name+".part")
    with urllib.request.urlopen(url,timeout=120) as response, part.open("xb") as output:
        import shutil
        shutil.copyfileobj(response,output)
    verify(part,expected)
    part.rename(path)


def health(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        conn.request("GET","/health")
        response = conn.getresponse()
        if response.status == 503:
            return "loading"
        if response.status == 200:
            body = json.loads(response.read(4096))
            if isinstance(body, dict) and body.get("status") == "ok":
                return "ready"
        return "unrecognized"
    except TimeoutError:
        return "timeout"
    except (OSError, ValueError, http.client.HTTPException):
        return "unavailable"
    finally:
        conn.close()


def stop_owned(child):
    """Only signal the Popen handle created by this foreground supervisor."""
    if child.poll() is not None:
        return
    try:
        child.send_signal(signal.CTRL_BREAK_EVENT if os.name=="nt" else signal.SIGINT)
    except OSError:
        if child.poll() is None:
            child.terminate()
    try:
        child.wait(timeout=12)
    except subprocess.TimeoutExpired:
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def bounded_log(pipe, path, limit=512 * 1024):
    """Drain the pipe even if the log volume fills. Keep at most two bounded files."""
    from pocketagent.paths import PocketError, checked_path
    with pipe:
        stream = None
        try:
            while chunk := pipe.read1(min(8192, limit)):
                try:
                    if stream is None:
                        stream = checked_path(path.parent, path.name).open("ab")
                    if stream.tell() + len(chunk) > limit:
                        stream.close()
                        stream = None
                        path.replace(checked_path(path.parent, path.name + ".1"))
                        stream = path.open("xb")
                    stream.write(chunk)
                    stream.flush()
                except (OSError, ValueError, PocketError):
                    if stream is not None:
                        stream.close()
                        stream = None
        finally:
            if stream is not None:
                stream.close()


def startup_note(backend_log, message):
    if backend_log is not None:
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        line = f"{stamp} {message}\n".encode("utf-8", errors="backslashreplace")
        bounded_log(io.BytesIO(line), backend_log.with_name("launcher-startup.log"), limit=64 * 1024)


def check_port(port):
    address = ("127.0.0.1", port)
    if sys.platform == "win32":
        # A connect to a free Windows loopback port can time out before the refusal.
        # An exclusive bind checks availability without waiting for a TCP handshake.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(address)
        return
    try:
        with socket.create_connection(address, timeout=0.5):
            raise ValueError(f"Port {port} is already in use; inspect status and reuse the running server")
    except ConnectionRefusedError:
        pass


def process_exit(code):
    if sys.platform != "win32":
        return f"exit {code}"
    status = code & 0xFFFFFFFF
    hint = {
        0xC0000135: "missing native DLL",
        0xC000007B: "invalid native binary or DLL architecture",
        0xC000001D: "unsupported CPU instruction",
    }.get(status)
    return f"exit {code} (0x{status:08X})" + (f": {hint}" if hint else "")


@contextmanager
def managed_server(command, folder, port, *, startup_timeout=120, check=health, log=None):
    """Own exactly one child and keep the port lock until its shutdown."""
    from pocketagent.paths import checked_path
    from pocketagent.state import exclusive_lock
    with exclusive_lock(checked_path(folder, f"server-{port}.lock")):
        log_hint = f" See {log} and {log.with_name('launcher-startup.log')}." if log else ""
        endpoint = f"127.0.0.1:{port}"
        try:
            startup_note(log, f"Checking loopback port {endpoint} before starting {Path(command[0]).name}")
            check_port(port)
        except OSError as exc:
            message = f"Loopback port preflight for {endpoint} failed: {exc}. Check listeners and port reservations."
            startup_note(log, message)
            raise RuntimeError(message + log_hint) from exc
        except ValueError as exc:
            startup_note(log, str(exc))
            raise ValueError(str(exc) + log_hint) from exc
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name=="nt" else 0
        record = checked_path(folder, f"server-{port}.json")
        try:
            child = subprocess.Popen(command, start_new_session=os.name!="nt", creationflags=flags,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if log else None,
                                     stderr=subprocess.STDOUT if log else None)
        except OSError as exc:
            message = f"Could not start {command[0]}: {exc}. Check the executable, native DLLs and host policy."
            startup_note(log, message)
            raise RuntimeError(message + log_hint) from exc
        reader = None
        registration = None
        try:
            if log is not None:
                reader = threading.Thread(target=bounded_log, args=(child.stdout, log), daemon=True)
                reader.start()
            startup_note(log, f"Started PID {child.pid}; waiting up to {startup_timeout:g}s for http://{endpoint}/health")
            with tempfile.NamedTemporaryFile(dir=folder, delete=False, mode="w", encoding="utf-8") as tmp:
                registration = Path(tmp.name)
                json.dump({"supervisor":os.getpid(),"child":child.pid,"port":port,"build":BUILD,
                           "model":MODEL,"started_utc":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime())}, tmp)
            registration.replace(record)
            deadline = time.monotonic() + startup_timeout
            last_health = "not yet probed"
            while child.poll() is None and time.monotonic() < deadline:
                status = check(port)
                if status != last_health:
                    startup_note(log, f"HTTP /health: {status}")
                    last_health = status
                if status == "ready" and child.poll() is None:
                    yield child
                    return
                time.sleep(0.35)
            code = child.poll()
            if code is None:
                message = (f"llama-server startup timed out after {startup_timeout:g}s at http://{endpoint}/health "
                           f"(last status: {last_health}). Check the model-loading log and available memory.")
            else:
                message = f"llama-server exited before readiness ({process_exit(code)}). Last /health status: {last_health}."
            startup_note(log, message)
            raise RuntimeError(message + log_hint)
        finally:
            try:
                stop_owned(child)
            finally:
                if reader is not None:
                    reader.join()
                if registration is not None:
                    registration.unlink(missing_ok=True)
                record.unlink(missing_ok=True)


def supervise(command, folder, port, *, startup_timeout=120, check=health):
    previous = signal.getsignal(signal.SIGTERM)
    def on_term(_sig,_frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,on_term)
    try:
        with managed_server(command, folder, port, startup_timeout=startup_timeout, check=check) as child:
            print(f"Local server ready on 127.0.0.1:{port}, owned PID {child.pid}",flush=True)
            return child.wait()
    except KeyboardInterrupt:
        return 0
    finally:
        signal.signal(signal.SIGTERM,previous)


def platform_key(system, machine):
    key = {("darwin", "arm64"): "macos-arm64", ("windows", "amd64"): "windows-x64",
           ("windows", "x86_64"): "windows-x64"}.get((system.lower(),machine.lower()))
    if not key:
        raise ValueError(f"Unsupported runtime: {system} {machine}")
    return key


def verified_assets(root, target):
    from pocketagent.paths import checked_path
    folder = checked_path(root, "runtime/" + target)
    model = checked_path(root, "models/" + MODEL)
    archive_sha = ASSETS[target][1]
    manifest = checked_path(root, "portable-manifest.json")
    filename = "llama-server.exe" if target.startswith("win") else "llama-server"
    if manifest.is_file():
        platform_assets = json.loads(manifest.read_bytes())["platforms"][target]
        backend = platform_assets["backend"]
        index = json.dumps(backend["files"], sort_keys=True, separators=(",", ":")).encode()
        if (backend["archive_sha256"] != archive_sha or filename not in backend["files"]
                or hashlib.sha256(index).hexdigest() != BACKEND_FILE_INDEX[target]):
            raise ValueError("Bundled backend identity does not match the pinned archive")
        for name, expected in backend["files"].items():
            verify(checked_path(folder, "backend/" + name), expected)
        if target == "windows-x64":
            crt = platform_assets["msvc"]
            crt_index = json.dumps(crt["files"], sort_keys=True, separators=(",", ":")).encode()
            if crt["archive_sha256"] != CRT_SHA or hashlib.sha256(crt_index).hexdigest() != CRT_FILE_INDEX:
                raise ValueError("Missing pinned Windows C++ runtime")
            for rel, expected in crt["files"].items():
                verify(checked_path(folder, rel), expected)
        binary = checked_path(folder, "backend/" + filename)
    else:
        archive = folder/("backend.tar.gz" if target.startswith("macos") else "backend.zip")
        verify(archive, archive_sha)
        binaries = list(folder.rglob(filename))
        if len(binaries) != 1:
            raise ValueError("Expected one extracted server; inspect staging directory")
        binary = binaries[0]
    records = {"model":MODEL, "bytes":model.stat().st_size, "sha256":verify(model,MODEL_SHA),
               "gguf_revision":REV, "backend_release":BUILD, "archive_sha256":archive_sha, "platform":target}
    return records, binary, model


def server_command(binary, model, port):
    return [str(binary.resolve()), "-m", str(model.resolve()), "--host", "127.0.0.1", "--port", str(port),
            "-c", "8192", "-np", "1", "--jinja", "--offline", "--no-webui"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("operation",choices=["stage","check","status","launch"])
    p.add_argument("--root",type=Path,default=Path("."))
    p.add_argument("--port",type=int,default=18765)
    p.add_argument("--platform",choices=ASSETS)
    a = p.parse_args()
    target = a.platform or platform_key(platform.system(), platform.machine())
    if target not in ASSETS:
        p.error("Specify a supported asset platform")
    archive_name,archive_sha = ASSETS[target]
    folder = a.root/"runtime"/target
    if not 1<=a.port<=65535:
        p.error("Port must be between 1 and 65535")
    if a.operation=="status":
        recorded=folder/f"server-{a.port}.json"
        print(json.dumps({"port":a.port,"health":health(a.port),"recorded_owner":
                          json.loads(recorded.read_text()) if recorded.is_file() else None}))
        return
    archive = folder/("backend.tar.gz" if target.startswith("macos") else "backend.zip")
    model = a.root/"models"/MODEL
    if a.operation=="stage":
        folder.mkdir(parents=True,exist_ok=True)
        model.parent.mkdir(parents=True,exist_ok=True)
        fetch(model,f"https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF/resolve/{REV}/{MODEL}",MODEL_SHA)
        fetch(archive,f"https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/{archive_name}",archive_sha)
        if not list(folder.rglob("llama-server*")):
            if target.startswith("macos"):
                with tarfile.open(archive) as tar:
                    tar.extractall(folder,filter="data")
            else:
                with zipfile.ZipFile(archive) as z:
                    for name in z.namelist():
                        path = PurePosixPath(name)
                        if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
                            raise ValueError("Unsafe archive path")
                    z.extractall(folder)
    records, binary, model = verified_assets(a.root, target)
    print(json.dumps(records),flush=True)
    if a.operation=="launch":
        return supervise(server_command(binary, model, a.port),folder,a.port)


if __name__=="__main__":
    raise SystemExit(main())
