"""Run inside the supplied macOS per-process profile with the offline server running."""
import errno
import json
import socket
from urllib.request import ProxyHandler, build_opener

health = json.load(build_opener(ProxyHandler({})).open("http://127.0.0.1:18766/health",timeout=3))
try:
    with socket.create_connection(("192.0.2.1",443),timeout=1):
        raise SystemExit("Unexpected external connection")
except OSError as exc:
    if exc.errno not in {errno.EPERM,errno.EACCES}:
        raise SystemExit(f"Isolation not demonstrated; socket returned {exc}")
    print(json.dumps({"loopback":health,"external_socket_errno":exc.errno,"port":18766}))
