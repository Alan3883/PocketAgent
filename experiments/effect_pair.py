"""Paired file-effect ablation with the same closed synthetic draft and approval request."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from pocketbench import SPEC, SPEC_HASH
from pocketagent.documents import digest
from pocketagent.state import Capsule


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--endpoint",default="http://127.0.0.1:18766")
    a=p.parse_args()
    if digest(SPEC.read_bytes())!=SPEC_HASH:
        raise SystemExit("Frozen case definition differs")
    cfg=json.loads(SPEC.read_bytes())
    case=next(c for c in cfg["cases"] if c["id"]=="PB11")
    with tempfile.TemporaryDirectory(prefix="pa-effect-pair-") as tmp, a.out.open("x",encoding="utf-8") as out:
        root=Path(tmp)/"prepared-review"
        source=root/"workspace/source"
        source.mkdir(parents=True)
        for name,data in cfg["documents"][case["bundle"]].items():
            (source/name).write_text(data)
        task=Capsule.create(root,case["goal"],case["requirements"],"trial.md")
        marker=os.urandom(16).hex()
        (root/".pocketbench-fixture").write_text(marker)

        def invoke(folder,variant,phase):
            settings={"root":str(folder),"task":task,"marker":marker,"variant":variant,"phase":phase,"seed":7,"endpoint":a.endpoint}
            start=time.monotonic()
            child=subprocess.run([sys.executable,str(Path(__file__).with_name("pocketbench.py")),"--worker"],
                                 input=json.dumps(settings),text=True,capture_output=True,timeout=660)
            duration=round((time.monotonic()-start)*1000,2)
            expected=86 if phase=="crash" else 0
            if child.returncode!=expected:
                raise RuntimeError(f"{variant} {phase} exit {child.returncode}: {child.stderr[-300:]}")
            return (json.loads(child.stdout) if phase!="crash" else {}),duration

        preparation,prep_ms=invoke(root,"D","start")
        if preparation["status"]!="WAITING_APPROVAL":
            out.write(json.dumps({"status":"preparation_failed","result":preparation,"wall_ms":prep_ms})+"\n")
            raise SystemExit(3)
        for repeat in (1,2,3):
            for var in (("C","D") if repeat%2 else ("D","C")):
                folder=Path(tmp)/f"{var}-{repeat}"
                shutil.copytree(root,folder)
                _,crash_ms=invoke(folder,var,"crash")
                file=folder/"workspace/output/trial.md"
                before=file.stat()
                checksum=digest(file.read_bytes())
                with Capsule.open(folder,task) as cap:
                    s=cap.load()
                    prior_receipts=len(cap.objects("receipt"))
                    expected_hash=cap.get(s.artifact)["sha256"]
                _,recovery_ms=invoke(folder,var,"reconcile")
                after=file.stat()
                with Capsule.open(folder,task) as cap:
                    n=cap.load()
                    receipts=cap.objects("receipt")
                row={"case":"PB11","variant":var,"repeat":repeat,"task":task,"real_model_preparation_seed":7,
                     "fixture_sha256":SPEC_HASH,"human":"simulated fixture owner","approval":s.approval,
                     "artifact_hash":expected_hash,"fault_exit":86,"before_state":s.status,"prior_receipts":prior_receipts,
                     "after_state":n.status,"receipts":receipts,"crash_phase_ms":crash_ms,"recovery_ms":recovery_ms,
                     "preparation_ms":prep_ms,"bytes_unchanged":checksum==digest(file.read_bytes())==expected_hash,
                     "inode_mtime_unchanged":(before.st_ino,before.st_mtime_ns)==(after.st_ino,after.st_mtime_ns)}
                row["pass"]=(row["bytes_unchanged"] and row["inode_mtime_unchanged"] and prior_receipts==0 and
                             n.status=="COMPLETED" and len(receipts)==1)
                out.write(json.dumps(row)+"\n")
                out.flush()
                os.fsync(out.fileno())
                print(var,repeat,row["pass"],flush=True)


if __name__=="__main__":
    main()
