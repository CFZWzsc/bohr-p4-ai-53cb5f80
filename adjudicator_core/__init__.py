"""Cleanroom Wave-4 Paradigm-1 Split-Turn OOXML scholarly context adjudicator package."""

from __future__ import annotations

from .dossier_publisher import (
    CHUNK_BYTE_BUDGET,
    CHUNK_CHAR_BUDGET,
    INDEX_BYTE_BUDGET,
    INDEX_CHAR_BUDGET,
    OoxmlDossierPublisher,
    STDOUT_BYTE_BUDGET,
    WORK_BASELINE_NAME,
    WORK_CHUNK_PREFIX,
    WORK_INDEX_NAME,
    WORK_REPORT_DRAFT_NAME,
    WORK_STATE_NAME,
    WORK_VERDICTS_PAYLOAD_NAME,
    dump_json_file,
    emit_compact_stdout,
)
from .schema_consolidator import (
    CaseWorkspace,
    FactualProfile,
    FrozenCandidate,
    SchemaConsolidator,
)
from .span_triage_engine import (
    BaselineTriageReference,
    SplitTurnReconciler,
    publish_final_deliverables,
)
from .verdict_gatekeeper import (
    MAX_RESULT_BYTES,
    MIN_RESULT_BYTES,
    VerdictGatekeeper,
)
from .xml_stream_parser import (
    CommentEntry,
    DocumentStreamResult,
    HighlightOccurrence,
    ParagraphRecord,
    compute_file_sha256,
    load_manuscript_document,
    normalize_whitespace,
)

__all__ = [
    "BaselineTriageReference",
    "CHUNK_BYTE_BUDGET",
    "CHUNK_CHAR_BUDGET",
    "CaseWorkspace",
    "CommentEntry",
    "DocumentStreamResult",
    "FactualProfile",
    "FrozenCandidate",
    "HighlightOccurrence",
    "INDEX_BYTE_BUDGET",
    "INDEX_CHAR_BUDGET",
    "MAX_RESULT_BYTES",
    "MIN_RESULT_BYTES",
    "OoxmlDossierPublisher",
    "ParagraphRecord",
    "STDOUT_BYTE_BUDGET",
    "SchemaConsolidator",
    "SplitTurnReconciler",
    "VerdictGatekeeper",
    "WORK_BASELINE_NAME",
    "WORK_CHUNK_PREFIX",
    "WORK_INDEX_NAME",
    "WORK_REPORT_DRAFT_NAME",
    "WORK_STATE_NAME",
    "WORK_VERDICTS_PAYLOAD_NAME",
    "compute_file_sha256",
    "dump_json_file",
    "emit_compact_stdout",
    "load_manuscript_document",
    "normalize_whitespace",
    "publish_final_deliverables",
]
