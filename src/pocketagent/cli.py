"""Trusted command-line entry point."""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import importlib.metadata
import json
import platform
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from pydantic import ValidationError

from .documents import digest
from .engine import Engine
from .graph import run_graph
from .model import DEFAULT_ENDPOINT, LocalModel
from .paths import PocketError, checked_path, probe_create_only, read_regular, workspace_root
from .schemas import Draft
from .publication import amend_draft, draft_bytes, grant_review_calls, recheck_draft, require, revise_citations
from .state import Capsule


def doctor(root: Path, *, model_file=None, server=None, storage=False) -> dict:
    base = workspace_root(root)
    with closing(sqlite3.connect(":memory:")) as db:
        try:
            db.execute("CREATE VIRTUAL TABLE probe USING fts5(text)")
            fts5 = True
        except sqlite3.OperationalError:
            fts5 = False
    result = {
        "capsule_schema":1,
        "platform": platform.system(), "architecture": platform.machine(),
        "platform_release": platform.mac_ver()[0] or platform.release(),
        "python": platform.python_version(), "sqlite": sqlite3.sqlite_version, "fts5": fts5,
        "packages": {n: importlib.metadata.version(n) for n in
                     ("pydantic", "langgraph", "langgraph-checkpoint-sqlite", "PyMuPDF")},
        "root_exists": base.is_dir(), "llama_server_on_path": bool(shutil.which("llama-server")),
        "staged_models": sorted(p.name for p in (base / "models").glob("*.gguf") if p.is_file()),
    }

    if model_file is not None:
        with model_file.open("rb") as stream:
            result["model_file"] = {"name":model_file.name, "size":model_file.stat().st_size,
                                    "sha256":hashlib.file_digest(stream,"sha256").hexdigest()}
    if server is not None:
        version = subprocess.run([str(server.resolve()),"--version"],capture_output=True,text=True,timeout=15,check=True)
        result["server_version"] = (version.stdout+version.stderr).strip()[:400]
    if storage:
        cache = checked_path(base,"cache")
        cache.mkdir(exist_ok=True)
        result["exclusive_create"] = probe_create_only(cache)
        result["free_bytes"] = shutil.disk_usage(base).free
    return result


def summary(cap, *, show=False):
    s = cap.load()
    result = {"task":s.contract.task_id,"run":s.run_id,"status":s.status,"revision":s.revision,
              "reason":s.reason,"budget":s.usage.model_dump(),"requirements":s.contract.requirements,
              "plan":s.plan.model_dump() if s.plan else None,"completed_steps":s.completed,
              "observation":s.observation, "approval":s.approval, "artifact":s.artifact,"recovery":s.recovery}
    if show and s.artifact:
        a = require(cap,s.artifact,"artifact")
        result.update(draft=draft_bytes(cap,a).decode(),version=a["version"], sha256=a["sha256"],
                      target="workspace/output/"+s.contract.target, operation=s.contract.operation)
        result["cited_passages"] = {
            eid: {k:v for k,v in require(cap,eid,"evidence").items() if k in {"path","locator","version","text"}}
            for eid in a["evidence"]}
    return result


def main(argv: list[str] | None = None, *, display=None) -> int:
    parser = argparse.ArgumentParser(prog="pocketagent")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("doctor","start","status","resume","approve","reject","export","revise-citations","amend-draft"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--root",type=Path,required=True)
        if name in {"doctor","start","resume","revise-citations","amend-draft"}:
            cmd.add_argument("--endpoint",default=DEFAULT_ENDPOINT)
        if name == "doctor":
            cmd.add_argument("--probe",action="store_true")
            cmd.add_argument("--model-file",type=Path)
            cmd.add_argument("--server",type=Path)
            cmd.add_argument("--probe-storage",action="store_true")
        if name == "start":
            cmd.add_argument("--goal",required=True)
            cmd.add_argument("--requirement",action="append",default=[])
            cmd.add_argument("--target")
        if name not in {"doctor","start"}:
            cmd.add_argument("--task",required=True)
        if name in {"start","resume"}:
            cmd.add_argument("--pause-after",type=int,metavar="STEPS")
        if name in {"approve","reject"}:
            cmd.add_argument("--approval",required=True)
        if name == "amend-draft":
            cmd.add_argument("--artifact",required=True)
            cmd.add_argument("--expected-sha256",required=True)
            edit = cmd.add_mutually_exclusive_group(required=True)
            edit.add_argument("--input",type=Path)
            edit.add_argument("--recheck",action="store_true")
            edit.add_argument("--grant-review-calls",type=int,choices=(1,2,3))
        if name == "revise-citations":
            cmd.add_argument("--artifact", required=True)
            cmd.add_argument("--finding", type=int, required=True)
            cmd.add_argument("--add-evidence",required=True)
        if name == "status":
            cmd.add_argument("--show-draft",action="store_true")
            cmd.add_argument("--ledger",action="store_true",help="Inspect effect intents and verified receipts")
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            report = doctor(args.root,model_file=args.model_file,server=args.server,storage=args.probe_storage)
            if args.probe:
                model = LocalModel(args.endpoint)
                report.update(server=model.probe(), native_tool=model.native_probe())
            print(json.dumps(report,indent=2))
            return 0
        if getattr(args,"pause_after", None) is not None and args.pause_after < 1:
            raise PocketError("Pause boundary must be at least one graph decision")
        task = Capsule.create(args.root,args.goal,args.requirement,args.target) if args.command=="start" else args.task
        with Capsule.open(args.root,task) as cap:
            if display is not None:
                display.attach(cap)
            if args.command == "export":
                # Inspection only, written to stdout by the trusted CLI.
                print(json.dumps({"schema":1, "task":task,"status":cap.load().status,"objects":{
                    k:len(cap.objects(k,current=False)) for k in ("evidence","claim","artifact","receipt")}}))
                return 0
            if args.command in {"start","resume"}:
                if display is None:
                    print(json.dumps({"task":task}),file=sys.stderr,flush=True)
                model = LocalModel(args.endpoint) if display is None else display.model(args.endpoint)
                engine = Engine(cap,model)
                try:
                    run_graph(engine,steps=args.pause_after,on_checkpoint=display.checkpoint if display is not None else None)
                except KeyboardInterrupt:
                    if cap.load().status in {"PLANNING","RUNNING","VERIFYING"}:
                        cap.pause("Owner interrupted foreground run")
                finally:
                    engine.corpus.close()
            elif args.command in {"revise-citations","amend-draft"}:
                engine = Engine(cap,LocalModel(args.endpoint))
                try:
                    if args.command == "amend-draft":
                        if args.grant_review_calls:
                            phrase = f"grant {args.grant_review_calls} {args.task}"
                            if input(f"Type '{phrase}' to increase only the review budget: ").strip() != phrase:
                                raise PocketError("Review budget grant did not match")
                            grant_review_calls(engine,args.artifact,args.expected_sha256,args.grant_review_calls)
                        elif args.recheck:
                            recheck_draft(engine,args.artifact,args.expected_sha256)
                        else:
                            amend_draft(engine,args.artifact,args.expected_sha256,Draft.model_validate_json(read_regular(args.input,64000)))
                    else:
                        revise_citations(engine,args.artifact,args.finding,args.add_evidence)
                    run_graph(engine)
                finally:
                    engine.corpus.close()
            elif args.command in {"approve","reject"}:
                if cap.load().approval != args.approval or cap.load().status != "WAITING_APPROVAL":
                    raise PocketError("No matching pending approval")
                review = summary(cap,show=True)
                if display is None:
                    print(json.dumps(review,ensure_ascii=False,indent=2),flush=True)
                else:
                    display.review(review)
                phrase = f"{args.command} {args.approval}"
                confirmation = (input(f"Review exact draft and target. Type '{phrase}': ").strip()
                                if display is None else display.confirm(phrase))
                if display is not None and not confirmation:
                    display.finish(cap)
                    return 0
                if confirmation != phrase:
                    raise PocketError("Human confirmation did not match")
                engine = Engine(cap,None)
                try:
                    run_graph(engine,human=(args.approval,args.command=="approve"))
                finally:
                    engine.corpus.close()
            result = summary(cap,show=getattr(args,"show_draft",False))
            if getattr(args,"ledger",False):
                result["effect_ledger"]=cap.effect_ledger()
            if display is None:
                print(json.dumps(result,ensure_ascii=False,indent=2))
            else:
                display.finish(cap)
            return 3 if result["status"] in {"BLOCKED","FAILED"} else 0
    except (PocketError, OSError, sqlite3.Error, ValueError, EOFError, subprocess.SubprocessError) as exc:
        if display is None:
            print(str(exc), file=sys.stderr)
        else:
            display.error(exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
