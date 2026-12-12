from pathlib import Path
import shutil

import pytest

from pocketagent.model import LocalModel, compact
from pocketagent.schemas import Action, Draft, Plan, Review
from pocketagent.state import Capsule


class FixtureModel:
    """Only tests import this policy; production CLI always constructs LocalModel."""
    mode = "scripted"
    usage = {}
    window = 8192
    messages = staticmethod(LocalModel.messages)

    @staticmethod
    def count_tokens(messages):
        return len(compact(messages).encode()) // 3 + 1  # Labeled deterministic test counter.

    def propose_plan(self, context, *, replan=False):
        return Plan.model_validate({"steps":[{"step_id":"inspect","objective":"Inspect reported transfer",
              "requirement_ids":list(context["contract"]["requirements"]), "acceptance":"Find evidence"}]})

    def propose_action(self, c):
        step = "inspect"
        if c["completed_steps"]:
            tool, args = "finish", {}
        elif c["evidence"]:
            tool, args = "complete_step", {"evidence_ids":[p["evidence_id"] for p in c["evidence"]]}
        else:
            tool, args = "search_documents", {"query":"reviewer", "top_k":4}
        return Action(tool=tool, step_id=step, arguments=args)

    def check_claim(self, c):
        return Review(supported=True,unmet_requirements=[],reason="Scripted claim check")

    def review(self, c):
        return Review(supported=True,unmet_requirements=[],reason="Fixture review")

    def synthesize(self, c):
        return Draft.model_validate({"title":"Control review","findings":[
            {"requirement_id":r, "statement":"Compare the stated two-reviewer rule with the recorded single reviewer.",
             "evidence_ids":[p["evidence_id"] for p in c["evidence"]]} for r in c["contract"]["requirements"]]})


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "portable"
    shutil.copytree(Path(__file__).parents[1] / "data/fixtures/risk", root / "workspace/source")
    return root


@pytest.fixture
def task(root):
    return Capsule.create(root, "Compare the transfer policy with the incident.", [])


@pytest.fixture
def scripted():
    return FixtureModel()
