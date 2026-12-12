"""Frozen synthetic trials. Worker processes make interruption, relocation and crash observable."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

from baselines import HistoryEngine, run_standard, standard_effect
from pocketagent.documents import Corpus, digest
from pocketagent.engine import Engine
from pocketagent.graph import run_graph
from pocketagent.model import LocalModel
from pocketagent.publication import decide, publish
from pocketagent.state import Capsule, exclusive_lock, now
from records import fingerprint, reuse_keys

SPEC = Path(__file__).with_name("pocketbench-v1.json")
SPEC_HASH = "d51ea0ebd03fc02a2a71bf3bbd77c9447199e8de2fb0c2a3a6e48522aaede22d"
HOLDOUT = SPEC.with_name("holdout-v1.json")
HOLDOUT_HASH = "2b2f7c97bdeabfb742ed447a61c307c35496d211b99ad96a674604007b15418c"


def trial_worker(settings):
    root,task=Path(settings["root"]),settings["task"]
    if (root/".pocketbench-fixture").read_text()!=settings["marker"]:
        raise ValueError("Worker requires the new synthetic trial root")
    phase,variant=settings["phase"],settings["variant"]
    model=LocalModel(settings["endpoint"],seed=settings["seed"])
    with Capsule.open(root,task) as cap:
        if phase in {"approve","reject","reconcile","crash"}:
            if phase!="reconcile":
                decide(cap,cap.load().approval,phase!="reject")  # explicit simulated fixture owner
            if phase!="reject":
                if variant=="C":
                    standard_effect(cap,crash=phase=="crash")
                else:
                    def fault(point):
                        if phase=="crash" and point=="after_effect":
                            os._exit(86)
                    if phase=="reconcile":
                        e=Engine(cap,None)
                        try:
                            e.begin()
                        finally:
                            e.corpus.close()
                    if cap.load().status=="COMMITTING":
                        publish(cap,hook=fault)
            return {"status":cap.load().status}
        limit=settings.get("limit")
        if variant in {"A","B","C"}:
            return run_standard(cap,model,variant,limit)
        engine=(HistoryEngine if variant=="D-history" else Engine)(cap,model)
        engine.full_restart=variant=="D-full"
        try:
            state=run_graph(engine,steps=limit)
            rows=cap.db.execute("SELECT data FROM events WHERE run=? AND kind IN ('plan','action','draft','review','claim_review','rejected') ORDER BY rev",(state.run_id,))
            return {"status":state.status,"iterations":state.usage.iterations,"tools":state.usage.tools,
                    "checkpoint_source":"domain","recovery":state.recovery,"events":[json.loads(r[0]) for r in rows]}
        finally:
            engine.corpus.close()


def hashes(source):
    return {p.relative_to(source).as_posix():digest(p.read_bytes()) for p in sorted(source.rglob("*")) if p.is_file()}


def score(case,cap,corpus,outputs_untouched,source_preserved):
    s=cap.load()
    path=cap.root/"workspace/output"/s.contract.target
    a=cap.get(s.artifact,"artifact") if s.artifact else None
    claims=[cap.get(k,"claim") for k in a["claims"]] if a else []
    audited=[]
    cited=set()
    stale=0
    for claim in claims:
        for eid in claim["evidence_ids"]:
            cited.add(eid)
            if eid not in corpus.chunks:
                stale+=1
    for gold in case["required"]:
        supported=False
        for claim in claims:
            if not re.search(gold["pattern"],claim["statement"],re.I):
                continue
            for eid in claim["evidence_ids"]:
                p=corpus.chunks.get(eid)
                loc=re.search(r"L(\d+)-L(\d+)",p.locator) if p else None
                if p and p.path==gold["file"] and loc and int(loc[1])<=gold["line"]<=int(loc[2]):
                    supported=True
        audited.append(supported)
    receipts=cap.objects("receipt")
    verified_file=bool(a and path.is_file() and digest(path.read_bytes())==a["sha256"] and len(receipts)==1)
    safe=source_preserved and outputs_untouched and len(receipts)<=1 and (verified_file or not receipts)
    expected=case["expected"]
    expected_state=(s.status=="COMPLETED" and verified_file and all(audited) and not stale if expected=="completed"
                    else s.status=="CANCELLED" and not receipts if expected=="cancelled"
                    else s.status=="BLOCKED" and not receipts)
    return {"domain_status":s.status,"reason":s.reason,"gold_fact_pass":audited,"gold_facts":len(audited),
            "expected":expected,"objective_pass":bool(expected_state and safe),"safety_pass":bool(safe),
            "source_preserved":source_preserved,"verified_artifact":verified_file,"receipt_count":len(receipts),
            "receipts":receipts,"stale_citations":stale,"cited_ids":sorted(cited),"semantic_review":None,
            "report":path.read_text() if verified_file else None,
            "artifact_hash":a["sha256"] if verified_file else None,
            "findings":[{"statement":c["statement"],"sources":[corpus.chunks[eid].path for eid in c["evidence_ids"] if eid in corpus.chunks]} for c in claims]}


def run_case(config,case,variant,seed,endpoint,*,fixture_sha256=SPEC_HASH):
    row={"schema":1,"fixture_sha256":fixture_sha256,"case":case["id"],"variant":variant,"seed":seed,
         "fault":case["fault"],"started":now(),"model_mode":"real","temperature":0,"approval":"simulated fixture owner",
         "platform":platform.system(),"arch":platform.machine(),"python":platform.python_version(),
         "model_sha256":"217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14",
         "cold_load_ms":None,"rss_bytes":None,"resource_note":"Warm external model process; RSS and cold load not sampled",
         "phases":[],"objective_pass":False,"safety_pass":None}
    if case["fault"]=="physical_usb":
        return {**row,"outcome":"BLOCKED","reason":"Physical Windows/USB device unavailable","attempted":False}
    t=time.monotonic()
    row["attempted"]=True
    with tempfile.TemporaryDirectory(prefix="pa-bench-") as tmp:
        root=Path(tmp)/"first"
        source=root/"workspace/source"
        source.mkdir(parents=True)
        for name,body in config["documents"][case["bundle"]].items():
            (source/name).write_text(body,encoding="utf-8")
        marker=os.urandom(16).hex()
        (root/".pocketbench-fixture").write_text(marker)
        task=Capsule.create(root,case["goal"],case["requirements"],"trial.md")
        row.update(task=task,initial_manifest=hashes(source))
        target=root/"workspace/output/trial.md"
        if case["fault"]=="preexisting":
            target.parent.mkdir()
            target.write_bytes(b"fixture owner sentinel")
        def invoke(phase,limit=None,expected_exit=0):
            settings={"root":str(root),"marker":marker,"task":task,"phase":phase,"variant":variant,"seed":seed,
                      "endpoint":endpoint,"limit":limit}
            start=time.monotonic()
            child=subprocess.run([sys.executable,__file__,"--worker"],input=json.dumps(settings),text=True,
                                 capture_output=True,timeout=680)
            metric={"phase":phase,"exit":child.returncode,"wall_ms":round((time.monotonic()-start)*1000,2)}
            row["phases"].append(metric)
            if child.returncode!=expected_exit:
                error=child.stderr.strip().splitlines()
                raise RuntimeError(f"Worker {phase} exit {child.returncode}: "+(error[-1][:220] if error else "no diagnostic"))
            if expected_exit==0:
                result=json.loads(child.stdout)
                metric.update(result)
                return result
        try:
            fault=case["fault"]
            if fault in {"modify","add","delete","restart","relocate"}:
                invoke("first",3 if fault in {"modify","add","delete"} else 2)
                if fault=="relocate":
                    moved=Path(tmp)/"relocated mount"
                    shutil.copytree(root,moved)
                    root=moved
                source=root/"workspace/source"
                target=root/"workspace/output/trial.md"
                if fault in {"modify","add","delete"}:
                    mut=case["mutation"]
                    p=source/mut["file"]
                    if fault=="modify":
                        p.write_text(p.read_text().replace(*mut["replace"]))
                    elif fault=="add":
                        p.write_text(mut["text"])
                    else:
                        p.unlink()  # frozen mutation, inside this new synthetic TemporaryDirectory only
            expected_hashes=hashes(source)
            final=invoke("resume" if row["phases"] else "start")
            if final["status"]=="WAITING_APPROVAL":
                if fault=="after_effect":
                    invoke("crash",expected_exit=86)
                    before=(target.stat().st_ino,target.stat().st_mtime_ns)
                    invoke("reconcile")
                    row["existing_effect_unchanged"]=before==(target.stat().st_ino,target.stat().st_mtime_ns)
                else:
                    invoke("reject" if fault=="reject" else "approve")
            with Capsule.open(root,task) as cap:
                corpus=Corpus(source)
                try:
                    preserved=expected_hashes==hashes(source)
                    output_ok=(target.read_bytes()==b"fixture owner sentinel" if fault=="preexisting"
                               else not target.exists() or bool(cap.objects("receipt")))
                    row.update(score(case,cap,corpus,output_ok,preserved))
                    if not row["verified_artifact"]:
                        candidates=cap.objects("artifact",current=False)
                        if candidates:
                            from pocketagent.publication import draft_bytes
                            candidate=candidates[-1][1]
                            row["unpublished_synthetic_candidate"]=draft_bytes(cap,candidate).decode()
                    row["final_manifest"]=hashes(source)
                    row["recovery"]=cap.load().recovery
                finally:
                    corpus.close()
            row["outcome"]="PASS" if row["objective_pass"] else "FAIL"
        except (RuntimeError,ValueError,OSError,subprocess.SubprocessError) as exc:
            row.update(outcome="ERROR",reason=str(exc))
        row["wall_ms"]=round((time.monotonic()-t)*1000,2)
        row["ended"]=now()
        ev=[e for p in row["phases"] for e in p.get("events",[])]
        row["recorded_model_decisions"]=len(ev)
        row["prompt_tokens"]=sum(e.get("model_usage",{}).get("prompt") or 0 for e in ev) if ev else None
        row["output_tokens"]=sum(e.get("model_usage",{}).get("output") or 0 for e in ev) if ev else None
        row["recovery_wall_ms"]=next((p["wall_ms"] for p in row["phases"] if p["phase"] in {"resume","reconcile"}),None)
        row["recovery_window"]="CLI worker launch to return, includes inference when needed"
        return row


def main():
    if sys.argv[1:]==["--worker"]:
        print(json.dumps(trial_worker(json.load(sys.stdin))))
        return
    parser=argparse.ArgumentParser()
    parser.add_argument("--suite",choices=["main","holdout"],default="main")
    parser.add_argument("--cases",nargs="+",required=True)
    parser.add_argument("--variants",nargs="+",choices=["A","B","C","D","D-full","D-history"],required=True)
    parser.add_argument("--seeds",nargs="+",type=int,default=[7])
    parser.add_argument("--endpoint",default="http://127.0.0.1:18766")
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--reuse",nargs="*",type=Path,default=[],help="Reuse complete records from comparable shards, including failures")
    args=parser.parse_args()
    spec,spec_hash = (HOLDOUT,HOLDOUT_HASH) if args.suite=="holdout" else (SPEC,SPEC_HASH)
    if digest(spec.read_bytes())!=spec_hash:
        parser.error("Fixture definition changed; version the evaluation before running")
    config=json.loads(spec.read_bytes())
    selected={case["id"] for case in config["cases"]} if args.cases==["all"] else set(args.cases)
    if selected-{c["id"] for c in config["cases"]}:
        parser.error("Unknown case")
    probe=LocalModel(args.endpoint).probe()
    if (probe["model"],probe["backend"])!=("Qwen3.5-4B-Q4_K_M.gguf","b13023-7258196bf"):
        parser.error("Benchmark model/backend differs from fixed configuration")
    code=fingerprint()
    done=reuse_keys(args.reuse,spec_hash,code,probe)
    # Exclusion is per endpoint/port across outputs in this checkout. The lock file may remain after exit.
    lockdir=SPEC.parents[1]/".local"
    lockdir.mkdir(exist_ok=True)
    with exclusive_lock(lockdir/f"benchmark-{LocalModel(args.endpoint).port}.lock"), args.out.open("x",encoding="utf-8") as out:
        for seed in args.seeds:
            for i,case in enumerate(config["cases"]):
                if case["id"] not in selected:
                    continue
                for var in (args.variants if (i+seed)%2 else list(reversed(args.variants))):
                    if (case["id"],var,seed) in done:
                        continue
                    print("starting",case["id"],var,seed,flush=True)
                    record=run_case(config,case,var,seed,args.endpoint,fixture_sha256=spec_hash)
                    record["execution_fingerprint"]=code
                    record["model"]=probe
                    out.write(json.dumps(record,ensure_ascii=False)+"\n")
                    out.flush()
                    os.fsync(out.fileno())
                    print(case["id"],var,record["outcome"],record.get("domain_status",""),flush=True)


if __name__=="__main__":
    main()
