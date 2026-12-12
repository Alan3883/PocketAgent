"""Wire models. Model proposals never include runtime authority or filesystem paths."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
Goal = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Key = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")]
Refs = Annotated[list[Key], Field(max_length=16)]


class Step(Strict):
    step_id: Key
    objective: Text
    requirement_ids: Annotated[list[Key], Field(min_length=1, max_length=8)]
    depends_on: Refs = Field(default_factory=list)
    acceptance: Text


class Plan(Strict):
    steps: Annotated[list[Step], Field(min_length=1, max_length=8)]


class Action(Strict):
    tool: Key
    step_id: Key
    arguments: dict = Field(default_factory=dict)


class Finding(Strict):
    requirement_id: Key
    statement: Text
    evidence_ids: Annotated[list[Key], Field(min_length=1, max_length=8)]


class Draft(Strict):
    title: Text
    findings: Annotated[list[Finding], Field(min_length=1, max_length=12)]


class Review(Strict):
    requested_input: Text | None = None
    supported: bool
    unmet_requirements: Refs
    reason: Text


class ClaimAssessment(Strict):
    reason: Text
    supported: bool


class CoverageAssessment(Strict):
    reason: Text
    unmet_requirements: Refs
    requested_input: Text | None = None
