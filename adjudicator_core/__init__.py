"""Clean-room scholarly manuscript context adjudicator package."""

from __future__ import annotations

from .dossier_publisher import (
    BriefAndDossierWriter,
    dump_json_file,
    emit_compact_stdout,
)
from .schema_consolidator import (
    CaseWorkspace,
    FactualProfile,
    FrozenCandidate,
    SchemaConsolidator,
)
from .verdict_gatekeeper import (
    MAX_RESULT_BYTES,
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
    "BriefAndDossierWriter",
    "CaseWorkspace",
    "CommentEntry",
    "DocumentStreamResult",
    "FactualProfile",
    "FrozenCandidate",
    "HighlightOccurrence",
    "MAX_RESULT_BYTES",
    "ParagraphRecord",
    "SchemaConsolidator",
    "VerdictGatekeeper",
    "compute_file_sha256",
    "dump_json_file",
    "emit_compact_stdout",
    "load_manuscript_document",
    "normalize_whitespace",
]
