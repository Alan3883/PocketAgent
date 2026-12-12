"""Measure a clean start and graceful exit of the foreground Mac launcher without generation."""
import argparse
import json
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time

from pocketagent.model import LocalModel, ModelError


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    endpoint = "http://127.0.0.1:18766"
    if sys.platform != "darwin" or args.out.exists():
        parser.error("This probe requires macOS and a fresh result name")
    try:
        with socket.create_connection(("127.0.0.1",18766), timeout=1):
            parser.error("Existing listener; this probe needs a free port")
    except ConnectionRefusedError:
        pass
    client = LocalModel(endpoint,timeout=1)
    start = time.monotonic()
    owner = repo / "runtime/macos-arm64/server-18766.json"
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen([sys.executable,"scripts/local_server.py","launch","--root",".","--port","18766"],
                                   cwd=repo,stdout=log,stderr=subprocess.STDOUT)
        try:
            while time.monotonic()-start < 125 and process.poll() is None:
                try:
                    if owner.exists() and client.request("/health").get("status") == "ok":
                        break
                except ModelError:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError("The new foreground launcher failed to become ready")
            ready = time.monotonic()
            identity = json.loads(owner.read_bytes())
            if identity["supervisor"] != process.pid:
                raise RuntimeError("Ownership record does not match the newly launched process")
            record = {"mode":"fresh process, previously used OS file cache; no generation", "model":client.probe(),
                      "ready_ms_including_asset_checks":round((ready-start)*1000,2), "owner":identity}
        finally:
            stop = time.monotonic()
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
            process.wait(timeout=25)
        record.update(launcher_exit=process.returncode,shutdown_ms=round((time.monotonic()-stop)*1000,2),
                      owner_record_removed=not owner.exists())
        try:
            with socket.create_connection(("127.0.0.1",18766),timeout=1):
                record["port_free"] = False
        except ConnectionRefusedError:
            record["port_free"] = True
    with args.out.open("x",encoding="utf-8") as stream:
        json.dump(record,stream,indent=2)
        stream.write("\n")
    return 0 if record["launcher_exit"]==0 and record["port_free"] and record["owner_record_removed"] else 3


if __name__ == "__main__":
    raise SystemExit(main())
