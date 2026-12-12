from pathlib import Path

import pymupdf
import pytest

from pocketagent.documents import Corpus
from pocketagent.engine import Engine
from pocketagent.graph import run_graph
from pocketagent.model import Overflow
from pocketagent.paths import PocketError
from pocketagent.report import render
from pocketagent.schemas import Action, Draft
from pocketagent.state import Capsule
from pocketagent.tools import execute_read


def test_appledouble_metadata_does_not_change_document_inventory(root):
    source = root / "workspace/source"
    (source / "._notes.md").write_text("An actual Markdown source")
    before = Corpus(source)
    try:
        assert "._notes.md" in {doc["path"] for doc in before.docs.values()}
        sidecar = source / "._policy.md"
        sidecar.write_bytes(b"\x00\x05\x16\x07\x00\x02\x00\x00Mac OS X\xff")
        after = Corpus(source)
        try:
            assert after.revision == before.revision
            assert after.docs == before.docs
            assert sidecar.is_file()
        finally:
            after.close()
    finally:
        before.close()


def test_pdf_lines_bm25_and_scope(root):
    source = root / "workspace/source"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50,70),"Synthetic cover")
        pdf.new_page().insert_text((50,70),"A transfer needs review")
        pdf.save(source/"manual.pdf")
    c = Corpus(source)
    try:
        doc = next(d for d in c.docs.values() if d["path"]=="manual.pdf")
        p, = c.select('transfer OR " NEAR(', 3, doc["document_id"])
        assert p.locator.startswith("P2:L1-L1") and p.text.strip() == "A transfer needs review"
        assert c.select("nonexistent",1,None) == []
        with pytest.raises(PocketError):
            c.select("transfer",1,"dOther")
        assert doc["pages"] == 2
    finally:
        c.close()


def test_changed_bytes_during_read(root):
    c = Corpus(root/"workspace/source")
    doc = next(iter(c.docs.values()))
    (c.source/doc["path"]).write_text("changed")
    with pytest.raises(PocketError, match="changed"):
        execute_read(c, Action(tool="read_document",step_id="s",arguments={"document_id":doc["document_id"]}))


def test_image_only_pdf_rejected(root):
    with pymupdf.open() as pdf:
        pdf.new_page()
        pdf.save(root/"workspace/source/blank.pdf")
    with pytest.raises(PocketError, match="image-only"):
        Corpus(root/"workspace/source")


def test_context_and_citations(root,task,scripted):
    with Capsule.open(root,task) as cap:
        e = Engine(cap,scripted)
        s = run_graph(e,steps=3)
        ctx = e.context(s,"synthesize")
        assert e.packing["tokens"] <= e.packing["input_limit"] and len(e.packing["selected"])==2
        draft = scripted.synthesize(ctx)
        assert b"L1-L3" in render(cap,e.corpus,s,draft) and b"policy.md" in render(cap,e.corpus,s,draft)
        draft.findings[0].evidence_ids=["eFake"]
        with pytest.raises(PocketError, match="outside"):
            render(cap,e.corpus,s,draft)
        scripted.window = 100
        with pytest.raises(Overflow):
            e.context(s,"plan")
    other = Capsule.create(root,"Different task",[])
    with Capsule.open(root,other) as cap:
        assert cap.objects("evidence")==[]


def test_long_line_has_distinct_chunks(root):
    (root/"workspace/source/long.txt").write_text("word " * 1300)
    c = Corpus(root/"workspace/source")
    chunks = [p for p in c.chunks.values() if p.path=="long.txt"]
    assert len(chunks)>1 and all(p.locator=="L1-L1" and len(p.text)<=1600 for p in chunks)
    assert len({p.evidence_id for p in chunks})==len(chunks)


def test_recall_filters_versions_and_separates_historical_events(root,task,scripted):
    from pocketagent.memory import Recall,recall
    with Capsule.open(root,task) as cap:
        e=Engine(cap,scripted)
        run_graph(e)
        assert recall(cap,e.corpus,Recall(query="reviewer",kind="claim"))
        assert recall(cap,e.corpus,Recall(query="reviewer",kind="evidence"))
        assert all(row["historical"] for row in recall(cap,e.corpus,Recall(query="action",kind="episode")))
        (root/"workspace/source/policy.md").write_text("Revised unrelated text")
        new=Engine(cap,scripted)
        new.begin()
        assert not recall(cap,new.corpus,Recall(query="reviewer",kind="claim"))
        assert all(x["source"]!="policy.md" for x in recall(cap,new.corpus,Recall(query="reviewer",kind="evidence")))


def test_document_catalog_can_page_beyond_first_batch(root):
    for i in range(55):
        (root/"workspace/source"/f"page-{i:02}.txt").write_text(f"Source {i}")
    corpus=Corpus(root/"workspace/source")
    try:
        first=execute_read(corpus,Action(tool="list_files",step_id="s",arguments={"limit":48}))
        last=execute_read(corpus,Action(tool="list_files",step_id="s",arguments={"limit":48,"offset":first["next_offset"]}))
        assert last["next_offset"] is None and len({d["document_id"] for d in first["files"]+last["files"]})==57
    finally:
        corpus.close()
