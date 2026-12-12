"""Real-model CLI rehearsal on fresh synthetic data, with a simulated human for testing."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

from pocketagent.documents import digest
from pocketagent.state import Capsule


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--split-requirements",action="store_true")
    p.add_argument("--repairs",type=int,choices=range(3),default=0)
    p.add_argument("--endpoint",default="http://127.0.0.1:18766")
    p.add_argument("--fixture",choices=["risk","garden"],default="risk")
    args = p.parse_args()
    root = args.root
    if args.out.exists() or root.with_name(root.name+"-moved").exists():
        p.error("Choose unused output and workspace names")
    repo=Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable,str(repo/"scripts/init_demo.py"),str(root),"--fixture",args.fixture],check=True)
    record = {"mode":"real llama.cpp", "human":"simulated only on newly created synthetic fixture", "invocations":[],
              "fixture":args.fixture}
    def cli(cmd, *extra, answer=None):
        t = time.monotonic()
        proc = subprocess.run([sys.executable,"-m","pocketagent.cli",cmd,"--root",str(root),*extra],
                              input=answer,text=True,capture_output=True,timeout=660)
        record["invocations"].append({"command":cmd,"exit":proc.returncode,"wall_ms":round((time.monotonic()-t)*1000)})
        if proc.returncode not in {0,3}:
            raise RuntimeError(proc.stderr[-600:])
        if cmd != "approve":
            return json.loads(proc.stdout)
    requirements = (["--requirement","State the policy threshold, reviewer count and exception approval deadline.",
                     "--requirement","State the incident amount, actual reviewer count, approval timing and breach."]
                    if args.split_requirements else [])
    record.update(split_requirements=args.split_requirements,repair_limit=args.repairs)
    goal="Compare the payment policy and incident. Give the threshold, amount, reviewer count and approval timing with citations to both documents."
    if args.fixture=="garden":
        scenario=next(c for c in json.loads((repo/"experiments/pocketbench-v1.json").read_bytes())["cases"] if c["id"]=="PB06")
        goal=scenario["goal"]
        requirements=["--requirement",scenario["requirements"][0]]
    s = cli("start","--endpoint",args.endpoint,"--goal",goal,
            "--pause-after","2","--target","synthetic-review.md",*requirements)
    task = s["task"]
    moved = root.with_name(root.name+"-moved")
    shutil.copytree(root,moved)
    root = moved
    s = cli("resume","--endpoint",args.endpoint,"--task",task)
    for _ in range(args.repairs):
        if s["status"]!="PAUSED":
            break
        s = cli("resume","--endpoint",args.endpoint,"--task",task)
    if s["status"]=="WAITING_APPROVAL":
        cli("approve","--task",task,"--approval",s["approval"],answer="approve "+s["approval"]+"\n")
    with Capsule.open(root,task) as cap:
        n = cap.load()
        record.update(task=task,status=n.status,reason=n.reason,iterations=n.usage.iterations,
                      tool_calls=n.usage.tools,receipts=cap.objects("receipt"), source_hashes=n.manifest,
                      actions=[dict(r) for r in cap.db.execute("SELECT rev,run,kind,data FROM events ORDER BY rev")])
        for e in record["actions"]:
            e["data"]=json.loads(e["data"])
        target = root/"workspace/output"/n.contract.target
        if target.is_file():
            record.update(report=target.read_text(),sha256=digest(target.read_bytes()))
    with args.out.open("x",encoding="utf-8") as out:
        json.dump(record,out,ensure_ascii=False,indent=2)
    print(json.dumps({k:record[k] for k in ("status","reason","iterations","tool_calls","invocations")}))
    return 0 if record["status"]=="COMPLETED" else 3


if __name__=="__main__":
    raise SystemExit(main())
