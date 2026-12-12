import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).parents[1]/"experiments"))
from baselines import run_standard
from records import read_shard, reuse_keys
from analyze import read_cohort, trace_metrics
from pocketagent.state import Capsule


def test_recover_fsynced_rows_and_keep_failed_outcomes(tmp_path):
    path=tmp_path/"shard.jsonl"
    model={"model":"m","backend":"b","template_sha256":"t","window":8192}
    row={"case":"PB01","variant":"D","seed":7,"attempted":True,"outcome":"FAIL","fixture_sha256":"f",
         "execution_fingerprint":"new","model":model}
    original=(json.dumps(row)+"\n"+'{"case":').encode()
    path.write_bytes(original)
    rows,partial=read_shard(path,fixture_hash="f",code="new")
    assert partial and rows[("PB01","D",7)]["outcome"]=="FAIL"
    assert reuse_keys([path],"f","new",model)=={("PB01","D",7)}
    with pytest.raises(ValueError,match="Incomparable"):
        reuse_keys([path],"f","different",model)
    assert path.read_bytes()==original


def test_stateless_interruption_never_promotes_early_scratch_result(root,task,scripted):
    class EarlyRejection(type(scripted)):
        def check_claim(self,c):
            from pocketagent.schemas import Review
            return Review(supported=False,reason="synthetic early rejection",unmet_requirements=["R1"])
    with Capsule.open(root,task) as cap:
        result=run_standard(cap,EarlyRejection(),"A",limit=3)
        assert result["status"]=="PAUSED" and cap.load().status=="CREATED"
        assert not cap.objects("evidence")
        assert run_standard(cap,scripted,"A")["status"]=="WAITING_APPROVAL"


def test_analysis_refuses_modified_original_evidence(tmp_path):
    (tmp_path/"pocketbench-main.jsonl").write_bytes(b"{}\n")
    with pytest.raises(ValueError,match="frozen checksum"):
        read_cohort(tmp_path,"main","pocketbench-main")


def test_analysis_distinguishes_missing_usage_and_a_measured_empty_resume():
    record={"outcome":"FAIL","attempted":True,"phases":[{"phase":"resume","events":[{"error":"PocketError"}]}]}
    missing=trace_metrics(record)
    assert missing["resume_decision_events"]==1 and missing["resume_recorded_prompt"] is None
    assert not missing["all_decisions_accounted"]
    record["phases"][0]["events"]=[]
    empty=trace_metrics(record)
    assert empty["resume_decision_events"]==0 and empty["resume_recorded_prompt"]==0
