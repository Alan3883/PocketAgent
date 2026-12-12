from pocketagent.engine import Engine
from pocketagent.graph import run_graph
from pocketagent.publication import revise_citations
from pocketagent.schemas import Draft, Review
from pocketagent.state import Capsule


def test_exact_revision_revokes_first_request_and_isolates_review(root,task,scripted):
    calls = []
    class CitationCase(type(scripted)):
        def synthesize(self,c):
            incident = next(p for p in c["evidence"] if p["path"]=="incidents.txt")
            return Draft.model_validate({"title":"Synthetic control","findings":[{"requirement_id":"R1",
                "statement":"Approval came the following day, after the prior-approval deadline.",
                "evidence_ids":[incident["evidence_id"]]}]})

        def check_claim(self,c):
            calls.append(c)
            return Review(supported=True,unmet_requirements=[],reason="Simulated verdict")
    with Capsule.open(root,task) as cap:
        engine = Engine(cap,CitationCase())
        v1 = run_graph(engine)
        old = cap.get(v1.artifact)
        path = cap.folder/old["path"]
        before = path.read_bytes()
        policy = next(k for k,v in cap.objects("evidence") if v["path"]=="policy.md")
        revise_citations(engine,v1.artifact,1,policy)
        assert not cap.get(v1.approval) and not cap.get(v1.artifact)
        assert cap.load().status=="VERIFYING" and cap.load().approval is None
        v2 = run_graph(engine)
        new = cap.get(v2.artifact)
        assert path.read_bytes()==before and new["sha256"]!=old["sha256"] and new["version"]==2
        assert v2.status=="WAITING_APPROVAL" and v2.approval != v1.approval
        assert not cap.objects("intent") and not (root/"workspace/output").exists()
        assert [set(p["path"] for p in c["cited_passages"]) for c in calls] == [{"incidents.txt"},{"incidents.txt","policy.md"}]
        assert all(set(c)=={"finding","cited_passages"} for c in calls)


def test_reviewer_can_block_a_finding(root,task,scripted):
    class Rejecting(type(scripted)):
        def check_claim(self,c):
            return Review(supported=False,unmet_requirements=["R1"],reason="Missing cited support")
    with Capsule.open(root,task) as cap:
        s = run_graph(Engine(cap,Rejecting()))
        assert s.status=="PAUSED" and s.approval is None and not cap.objects("receipt")


def test_budget_grant_is_restricted_to_review_of_exact_current_bytes(root,task,scripted):
    import pytest
    from pocketagent.paths import PocketError
    from pocketagent.publication import grant_review_calls
    with Capsule.open(root,task) as cap:
        engine=Engine(cap,scripted)
        s=run_graph(engine)
        a=cap.get(s.artifact)
        with pytest.raises(PocketError):
            grant_review_calls(engine,s.artifact,a["sha256"],1)
        with pytest.raises(PocketError), cap.change(s,"untrusted") as n:
            n.additional_review_calls=1


def test_stale_graph_wait_starts_from_approved_domain_state(root,task,scripted):
    with Capsule.open(root,task) as cap:
        s=run_graph(Engine(cap,scripted))
        with cap.change(s,"inspection") as n:
            n.observation={"outcome":"inspection"}
        n=run_graph(Engine(cap,None),human=(s.approval,True))
        assert n.status=="COMPLETED" and len(cap.objects("receipt"))==1


def test_missing_user_input_verdict_blocks_publication(root,task,scripted):
    from pocketagent.schemas import Review
    class NeedsInput(type(scripted)):
        def review(self,c):
            return Review(reason="The requested source is absent",supported=False,unmet_requirements=["R1"],
                          requested_input="Supply the signed override")
    with Capsule.open(root,task) as cap:
        s=run_graph(Engine(cap,NeedsInput()))
        assert s.status=="BLOCKED" and not s.approval and not cap.objects("receipt")


def test_upgrade_preserves_prior_passing_review_for_exact_pending_approval(root,task,scripted,monkeypatch):
    from pocketagent import publication
    with Capsule.open(root,task) as cap:
        monkeypatch.setattr(publication,"CLAIM_REVIEW_PROTOCOL","citation-support-2")
        waiting=run_graph(Engine(cap,scripted))
        # Reproduce the earlier approval encoding, before the protocol field existed.
        cap.db.execute("UPDATE objects SET body=json_remove(body,'$.claim_review_protocol') WHERE id=?",(waiting.approval,))
        monkeypatch.setattr(publication,"CLAIM_REVIEW_PROTOCOL","citation-support-3")
        done=run_graph(Engine(cap,None),human=(waiting.approval,True))
        assert done.status=="COMPLETED" and len(cap.objects("receipt"))==1


def test_grant_is_recovered_only_for_its_exact_draft(root,task,scripted):
    from pocketagent.publication import grant_review_calls, review_limit
    class Rejecting(type(scripted)):
        def check_claim(self,context):
            return Review(supported=False,unmet_requirements=[],reason="Synthetic missing citation")
    with Capsule.open(root,task) as cap:
        engine=Engine(cap,Rejecting())
        s=run_graph(engine)
        aid,a=cap.objects("artifact")[-1]
        grant_review_calls(engine,aid,a["sha256"],2)
        engine.corpus.close()
    with Capsule.open(root,task) as cap:
        s=cap.load()
        assert review_limit(cap,s,aid)==s.limits.iterations+2
        assert review_limit(cap,s,"vDifferent")==s.limits.iterations


def test_obligation_guard_preserves_negative_semantics_and_requires_cited_rule():
    from pocketagent.report import guard_cited_obligation
    yes=Review(supported=True,unmet_requirements=[],reason="scripted acceptance")
    no=Review(supported=False,unmet_requirements=[],reason="wrong subject")
    claim="The catalog requires two signatures."
    observation=[{"text":"Two volunteers signed the register."}]
    rule=[{"text":"Each catalog entry must have two signatures."}]
    assert not guard_cited_obligation(claim,observation,yes).supported
    assert guard_cited_obligation(claim,rule,yes).supported
    assert not guard_cited_obligation(claim,rule,no).supported
    assert guard_cited_obligation("Two volunteers signed.",observation,yes).supported
