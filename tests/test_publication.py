import shutil

import pytest

from pocketagent.documents import digest
from pocketagent.engine import Engine
from pocketagent.graph import run_graph
from pocketagent.paths import PocketError
from pocketagent.state import Capsule


def waiting(root,task,scripted):
    with Capsule.open(root,task) as cap:
        s = run_graph(Engine(cap,scripted))
        assert s.status == "WAITING_APPROVAL" and not (root/"workspace/output").exists()
        return s


def test_relocation_approve_replay(root,task,scripted,tmp_path):
    source = root/"workspace/source/incidents.txt"
    before = source.read_bytes()
    s = waiting(root,task,scripted)
    moved = tmp_path/"other mount"
    shutil.copytree(root,moved)
    with Capsule.open(moved,task) as cap:
        n = run_graph(Engine(cap,None),human=(s.approval,True))
        assert n.status == "COMPLETED" and n.run_id != s.run_id
        a = cap.get(n.artifact)
        out = moved/"workspace/output"/s.contract.target
        assert digest(out.read_bytes()) == a["sha256"]
        assert (moved/"workspace/source/incidents.txt").read_bytes() == before
        with pytest.raises(PocketError):
            run_graph(Engine(cap,None),human=(s.approval,True))
        assert len(cap.objects("receipt")) == 1


@pytest.mark.parametrize("change", ["draft","source","target","approval"])
def test_changed_binding_rejected(root,task,scripted,change):
    s = waiting(root,task,scripted)
    with Capsule.open(root,task) as cap:
        if change=="draft":
            (cap.folder/cap.get(s.artifact)["path"]).write_text("replacement")
        elif change=="source":
            (root/"workspace/source/extra.txt").write_text("new source")
        elif change=="target":
            cap.db.execute("UPDATE objects SET body=json_set(body,'$.target','other.md') WHERE id=?", (s.approval,))
        with pytest.raises(PocketError):
            run_graph(Engine(cap,None),human=(s.approval if change!="approval" else "wrong",True))
        assert not (root/"workspace/output").exists()


def test_preexisting_matching_bytes_not_adopted(root,task,scripted):
    s = waiting(root,task,scripted)
    with Capsule.open(root,task) as cap:
        folder = root/"workspace/output"
        folder.mkdir()
        original = (cap.folder/cap.get(s.artifact)["path"]).read_bytes()
        target = folder/s.contract.target
        target.write_bytes(original)
        n = run_graph(Engine(cap,None),human=(s.approval,True))
        assert n.status=="BLOCKED" and n.intent is None and target.read_bytes()==original


def test_reject_after_restart(root,task,scripted):
    s = waiting(root,task,scripted)
    with Capsule.open(root,task) as cap:
        n = run_graph(Engine(cap,None),human=(s.approval,False))
        assert n.status == "CANCELLED" and not (root/"workspace/output").exists()
