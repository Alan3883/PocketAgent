"""PocketBench-only comparators. The production CLI never imports this module."""
from __future__ import annotations

from contextlib import closing
from dataclasses import asdict
import json
import os
import sqlite3
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from pocketagent.documents import digest
from pocketagent.engine import Engine
from pocketagent.model import MARGIN, OUTPUT
from pocketagent.paths import PocketError, read_regular
from pocketagent.publication import binding, output_path, sync_directory, validate
from pocketagent.schemas import Action, Plan, Step
from pocketagent.state import Capsule, put, uid


# Fixed SQL over known columns; only local, freshly allocated in-memory trial databases are restored.
TABLES = (("task","one,rev,body"), ("events","rev,run,kind,data,utc"),
          ("objects","id,kind,body,valid"), ("edges","parent,child,reason"))


def capture(cap):
    return {name:[list(r) for r in cap.db.execute(f"SELECT {cols} FROM {name}")] for name,cols in TABLES}


def restore(memory, saved):
    if memory.execute("PRAGMA database_list").fetchone()[2] != "":
        raise ValueError("Restore requires a private in-memory database")
    memory.execute("BEGIN")
    try:
        for name,_ in reversed(TABLES):
            memory.execute(f"DELETE FROM {name}")
        for name,cols in TABLES:
            marks = ",".join("?" for _ in cols.split(","))
            memory.executemany(f"INSERT INTO {name}({cols}) VALUES({marks})",saved[name])
        memory.commit()
    except BaseException:
        memory.rollback()
        raise


class HistoryEngine(Engine):
    """Ablation: replace evidence packing with a bounded chronological tool transcript."""
    def context(self,s,phase):
        ctx=super().context(s,phase)
        if phase != "act":
            return ctx
        ctx["evidence"]=[]
        ctx["recent_actions"]=[]
        schema=Action.model_json_schema()
        def count():
            return self.model.count_tokens(self.model.messages(phase,ctx,schema))
        selected=set()
        for row in self.cap.db.execute("SELECT data FROM events WHERE kind='action' ORDER BY rev DESC"):
            event=json.loads(row[0])
            passages=[self.cap.get(k,"evidence") for k in event.get("evidence_ids",[])]
            passages=[p for p in passages if p]
            item={"tool":event.get("tool"),"outcome":event.get("outcome"),"evidence":passages}
            ctx["recent_actions"].insert(0,item)
            if count()>self.model.window-OUTPUT-MARGIN:
                ctx["recent_actions"].pop(0)
                break
            selected.update(p["evidence_id"] for p in passages)
        self.packing.update(tokens=count(),selected=sorted(selected),
                            omitted=[k for k,_ in self.cap.objects("evidence") if k not in selected])
        return ctx


def begin_standard(engine, previous=None):
    cap=engine.cap
    s=cap.load()
    with cap.change(s,"standard_restore") as n:
        n.status,n.run_id="RECOVERING",uid("r")
        if previous:
            n.usage=previous.usage.model_copy(deep=True)
        n.usage.active_ms+=n.usage.lease_ms
        n.usage.lease_ms=0
    with cap.change(cap.load(),"standard_route") as n:
        n.status=n.return_to if n.return_to in {"RUNNING","VERIFYING","PLANNING"} and n.plan else "RUNNING" if n.plan else "PLANNING"
        n.manifest={k:v["version"] for k,v in engine.corpus.docs.items()}
        n.corpus_revision=engine.corpus.revision


def supply_bounded_documents(engine):
    """Baseline A receives the same raw synthetic documents without retrieval or planning."""
    cap=engine.cap
    s=cap.load()
    step=Step(step_id="given",objective="Use the supplied document context",requirement_ids=list(s.contract.requirements),
              acceptance="Cite supplied text for every finding")
    refs=[]
    with cap.change(s,"manual_document_context") as n:
        for eid,p in engine.corpus.chunks.items():
            engine.corpus.verify(p.document_id)
            put(cap.db,eid,"evidence",{**asdict(p),"retrieved_by":"manual-context"})
            refs.append(eid)
        put(cap.db,"supplied","step",{"definition":step.model_dump(),"evidence_ids":refs},[(e,"uses_evidence") for e in refs])
        n.plan=Plan(steps=[step])
        n.plan_version=1
        n.completed={"given":"supplied"}
        n.status="RUNNING"
    with cap.change(cap.load(),"single_response") as n:
        n.status="VERIFYING"


class Checkpoint(TypedDict):
    domain: dict


def run_standard(cap,model,variant,limit=None):
    """B loses scratch state on restart. C can restore solely from its framework checkpoint."""
    with closing(sqlite3.connect(":memory:",isolation_level=None)) as mem, closing(
            sqlite3.connect(cap.folder/"standard-graph.sqlite",check_same_thread=False)) as ck, tracing_context(enabled=False):
        cap.db.backup(mem)
        mem.row_factory=sqlite3.Row
        mem.execute("PRAGMA foreign_keys=ON")
        scratch=Capsule(cap.root,cap.folder,mem)
        engine=Engine(scratch,model)
        count=0
        def advance(_):
            nonlocal count
            engine.advance()
            count+=1
            return {"domain":capture(scratch) if variant=="C" else {}}
        def route(_):
            active=scratch.load().status in {"PLANNING","RUNNING","VERIFYING"}
            return "advance" if active and (limit is None or count<limit) else END
        flow=StateGraph(Checkpoint)
        flow.add_node("advance",advance)
        flow.add_edge(START,"advance")
        flow.add_conditional_edges("advance",route)
        app=flow.compile(checkpointer=SqliteSaver(ck) if variant=="C" else None)
        cfg={"configurable":{"thread_id":cap.load().contract.task_id},"recursion_limit":256}
        prior=None
        source="fresh"
        try:
            if variant=="C":
                saved=app.get_state(cfg).values.get("domain")
                if saved:
                    restore(mem,saved)
                    prior=scratch.load()
                    if prior.corpus_revision!=engine.corpus.revision:
                        cap.db.backup(mem)
                        source="framework_full_restart"
                    else:
                        source="framework_checkpoint"
            begin_standard(engine,prior)
            if variant=="A":
                supply_bounded_documents(engine)
            app.invoke({"domain":{}},cfg,durability="sync" if variant=="C" else None)
            state=scratch.load()
            events=[json.loads(r[0]) for r in mem.execute("SELECT data FROM events WHERE run=? AND kind IN ('plan','action','draft','review','claim_review','rejected') ORDER BY rev",(state.run_id,))]
            if limit is None:
                # Only the final state is handed to durable approval/publication.
                mem.backup(cap.db)
            return {"status":state.status,"iterations":state.usage.iterations,"tools":state.usage.tools,
                    "checkpoint_source":source,"events":events}
        finally:
            engine.corpus.close()


class FileFence(TypedDict,total=False):
    action: str
    approval: str
    sha256: str


def standard_effect(cap, *, crash=False):
    """A conventional synchronous framework checkpoint before a create-only file effect."""
    s=cap.load()
    if s.status not in {"COMMITTING","COMPLETED"}:
        raise PocketError("Standard effect requires a trusted approval")
    def prepare(_):
        a,_=validate(cap,s,s.approval)
        if output_path(cap,s).exists():
            raise PocketError("Target existed before framework fence")
        return {"action":uid("a"),"approval":s.approval,"sha256":a["sha256"]}
    def apply(fence):
        current=cap.load()
        if current.status=="COMPLETED":
            return {}
        a,data=validate(cap,current,fence["approval"])
        record=cap.get("decision"+fence["approval"],"decision")
        if not record or not record["approved"] or fence["sha256"]!=a["sha256"]:
            raise PocketError("Invalid framework approval fence")
        target=output_path(cap,current)
        if target.exists():
            outcome="expected_bytes_present"
        else:
            with target.open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            sync_directory(target.parent)
            outcome="created"
        if crash:
            os._exit(86)
        if read_regular(target,len(data))!=data:
            raise PocketError("Conflicting output under framework fence")
        validate(cap,current,fence["approval"])
        with cap.change(current,"framework_verified") as n:
            n.intent=fence["action"]
            put(cap.db,"receipt"+n.intent,"receipt",{"outcome":outcome,"sha256":digest(data),
                "approval":n.approval,"action_id":n.intent},[(n.approval,"framework_authorized")])
            n.status="COMPLETED"
        return {}
    flow=StateGraph(FileFence)
    flow.add_node("fence",prepare)
    flow.add_node("effect",apply)
    flow.add_edge(START,"fence")
    flow.add_edge("fence","effect")
    flow.add_edge("effect",END)
    with closing(sqlite3.connect(cap.folder/"standard-effect.sqlite",check_same_thread=False)) as db,tracing_context(enabled=False):
        app=flow.compile(checkpointer=SqliteSaver(db))
        cfg={"configurable":{"thread_id":s.approval}}
        try:
            pending=app.get_state(cfg)
            if s.status!="COMPLETED":
                app.invoke(None if pending.next else {"approval":s.approval},cfg,durability="sync")
        except (OSError,PocketError) as exc:
            with cap.change(cap.load(),"framework_block") as n:
                n.status,n.reason="BLOCKED",str(exc)
