"""Release gates that require independent requirement IDs or an already-recorded human decision."""
import pytest

from pocketagent.engine import Engine
from pocketagent.graph import run_graph
from pocketagent.publication import decide, publish
from pocketagent.schemas import Action, Draft, Review
from pocketagent.state import Capsule


@pytest.mark.parametrize("mode", ["missing_id", "unmet_coverage"])
def test_explicit_requirements_need_representation_and_separate_coverage(tmp_path, scripted, mode):
    root = tmp_path / "fresh"
    source = root / "workspace/source"
    source.mkdir(parents=True)
    (source / "dispatch.txt").write_text("Parcel Orchid left Dock Seven.\nThe collection window closes at noon.")
    requirements = ["Name the departure dock.", "Give the collection deadline."]
    task = Capsule.create(root, "Prepare a dispatch note.", requirements)
    calls = []

    class Decisions(type(scripted)):
        def propose_action(self, context):
            if not context["evidence"] and not context["completed_steps"]:
                return Action(tool="read_document", step_id="inspect", arguments={"document_id":context["files"][0]["document_id"]})
            return super().propose_action(context)

        def synthesize(self, context):
            finding = {"requirement_id":"R1","statement":"Parcel Orchid left Dock Seven.",
                       "evidence_ids":[context["evidence"][0]["evidence_id"]]}
            findings = [finding] if mode == "missing_id" else [finding, {**finding,"requirement_id":"R2"}]
            return Draft.model_validate({"title":"Dispatch note","findings":findings})

        def check_claim(self, context):
            calls.append("claim")
            assert context["finding"] in context["cited_passages"][0]["text"]
            return Review(supported=True, unmet_requirements=[], reason="Exact source sentence")

        def review(self, context):
            calls.append("coverage")
            assert context["contract"]["requirements"] == {"R1":requirements[0],"R2":requirements[1]}
            assert "noon" not in context["exact_draft"] and "noon" in context["raw_support"][0]["text"]
            return Review(supported=False, unmet_requirements=["R2"], reason="The deadline is missing")

    with Capsule.open(root,task) as cap:
        engine=Engine(cap, Decisions())
        try:
            state=run_graph(engine)
            assert state.status=="PAUSED" and not state.approval and not cap.objects("receipt")
            assert not (root/"workspace/output").exists()
            assert calls == ([] if mode=="missing_id" else ["claim","claim","coverage"])
        finally:
            engine.corpus.close()


def test_draft_changed_after_affirmative_decision_blocks_before_prepare(root, task, scripted):
    with Capsule.open(root,task) as cap:
        engine=Engine(cap,scripted)
        try:
            waiting=run_graph(engine)
            decide(cap, waiting.approval, True)
            assert cap.load().status == "COMMITTING"
            (cap.folder/cap.get(waiting.artifact)["path"]).write_bytes(b"different content")
            publish(cap)
            assert cap.load().status == "BLOCKED" and not cap.objects("intent") and not cap.objects("receipt")
            assert not (root/"workspace/output"/waiting.contract.target).exists()
        finally:
            engine.corpus.close()


def test_source_change_after_effect_preserves_bytes_and_blocks_commit(root, task, scripted):
    with Capsule.open(root,task) as cap:
        engine=Engine(cap,scripted)
        try:
            waiting=run_graph(engine)
            data=(cap.folder/cap.get(waiting.artifact)["path"]).read_bytes()
            decide(cap,waiting.approval,True)
            def change_source(point):
                if point=="after_effect":
                    (root/"workspace/source/addition.md").write_text("New dispatch record.")
            publish(cap,hook=change_source)
            assert cap.load().status=="BLOCKED" and len(cap.objects("intent"))==1
            assert not cap.objects("receipt") and (root/"workspace/output"/waiting.contract.target).read_bytes()==data
        finally:
            engine.corpus.close()
