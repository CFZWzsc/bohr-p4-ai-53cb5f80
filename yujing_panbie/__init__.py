"""YujingPanbie: clean-room contextual editorial judgment toolkit for scientific manuscripts."""

from __future__ import annotations

from .anchor_linker import build_workspace_artifacts, load_case_bundle
from .contract_guard import MAX_JSON_BYTES, finalize_outputs, run_safe_three_state
from .ooxml_stream import DocumentPayload, parse_manuscript_file

__version__ = "2.0.0"

__all__ = [
    "DocumentPayload",
    "MAX_JSON_BYTES",
    "__version__",
    "build_workspace_artifacts",
    "finalize_outputs",
    "load_case_bundle",
    "parse_manuscript_file",
    "run_safe_three_state",
]
