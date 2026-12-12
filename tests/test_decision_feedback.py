import pytest
from pocketagent.engine import Engine
from pocketagent.graph import run_graph
from pocketagent.schemas import Action
from pocketagent.state import Capsule


def test_repeated_read_rejected_before_physical_tool_reservation(root,task,scripted):
    class Repeats(type(scripted)):
        def propose_action(self,c):
            return Action(tool="read_document",step_id="inspect",arguments={"document_id":c["files"][0]["document_id"]})
    with Capsule.open(root,task) as cap:
        s=run_graph(Engine(cap,Repeats()))
        assert s.status=="PAUSED" and s.usage.tools==1 and len(cap.objects("read"))==1
        assert cap.db.execute("SELECT count(*) FROM events WHERE kind='tool_reserved'").fetchone()[0]==1
        assert "already read" in s.reason


def test_completed_step_only_offers_finish_and_denies_physical_reads(root,task,scripted):
    with Capsule.open(root,task) as cap:
        engine=Engine(cap,scripted)
        s=run_graph(engine,steps=3)
        assert set(engine.context(s,"act")["tools"])=={"finish"}
        from pocketagent.paths import PocketError
        with pytest.raises(PocketError,match="completed"):
            engine.apply_action(s,Action(tool="list_files",step_id="inspect"),{},0)
        assert cap.load().usage.tools==s.usage.tools
