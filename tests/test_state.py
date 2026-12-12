import sqlite3

import pytest

from pocketagent.engine import Engine
from pocketagent.graph import run_graph
from pocketagent.paths import PocketError
from pocketagent.schemas import Plan
from pocketagent.state import Capsule, Limits, validate_plan


def test_graph_checkpoint_resume(root, task, scripted):
    with Capsule.open(root, task) as c:
        first = run_graph(Engine(c, scripted), steps=3)
        assert first.status == "PAUSED" and "inspect" in first.completed
        assert (c.folder/"graph.sqlite").stat().st_size
    with Capsule.open(root, task) as c:
        second = run_graph(Engine(c, scripted), steps=1)
        assert first.run_id != second.run_id and second.completed == first.completed
        assert second.usage.iterations == first.usage.iterations + 1
        assert second.contract.task_id == task


def test_persistent_iteration_limit(root, scripted):
    t = Capsule.create(root, "Find evidence", [], limits=Limits(iterations=1))
    with Capsule.open(root, t) as c:
        s = run_graph(Engine(c, scripted))
        assert s.status == "PAUSED" and s.usage.iterations == 1
    with Capsule.open(root, t) as c:
        s = run_graph(Engine(c, scripted))
        assert s.status == "PAUSED" and s.usage.iterations == 1


@pytest.mark.parametrize("dependency", ["s", "missing"])
def test_invalid_dag(root, task, dependency):
    with Capsule.open(root, task) as c:
        plan = Plan.model_validate({"steps":[{"step_id":"s","objective":"Check","requirement_ids":["R1"],
                                             "acceptance":"Evidence","depends_on":[dependency]}]})
        with pytest.raises(PocketError):
            validate_plan(plan,c.load().contract)


def test_cas_and_rollback(root, task):
    with Capsule.open(root, task) as c:
        original = c.load()
        with pytest.raises(PocketError), c.change(original,"wrong") as n:
            n.status = "COMPLETED"
        assert c.load() == original
        with c.change(original,"plan") as n:
            n.status = "PLANNING"
        with pytest.raises(PocketError), c.change(original,"late"):
            pass
        assert c.load().revision == 1
        with pytest.raises(PocketError), c.change(c.load(),"change") as n:
            n.contract.original_request = "different"
        with pytest.raises(PocketError), Capsule.open(root, task):
            pass


def test_unknown_schema_refused(root, task):
    with Capsule.open(root, task) as c:
        c.db.execute("PRAGMA user_version=99")
    with pytest.raises(PocketError, match="schema"), Capsule.open(root, task):
        pass
