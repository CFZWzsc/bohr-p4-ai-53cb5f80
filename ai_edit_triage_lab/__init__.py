"""Clean-room editorial triage engine separating surface AI-style cues from real editing defects."""

from __future__ import annotations

from .manuscript_context_reader import (
    AuthorNote,
    EditorialPacket,
    GroupedCandidate,
    ManuscriptParagraph,
    ManuscriptContextReader,
)
from .editorial_risk_classifier import (
    CandidateRiskProfile,
    EditorialRiskClassifier,
    HorizonTier,
)
from .decision_contract_emitter import (
    AuditOutcome,
    DecisionContractEmitter,
    MAX_RESULT_BYTES,
)

__version__ = "1.0.0"

__all__ = [
    "__version__",
    "AuthorNote",
    "EditorialPacket",
    "GroupedCandidate",
    "ManuscriptParagraph",
    "ManuscriptContextReader",
    "CandidateRiskProfile",
    "EditorialRiskClassifier",
    "HorizonTier",
    "AuditOutcome",
    "DecisionContractEmitter",
    "MAX_RESULT_BYTES",
]
