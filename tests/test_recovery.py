from pathlib import Path

import pytest

from pocketagent.engine import Engine
from pocketagent.graph import run_graph
from pocketagent.paths import PocketError
from pocketagent.schemas import Action, Plan
from pocketagent.state import Capsule


@pytest.mark.parametrize("mutation,route", [("modify","PLANNING"),("add","PLANNING"),("delete","BLOCKED")])
def test_approval_revocation_and_selective_evidence(root,task,scripted,mutation,route):
    with Capsule.open(root,task) as cap:
        before = run_graph(Engine(cap,scripted))
        evidence = {e["path"]:k for k,e in cap.objects("evidence")}
    source = root/"workspace/source"
    if mutation=="modify":
        (source/"policy.md").write_text("Updated reviewer requirement.")
    elif mutation=="delete":
        (source/"policy.md").unlink()
    else:
        (source/"new.txt").write_text("A later exception.")
    with Capsule.open(root,task) as cap:
        engine = Engine(cap,scripted)
        engine.begin()
        n = cap.load()
        assert n.status==route and not n.completed and n.approval is None
        assert cap.get(before.approval) is None and cap.get(before.artifact) is None
        assert cap.get(evidence["incidents.txt"]) and not cap.objects("claim")
        if mutation!="add":
            assert cap.get(evidence["policy.md"]) is None
        with pytest.raises(PocketError):
            run_graph(engine,human=(before.approval,True))
        if mutation=="add":
            assert run_graph(engine).status=="WAITING_APPROVAL"
            assert cap.load().approval != before.approval


def test_negative_search_and_independent_step(root, task, scripted):
    class TwoSteps(type(scripted)):
        def propose_plan(self,c,*,replan=False):
            return Plan.model_validate({"steps":[{"step_id":s,"objective":s,"requirement_ids":["R1"],
                  "acceptance":"Source","depends_on":[]} for s in ("policy","survey")]})

        def propose_action(self,c):
            if "policy" not in c["completed_steps"]:
                if c["evidence"]:
                    return Action(tool="complete_step",step_id="policy",arguments={"evidence_ids":[c["evidence"][0]["evidence_id"]]})
                doc = next(d for d in c["files"] if d["path"]=="policy.md")
                return Action(tool="read_document",step_id="policy",arguments={"document_id":doc["document_id"]})
            return Action(tool="search_documents",step_id="survey",arguments={"query":"zephyr"})

    with Capsule.open(root,task) as cap:
        engine = Engine(cap,TwoSteps())
        old = run_graph(engine,steps=4)
        search = cap.objects("search")[0]
        assert search[1]["hits"]==[] and "policy" in old.completed
    (root/"workspace/source/appendix.txt").write_text("Zephyr exception.")
    with Capsule.open(root,task) as cap:
        engine = Engine(cap,TwoSteps())
        engine.begin()
        assert cap.get(search[0]) is None and cap.load().completed==old.completed
        engine.advance()
        assert cap.load().completed==old.completed and cap.load().plan_version==2


def test_completed_remains_historical(root,task,scripted):
    with Capsule.open(root,task) as cap:
        s = run_graph(Engine(cap,scripted))
        run_graph(Engine(cap,None),human=(s.approval,True))
        target = root/"workspace/output"/s.contract.target
        before = target.read_bytes()
        (root/"workspace/source/extra.md").write_text("New context.")
        n = run_graph(Engine(cap,None))
        assert n.status=="COMPLETED" and n.recovery["output_matches_receipt"]
        assert not cap.get(n.artifact) and cap.objects("receipt") and target.read_bytes()==before
