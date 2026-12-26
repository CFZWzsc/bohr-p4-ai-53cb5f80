#!/usr/bin/env python3
"""Offline three-state smoke-test entrypoint (--case / --output) for YujingPanbie."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional, Sequence

PKG_ROOT = Path(__file__).resolve().parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from yujing_panbie.contract_guard import run_safe_three_state


def main(argv: Optional[Sequence[str]] = None) -> int:
    tokens = list(sys.argv[1:] if argv is None else argv)
    kv = {tokens[i]: tokens[i + 1] for i in range(len(tokens) - 1) if tokens[i].startswith("--")}
    case_path = Path(kv.get("--case") or kv.get("--input") or "/input/case.json")
    out_path = Path(kv.get("--output") or kv.get("--out") or "/app/output/result.json")
    result = run_safe_three_state(case_path, out_path)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
