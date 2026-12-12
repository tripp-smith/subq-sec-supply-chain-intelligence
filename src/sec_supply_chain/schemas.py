"""Pydantic response contracts for closed tasks and discovery."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Answerability(StrEnum):
    ANSWERABLE = "answerable"
    PARTIALLY_ANSWERABLE = "partially_answerable"
    AMBIGUOUS = "ambiguous"
    CONTRADICTORY = "contradictory"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class EvidenceClass(StrEnum):
    DIRECT = "direct"
    CORROBORATED = "corroborated"
    DEDUCED = "deduced"
    INFERRED = "inferred"
    HYPOTHESIS = "hypothesis"
    UNRESOLVED = "unresolved"
    CONTRADICTED = "contradicted"


class EvidencePointer(StrictModel):
    block_id: str
    quote: str


class Claim(StrictModel):
    claim_id: str
    statement: str
    evidence_class: EvidenceClass
    evidence: list[EvidencePointer] = Field(default_factory=list)
    rationale: str = ""
    assumptions: list[str] = Field(default_factory=list)
    counterevidence: list[EvidencePointer] = Field(default_factory=list)


class CalculationInput(StrictModel):
    name: str
    value: str
    unit: str | None = None
    source_block_id: str | None = None


class Calculation(StrictModel):
    name: str
    inputs: list[CalculationInput] = Field(default_factory=list)
    expression: str
    result: str
    rounding: str | None = None


class ClosedAnswer(StrictModel):
    question_id: str
    answerability: Answerability
    answer: str
    confidence: float = Field(ge=0.0, le=1.0)
    claims: list[Claim] = Field(default_factory=list)
    calculations: list[Calculation] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)


class ClosedBenchmarkResponse(StrictModel):
    answers: list[ClosedAnswer]


class DiscoveryFinding(StrictModel):
    finding_id: str
    claim_type: str
    entities: list[str] = Field(default_factory=list)
    product_or_metric: str | None = None
    period: str | None = None
    conclusion: str
    evidence: list[EvidencePointer] = Field(default_factory=list)
    rationale: str
    assumptions: list[str] = Field(default_factory=list)
    counterevidence: list[EvidencePointer] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    limitations: list[str] = Field(default_factory=list)
    follow_up_evidence_required: list[str] = Field(default_factory=list)
    claim_status: Literal[
        "direct",
        "corroborated",
        "deduced",
        "inferred",
        "hypothesis",
        "unresolved",
        "contradicted",
    ]


class DiscoveryResponse(StrictModel):
    findings: list[DiscoveryFinding] = Field(default_factory=list)
