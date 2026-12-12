"""Cohort identity and crash-safe reuse of complete benchmark trial records."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
LEGACY_CODE="9a0ce79e04acb4159002757f917f174f6c3414ae1acb4b7370cb71dbe53ce489"
LEGACY_MAIN="c3bb4baec44490f884b4ffb9a83d442ef67739e9b58f1a7f446d0d64a812363c"


def fingerprint():
    h=hashlib.sha256()
    paths=[*(ROOT/"src/pocketagent").glob("*.py"),ROOT/"experiments/baselines.py",ROOT/"experiments/pocketbench.py",ROOT/"uv.lock"]
    for path in sorted(paths):
        h.update(path.relative_to(ROOT).as_posix().encode()+b"\0"+path.read_bytes()+b"\0")
    return h.hexdigest()


def read_shard(path, *, fixture_hash, code=None):
    data=path.read_bytes()
    legacy=hashlib.sha256(data).hexdigest()==LEGACY_MAIN
    rows={}
    incomplete_tail=bool(data and not data.endswith(b"\n"))
    lines=data.split(b"\n")[:-1]  # An unterminated tail is left intact; even valid JSON is uncommitted.
    for line_number,line in enumerate(lines,1):
        r=json.loads(line)
        if (r.get("fixture_sha256")!=fixture_hash or r.get("outcome") not in {"PASS","FAIL","ERROR","BLOCKED"} or
                type(r.get("seed")) is not int or type(r.get("attempted")) is not bool):
            raise ValueError(f"Invalid trial envelope {path.name} line {line_number}")
        recorded_code=r.get("execution_fingerprint") or (LEGACY_CODE if legacy else None)
        if code and recorded_code!=code:
            raise ValueError(f"Incomparable implementation in {path.name}; retain as a separate cohort")
        key=(r["case"],r["variant"],r["seed"])
        if key in rows:
            raise ValueError(f"Duplicate trial {key} in {path.name}")
        rows[key]=r
    return rows,incomplete_tail


def reuse_keys(files,fixture_hash,code,model):
    keys=set()
    for path in files:
        rows,_=read_shard(path,fixture_hash=fixture_hash,code=code)
        for key,r in rows.items():
            if key in keys or any(r["model"].get(k)!=model[k] for k in ("model","backend","template_sha256","window")):
                raise ValueError(f"Duplicate key or incompatible local model: {key}")
            keys.add(key)
    return keys
