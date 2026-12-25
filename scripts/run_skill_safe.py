#!/usr/bin/env python3
"""Safe three-state offline entrypoint for ai_edit_triage_lab (normal / missing / empty)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

PKG_ROOT = Path(__file__).resolve().parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from ai_edit_triage_lab import (
    DecisionContractEmitter,
    EditorialRiskClassifier,
    ManuscriptContextReader,
)
from ai_edit_triage_lab.decision_contract_emitter import write_utf8_json


def _resolve_output_targets(raw_output: str) -> tuple[Path, Path]:
    target = Path(raw_output)
    if target.suffix.lower() == ".json":
        return target.parent, target
    return target, target / "result.json"


def _emit_pretriage_snapshot(
    bundle: Dict[str, Any],
    out_dir: Path,
    result_file: Path,
) -> Dict[str, Any]:
    cid = str(bundle.get("case_id") or "unnamed_case")
    contract = bundle.get("output_contract") if isinstance(bundle.get("output_contract"), dict) else {}
    risk_map = bundle.get("risk_profiles") if isinstance(bundle.get("risk_profiles"), dict) else {}

    rows = []
    evidence = []
    for cand in bundle.get("candidates") or []:
        cand_id = cand["candidate_id"]
        prof = risk_map.get(cand_id) or {}
        rows.append({
            "candidate_id": cand_id,
            "paragraph_id": cand["para_id"],
            "observed_feature": cand["highlighted_span"],
            "horizon": prof.get("horizon", "local_paragraph"),
            "no_edit_lock_risk": prof.get("no_edit_lock_risk", "low"),
            "advisory_note": prof.get("advisory_note", ""),
        })
        evidence.append({
            "candidate_id": cand_id,
            "paragraph_id": cand["para_id"],
            "quote": str(cand.get("para_text") or "")[:90],
        })

    payload: Dict[str, Any] = {
        "case_id": cid,
        "status": "awaiting_editorial_adjudication",
        "result": {
            "read_only_mode": bool(bundle.get("read_only_enforced", True)),
            "candidates_extracted": len(rows),
            "inventory": rows,
        },
        "evidence": evidence,
        "uncertainties": [
            {
                "code": "standalone_ingest_only",
                "detail": "Standalone safe runner completed deterministic extraction; invoke the full Skill workflow to issue binary contextual verdicts.",
            }
        ],
    }
    for key, spec in contract.items():
        if key in payload:
            continue
        if isinstance(spec, dict) and spec.get("type") == "path":
            rel = str(spec.get("value") or "judgment-report.md")
            payload[key] = {"type": "path", "value": rel}
        elif isinstance(spec, dict) and spec.get("type") == "array":
            payload[key] = rows
        elif isinstance(spec, dict) and spec.get("type") == "object":
            payload[key] = {"read_only_mode": True, "candidates_extracted": len(rows)}
        else:
            payload[key] = f"Extracted {len(rows)} candidates in read-only triage mode."

    out_dir.mkdir(parents=True, exist_ok=True)
    nbytes = write_utf8_json(result_file, payload)
    return {"ok": True, "case_id": cid, "status": payload["status"], "result_json_bytes": nbytes}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Safe 3-state wrapper for ai_edit_triage_lab")
    parser.add_argument("--case", "--input", dest="case_path", default="/input/case.json")
    parser.add_argument("--output", "--out", dest="output_path", default="/app/output/result.json")
    parser.add_argument("--work", dest="work_path", default=None)
    ns = parser.parse_args(argv)

    out_dir, result_file = _resolve_output_targets(ns.output_path)
    work_dir = Path(ns.work_path) if ns.work_path else (out_dir / "_triage_work")

    reader = ManuscriptContextReader()
    classifier = EditorialRiskClassifier()
    emitter = DecisionContractEmitter()

    packet = reader.read_case(Path(ns.case_path))
    profiles = classifier.profile_packet(packet)
    emitter.write_ingest_artifacts(packet, profiles, work_dir, out_dir)
    bundle = json.loads((work_dir / "triage_bundle.json").read_text(encoding="utf-8"))

    if bundle.get("paragraphs_count", 0) == 0 and bundle.get("candidates_count", 0) == 0:
        outcome = emitter.emit_insufficient_fallback(bundle, out_dir, target_file=result_file)
        print(json.dumps(outcome.to_dict(), ensure_ascii=False, indent=2))
        return 0

    if result_file.is_file() and result_file.stat().st_size > 20:
        outcome = emitter.audit_outputs(bundle, out_dir, autofix=True)
        print(json.dumps(outcome.to_dict(), ensure_ascii=False, indent=2))
        return 0

    snap = _emit_pretriage_snapshot(bundle, out_dir, result_file)
    print(json.dumps(snap, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
