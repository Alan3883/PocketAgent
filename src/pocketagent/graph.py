"""Real SQLite-checkpointed graph. Durable authority stays in the domain database."""
from __future__ import annotations

from contextlib import closing
import sqlite3
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from langsmith import tracing_context

from .paths import checked_path
from .publication import decide, publish
from .sqlite_bootstrap import prepare_database


class Cursor(TypedDict):
    task: str
    seen: int


def run_graph(engine, *, steps: int | None = None, human: tuple[str,bool] | None = None, on_checkpoint=None):
    cap = engine.cap
    if human is None:
        engine.begin()
        if on_checkpoint is not None:
            on_checkpoint(cap)
    initial = cap.load()
    count = 0

    def cursor():
        s = cap.load()
        return {"task":s.contract.task_id, "seen":s.revision}

    def tick(position):
        nonlocal count
        s = cap.load()
        if position["seen"] == s.revision and s.status in {"PLANNING","RUNNING","VERIFYING"}:
            engine.advance()
            count += 1
            if steps is not None and count >= steps and cap.load().status in {"PLANNING","RUNNING","VERIFYING"}:
                cap.pause("Requested safe boundary")
            if on_checkpoint is not None:
                on_checkpoint(cap)
        return cursor()

    def gate(position):
        # This node is replayed by Command(resume=...). It has no effects.
        interrupt({"task":position["task"], "approval":cap.load().approval})
        return cursor()

    def effect(_):
        publish(cap)
        return cursor()

    def route(_):
        return {"PLANNING":"tick","RUNNING":"tick","VERIFYING":"tick","WAITING_APPROVAL":"gate",
                "COMMITTING":"effect"}.get(cap.load().status, END)

    flow = StateGraph(Cursor)
    for name, node in [("tick",tick),("gate",gate),("effect",effect)]:
        flow.add_node(name,node)
        flow.add_conditional_edges(name,route)
    flow.add_conditional_edges(START,route)
    path = checked_path(cap.folder,"graph.sqlite")
    prepare_database(path)
    with closing(sqlite3.connect(path,check_same_thread=False)) as conn, tracing_context(enabled=False):
        app = flow.compile(checkpointer=SqliteSaver(conn))
        config = {"configurable":{"thread_id":initial.run_id or initial.contract.task_id}, "recursion_limit":256}
        arg = cursor()
        if human is not None:
            snapshot = app.get_state(config)
            match = (snapshot.next == ("gate",) and snapshot.values.get("seen")==initial.revision and
                     snapshot.values.get("task")==initial.contract.task_id)
            decide(cap,*human)
            if match:
                arg = Command(resume=human[0])
            else:
                config["configurable"]["thread_id"] = cap.load().run_id
                arg = cursor()
        app.invoke(arg,config)
    return cap.load()
