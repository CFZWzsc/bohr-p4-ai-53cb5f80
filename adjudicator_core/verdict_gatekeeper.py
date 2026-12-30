"""Declarative R01-R10 non-destructive verdict gatekeeper and <=19.5 KB compactor."""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

from .dossier_publisher import (
    BriefAndDossierWriter,
    dump_json_file,
    extract_contract_status_enum,
    select_completed_status,
)
from .schema_consolidator import DOI_REGEX, PVALUE_REGEX, read_json_lenient
from .xml_stream_parser import normalize_whitespace

MAX_RESULT_BYTES = 19500

BINARY_VERDICT_SET = frozenset({"应修改", "应保留"})
VERDICT_ALIAS_KEYS: Tuple[str, ...] = ("verdict", "judgment", "decision", "判断", "结论", "二元判断")
DIRECTION_ALIAS_KEYS: Tuple[str, ...] = ("handling_direction", "direction", "treatment", "action", "处理方向")
QUOTE_ALIAS_KEYS: Tuple[str, ...] = ("verbatim_quote", "quote", "evidence_quote", "context_quote", "anchor_quote")

REWRITE_KEYS_FORBIDDEN = frozenset({
    "rewritten_text",
    "rewritten_manuscript",
    "revised_paragraph",
    "revised_manuscript",
    "full_rewrite",
    "rewritten_draft",
    "改写稿",
    "改写后原文",
    "修改后正文",
    "全文改写",
})
REWRITE_HEADING_RE = re.compile(
    r"^#{1,3}\s*(?:改写稿|修改后全文|完整改写稿|全文改写|润色后正文|rewritten\s+manuscript|revised\s+full\s+text)\s*$",
    re.IGNORECASE | re.MULTILINE,
)
PROTECTED_DELETION_RE = re.compile(
    r"(?:(?:删除|删去|移除|去掉|削弱)(?:该|此|上述|其)?(?:定义|概念界定|操作性定义|限制|局限|外推边界|适用边界|适用条件|否定|阴性结果|无显著结果|伦理|知情同意|限定语|认知限定|方法步骤|步骤顺序)"
    r"|(?:delete|remove|drop|strip|weaken)\s+(?:the\s+)?(?:definition|limitation|caveat|hedge|negation|negative\s+result|ethics|boundary|protocol\s+step))",
    re.IGNORECASE,
)
QUANT_DELETION_RE = re.compile(
    r"(?:(?:删除|删去|移除|去掉)(?:该|此|上述|其)?(?:数值|数字|数据|样本量|统计量|单位|p\s*值|引文|参考文献|DOI)"
    r"|(?:delete|remove|drop)\s+(?:the\s+)?(?:number|statistic|sample\s+size|unit|p-?value|citation|doi))",
    re.IGNORECASE,
)
NEGATION_GUARD_RE = re.compile(
    r"(?:\bno\b|\bnot\b|\bnever\b|\bwithout\b|\bforbid|\bprohibit|\bdo\s+not\b|\bmust\s+not\b|\bpreserve|\bretain|严禁|禁止|不可|不得|切勿|不要|避免|无须|无需|不删除|不删去|不移除|完整保留|须保留|保留)",
    re.IGNORECASE,
)
DEFENSIVE_DISCLAIMER_RE = re.compile(
    r"(?:由于缺乏(?:数据|原文|材料|上下文)|由于无法(?:获取|读取)(?:原文|稿件|数据)|因(?:材料|数据|信息)不足无法(?:判断|完成)|"
    r"due\s+to\s+lack\s+of\s+(?:data|context|source\s+text)|cannot\s+be\s+judged\s+due\s+to\s+missing\s+data)",
    re.IGNORECASE,
)
PROSE_TRIM_KEYS = frozenset({
    "detailed_analysis",
    "commentary",
    "explanation",
    "rationale",
    "notes",
    "note",
    "reasoning",
    "discussion",
})
FOLD_TABLE = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "，": ",", "。": ".", "；": ";", "：": ":", "（": "(", "）": ")",
    "“": '"', "”": '"',
})


def _fold_str(text: str) -> str:
    return normalize_whitespace(text.lower().translate(FOLD_TABLE))


def _non_blank(val: Any) -> bool:
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (list, dict)):
        return bool(val)
    return val is not None


def align_quote_to_corpus(quote: str, corpus_lines: Sequence[str], min_ratio: float = 0.90) -> Optional[str]:
    """Match a verbatim quote against corpus lines with >= min_ratio similarity."""
    folded_q = _fold_str(quote)
    if len(folded_q) < 4:
        return None
    clean_q = normalize_whitespace(quote)

    direct = next((line for line in corpus_lines if folded_q in _fold_str(line)), None)
    if direct is not None:
        m = re.search(re.escape(clean_q), direct, flags=re.IGNORECASE)
        return m.group(0) if m else clean_q

    qlen = len(folded_q)
    best_pair: Tuple[float, Optional[str]] = (0.0, None)
    for line in corpus_lines:
        folded_line = _fold_str(line)
        if len(folded_line) < max(4, int(qlen * 0.78)):
            continue
        sm = difflib.SequenceMatcher(None, folded_q, folded_line)
        blk = sm.find_longest_match(0, qlen, 0, len(folded_line))
        if blk.size < max(4, int(qlen * 0.68)):
            continue
        start = max(0, blk.b - blk.a)
        end = min(len(folded_line), start + qlen + 6)
        score = difflib.SequenceMatcher(None, folded_q, folded_line[start:end]).ratio()
        if score >= min_ratio and score > best_pair[0]:
            sliced = line[min(start, len(line)) : min(end, len(line))].strip()
            best_pair = (score, sliced or clean_q)
    return best_pair[1]


def _iter_tree(node: Any, quote_list_ctx: bool = False) -> Iterator[Tuple[Any, bool]]:
    """Recursive generator yielding every dict/list container with quote-list context flag."""
    yield node, quote_list_ctx
    if isinstance(node, dict):
        for k, v in node.items():
            if isinstance(v, (dict, list)):
                next_ctx = any(tok in k.lower() for tok in ("quote", "excerpt", "verbatim"))
                yield from _iter_tree(v, next_ctx)
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, (dict, list)):
                yield from _iter_tree(item, quote_list_ctx)


@dataclass
class _TreeAuditReport:
    found_verdicts: Dict[str, Set[str]] = field(default_factory=dict)
    extra_ids: List[str] = field(default_factory=list)
    non_binary: List[str] = field(default_factory=list)
    rewrite_keys: List[str] = field(default_factory=list)
    unmatched_quotes: List[str] = field(default_factory=list)
    harm_hits: List[str] = field(default_factory=list)
    quant_del_hits: List[str] = field(default_factory=list)
    quotes_total: int = 0
    quotes_ok: int = 0
    mutated: bool = False


@dataclass(frozen=True)
class _RuleContext:
    res_obj: Dict[str, Any]
    cid: str
    contract: Mapping[str, Any]
    out_dir: Path
    rep_path: Path
    csv_path: Path
    rep_text: str
    expected_cands: Mapping[str, Mapping[str, Any]]
    cands_total: int
    allowed_dois: Set[str]
    allowed_pvals: Set[str]
    read_only: bool
    cur_bytes: int
    report: _TreeAuditReport


class VerdictGatekeeper:
    """Evaluates R01-R10 editorial adjudication rules non-destructively with safe --autofix."""

    def emit_empty_or_missing_fallback(
        self, state: Mapping[str, Any], out_dir: Path, target_json: Optional[Path] = None
    ) -> Dict[str, Any]:
        out_dir.mkdir(parents=True, exist_ok=True)
        cid = str(state.get("case_id") or "unnamed_case")
        contract = state.get("output_contract") if isinstance(state.get("output_contract"), dict) else {}
        enum_vals = extract_contract_status_enum(contract)
        status_val = "insufficient_evidence"
        if enum_vals and status_val not in enum_vals:
            status_val = next(
                (st for st in ("insufficient_input", "无法判断", "partial", "部分完成", "failed", "失败") if st in enum_vals),
                enum_vals[-1],
            )

        uncertainties = [
            {"kind": "missing_or_empty_input", "detail": "输入目录未包含可读稿件段落或高亮候选，已按三态安全规范如实记录缺口。"},
            *({"kind": "ingest_diagnostic", "detail": str(d)} for d in (state.get("diagnostics") or ())),
        ]
        payload: Dict[str, Any] = {
            "case_id": cid,
            "status": status_val,
            "result": {"read_only_mode": True, "judgments": []},
            "evidence": [],
            "uncertainties": uncertainties,
        }
        for key, spec in contract.items():
            if key in payload:
                continue
            spec_type = spec.get("type") if isinstance(spec, Mapping) else None
            payload[key] = (
                {"type": "path", "value": str(spec.get("value") or "")}
                if spec_type == "path"
                else ([] if spec_type == "array" else ({"status": status_val} if spec_type == "object" else f"{status_val}: no readable input"))
            )

        dest = target_json or (out_dir / "result.json")
        nbytes = dump_json_file(dest, payload, compact=True)
        return {
            "ok": True,
            "case_id": cid,
            "status": status_val,
            "candidates_covered": "0/0",
            "verdict_tally": {"应修改": 0, "应保留": 0},
            "quotes_verified": "0/0",
            "result_json_bytes": nbytes,
            "hard_fails": [],
            "fail_reasons": [],
            "next_step": "Emitted graceful insufficient_evidence fallback for missing/empty input.",
        }

    def finalize(self, state: Mapping[str, Any], out_dir: Path, autofix: bool = False) -> Dict[str, Any]:
        cid = str(state.get("case_id") or "unnamed_case")
        cands_total = int(state.get("candidates_total") or 0)
        paras_total = int(state.get("paragraphs_total") or 0)
        if cands_total == 0 and paras_total == 0:
            return self.emit_empty_or_missing_fallback(state, out_dir)

        res_path = out_dir / "result.json"
        rep_path = out_dir / "judgment-report.md"
        csv_path = out_dir / "candidate-inventory.csv"

        res_obj, err = read_json_lenient(res_path)
        if err or not isinstance(res_obj, dict):
            return {
                "ok": False,
                "case_id": cid,
                "status": "missing_result",
                "hard_fails": ["R01"],
                "fail_reasons": [f"R01:unreadable_result_json:{err}"],
                "result_json_bytes": 0,
                "next_step": "Write valid /app/output/result.json with unified 5 outer keys and all output_contract keys at root, then re-run finalize --autofix.",
            }

        contract = state.get("output_contract") if isinstance(state.get("output_contract"), dict) else {}
        expected_cands = {c["candidate_id"]: c for c in (state.get("candidates") or ())}
        corpus_lines = self._gather_corpus(state)
        allowed_dois = set(state.get("source_dois") or ())
        allowed_pvals = set(state.get("source_pvalues") or ()) or {
            m.group(2).lower() for m in PVALUE_REGEX.finditer(" ".join(corpus_lines))
        }
        read_only = bool(state.get("read_only_mode", True))

        fixes: List[str] = []
        mutated = self._apply_mechanical_fixes(res_obj, cid, contract, out_dir, csv_path, state, fixes) if autofix else False

        rep_text = rep_path.read_text(encoding="utf-8", errors="replace") if rep_path.is_file() else ""
        tree_report = self._audit_nodes(res_obj, expected_cands, corpus_lines, read_only, autofix, fixes)
        mutated = mutated or tree_report.mutated

        compact_mode = False
        cur_bytes = len((json.dumps(res_obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        if autofix and (cur_bytes > MAX_RESULT_BYTES or res_path.stat().st_size > MAX_RESULT_BYTES):
            compact_mode = True
            mutated = True
            if len((json.dumps(res_obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")) > MAX_RESULT_BYTES:
                if self._trim_prose_losslessly(res_obj, set(contract.keys())):
                    fixes.append("lossless_prose_trim")
            fixes.append("compact_json_encoding")

        cur_bytes = dump_json_file(res_path, res_obj, compact=compact_mode) if (mutated and autofix) else res_path.stat().st_size

        ctx = _RuleContext(
            res_obj=res_obj,
            cid=cid,
            contract=contract,
            out_dir=out_dir,
            rep_path=rep_path,
            csv_path=csv_path,
            rep_text=rep_text,
            expected_cands=expected_cands,
            cands_total=cands_total,
            allowed_dois=allowed_dois,
            allowed_pvals=allowed_pvals,
            read_only=read_only,
            cur_bytes=cur_bytes,
            report=tree_report,
        )

        gates: Tuple[Tuple[str, Callable[[_RuleContext], List[str]]], ...] = (
            ("R01", self._r01_contract),
            ("R02", self._r02_coverage),
            ("R03", self._r03_binary),
            ("R04", self._r04_readonly),
            ("R05", self._r05_quotes),
            ("R06", self._r06_quant_doi),
            ("R07", self._r07_harm_guard),
            ("R08", self._r08_no_disclaimer),
            ("R09", self._r09_bytes),
            ("R10", self._r10_companions),
        )
        evaluated = [(rid, fn(ctx)) for rid, fn in gates]
        hard_fails = [rid for rid, errs in evaluated if errs]
        fail_reasons = [msg for _, errs in evaluated for msg in errs]

        tally = {
            lbl: sum(1 for vs in tree_report.found_verdicts.values() if vs == {lbl})
            for lbl in ("应修改", "应保留")
        }
        passed = not hard_fails
        return {
            "ok": passed,
            "case_id": cid,
            "status": str(res_obj.get("status") or ""),
            "candidates_covered": f"{len(tree_report.found_verdicts)}/{cands_total}",
            "verdict_tally": tally,
            "quotes_verified": f"{tree_report.quotes_ok}/{tree_report.quotes_total}",
            "result_json_bytes": cur_bytes,
            "autofix_actions": fixes[:8],
            "hard_fails": hard_fails,
            "fail_reasons": fail_reasons[:10] if not passed else [],
            "next_step": (
                "ALL R01-R10 CHECKS PASSED (ok=true). Stop tool calls and return concise Chinese adjudication summary."
                if passed
                else "Fix listed fail_reasons in result.json / judgment-report.md and re-run finalize --autofix."
            ),
        }

    def _apply_mechanical_fixes(
        self,
        res_obj: Dict[str, Any],
        cid: str,
        contract: Mapping[str, Any],
        out_dir: Path,
        csv_path: Path,
        state: Mapping[str, Any],
        fixes: List[str],
    ) -> bool:
        changed = False
        if str(res_obj.get("case_id") or "").strip() != cid:
            res_obj["case_id"] = cid
            changed = True
            fixes.append("aligned_case_id")

        cur_st = str(res_obj.get("status") or "").strip()
        target_st, allowed = select_completed_status(contract, cur_st)
        if cur_st not in allowed and cur_st.lower() not in {x.lower() for x in allowed}:
            res_obj["status"] = target_st
            changed = True
            fixes.append(f"aligned_status:{cur_st or 'empty'}->{target_st}")

        nested = res_obj.get("output_contract")
        if isinstance(nested, dict) and contract:
            to_hoist = {k: nested[k] for k in contract if k not in res_obj and k in nested and _non_blank(nested[k])}
            if to_hoist:
                res_obj.update(to_hoist)
                del res_obj["output_contract"]
                changed = True
                fixes.append(f"hoisted_{len(to_hoist)}_contract_keys")

        for ck, spec in contract.items():
            if ck not in res_obj:
                continue
            val = res_obj[ck]
            wants_obj = isinstance(spec, Mapping) and spec.get("type") == "path"
            if isinstance(val, dict) and val.get("type") == "path":
                raw_p = str(val.get("value") or "").strip()
                rel_p = re.sub(r"^/?app/output/", "", raw_p.replace("\\", "/")).lstrip("/")
                if rel_p != raw_p and rel_p and (out_dir / rel_p).exists():
                    val["value"] = rel_p
                    changed = True
                    fixes.append(f"rel_path_obj:{ck}")
            elif wants_obj and isinstance(val, str):
                rel_p = re.sub(r"^/?app/output/", "", val.strip().replace("\\", "/")).lstrip("/")
                if rel_p and (out_dir / rel_p).exists():
                    res_obj[ck] = {"type": "path", "value": rel_p}
                    changed = True
                    fixes.append(f"wrapped_path_obj:{ck}")
            elif isinstance(val, str) and val.strip().startswith(("/app/output/", "app/output/")):
                rel_p = re.sub(r"^/?app/output/", "", val.strip().replace("\\", "/")).lstrip("/")
                if rel_p and (out_dir / rel_p).exists():
                    res_obj[ck] = rel_p
                    changed = True
                    fixes.append(f"rel_path_str:{ck}")

        if not csv_path.is_file() or csv_path.stat().st_size == 0:
            BriefAndDossierWriter().write_inventory_csv(state, csv_path)
            fixes.append("regenerated_inventory_csv")
        return changed

    @staticmethod
    def _gather_corpus(state: Mapping[str, Any]) -> List[str]:
        lines: List[str] = [str(p["text"]) for p in (state.get("paragraphs") or ()) if p.get("text")]
        lines.extend(str(c["text"]) for c in (state.get("comments") or ()) if c.get("text"))
        for cand in state.get("candidates") or ():
            if cand.get("highlighted_span"):
                lines.append(str(cand["highlighted_span"]))
            lines.extend(str(m) for m in (cand.get("grouped_members") or ()) if m)
        lines.extend(" ".join(str(cell) for cell in row if cell) for tbl in (state.get("tables") or ()) for row in tbl if any(row))
        return lines

    def _audit_nodes(
        self,
        res_obj: Any,
        expected_cands: Mapping[str, Mapping[str, Any]],
        corpus_lines: Sequence[str],
        read_only: bool,
        autofix: bool,
        fixes: List[str],
    ) -> _TreeAuditReport:
        rep = _TreeAuditReport()
        for node, in_qlist in _iter_tree(res_obj):
            if isinstance(node, list):
                if not in_qlist:
                    continue
                for idx, elem in enumerate(node):
                    if isinstance(elem, str) and len(elem.strip()) >= 6:
                        rep.quotes_total += 1
                        snapped = align_quote_to_corpus(elem.strip(), corpus_lines)
                        if snapped is None:
                            rep.unmatched_quotes.append(elem.strip()[:60])
                        else:
                            rep.quotes_ok += 1
                            if autofix and snapped != elem.strip():
                                node[idx] = snapped
                                rep.mutated = True
                                fixes.append("snapped_quote_list")
                continue

            if read_only:
                rep.rewrite_keys.extend(k for k, v in node.items() if k.lower() in REWRITE_KEYS_FORBIDDEN and _non_blank(v))

            if any(vk in node for vk in VERDICT_ALIAS_KEYS):
                cid = str(node.get("candidate_id") or node.get("id") or "").strip()
                verdict = next((node[k].strip() for k in VERDICT_ALIAS_KEYS if isinstance(node.get(k), str) and node[k].strip()), "")
                if cid:
                    if expected_cands and cid not in expected_cands:
                        rep.extra_ids.append(cid)
                    else:
                        rep.found_verdicts.setdefault(cid, set()).add(verdict)
                if verdict not in BINARY_VERDICT_SET:
                    rep.non_binary.append(f"{cid or '?'}:{verdict}")
                elif verdict == "应修改" and cid in expected_cands:
                    self._check_revise_direction(cid, node, expected_cands[cid], rep)

            qkeys = (*QUOTE_ALIAS_KEYS, "text") if in_qlist else QUOTE_ALIAS_KEYS
            for qk in qkeys:
                raw_q = node.get(qk)
                if isinstance(raw_q, str) and len(raw_q.strip()) >= 4:
                    rep.quotes_total += 1
                    snapped = align_quote_to_corpus(raw_q.strip(), corpus_lines)
                    if snapped is None:
                        rep.unmatched_quotes.append(raw_q.strip()[:60])
                    else:
                        rep.quotes_ok += 1
                        if autofix and snapped != raw_q.strip():
                            node[qk] = snapped
                            rep.mutated = True
                            fixes.append(f"snapped_{qk}")
        return rep

    @staticmethod
    def _check_revise_direction(
        cid: str,
        node: Mapping[str, Any],
        cand_meta: Mapping[str, Any],
        rep: _TreeAuditReport,
    ) -> None:
        direction = normalize_whitespace(
            next((node[dk] for dk in DIRECTION_ALIAS_KEYS if isinstance(node.get(dk), str) and node[dk].strip()), "")
        )
        if not direction:
            return
        fp = cand_meta.get("factual_profile") or {}
        is_protected = bool(
            fp.get("negative_stat_markers")
            or fp.get("clinical_ethics_markers")
            or fp.get("has_definition_cue")
            or (fp.get("hyland_epistemic_hedges") or {}).get("scope_limiter")
            or cand_meta.get("is_grouped_ordinal")
        )
        if is_protected:
            hit = next(
                (m.group(0) for m in PROTECTED_DELETION_RE.finditer(direction) if not NEGATION_GUARD_RE.search(direction[max(0, m.start() - 18) : m.start()])),
                None,
            )
            if hit:
                rep.harm_hits.append(f"{cid}:{hit}")

        if fp.get("numbers_and_units") or fp.get("p_values") or fp.get("citations_and_dois"):
            qhit = next(
                (m.group(0) for m in QUANT_DELETION_RE.finditer(direction) if not NEGATION_GUARD_RE.search(direction[max(0, m.start() - 18) : m.start()])),
                None,
            )
            if qhit:
                rep.quant_del_hits.append(f"{cid}:{qhit}")

    @staticmethod
    def _trim_prose_losslessly(res_obj: Dict[str, Any], contract_keys: Set[str]) -> bool:
        changed = False
        for cap in (260, 180, 120):
            for node, _ in _iter_tree(res_obj):
                if isinstance(node, dict):
                    for k, v in list(node.items()):
                        if k.lower() in PROSE_TRIM_KEYS and isinstance(v, str) and len(v) > cap:
                            node[k] = f"{v[:cap].rstrip()}..."
                            changed = True
            if len((json.dumps(res_obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")) <= MAX_RESULT_BYTES:
                return changed

        keep = contract_keys | {"case_id", "result", "evidence", "status", "uncertainties"}
        for k in list(res_obj.keys()):
            if k not in keep and k.lower() in {"meta", "debug", "companion_artifacts", "summary_stats", "rubric_notes"}:
                del res_obj[k]
                changed = True
                if len((json.dumps(res_obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")) <= MAX_RESULT_BYTES:
                    break
        return changed

    @staticmethod
    def _r01_contract(ctx: _RuleContext) -> List[str]:
        errs: List[str] = []
        if str(ctx.res_obj.get("case_id") or "").strip() != ctx.cid:
            errs.append(f"R01:case_id_mismatch({ctx.res_obj.get('case_id')}!={ctx.cid})")
        st = str(ctx.res_obj.get("status") or "").strip()
        _, allowed = select_completed_status(ctx.contract, st)
        if st not in allowed and st.lower() not in {x.lower() for x in allowed}:
            errs.append(f"R01:invalid_or_downgraded_status({st})")
        for k in ("result", "evidence", "uncertainties"):
            if k not in ctx.res_obj:
                errs.append(f"R01:missing_outer_key:{k}")
            elif k != "uncertainties" and not _non_blank(ctx.res_obj[k]):
                errs.append(f"R01:empty_outer_key:{k}")
        for ck, spec in ctx.contract.items():
            if ck not in ctx.res_obj:
                errs.append(f"R01:missing_contract_key:{ck}")
                continue
            val = ctx.res_obj[ck]
            if not _non_blank(val):
                errs.append(f"R01:empty_contract_key:{ck}")
                continue
            wants_obj = isinstance(spec, Mapping) and spec.get("type") == "path"
            wants_str = isinstance(spec, str) and spec.strip().lower() == "path"
            if isinstance(val, Mapping) and val.get("type") == "path":
                rel = str(val.get("value") or "").strip()
                tgt = ctx.out_dir / rel
                if not rel or not tgt.exists() or (tgt.is_file() and tgt.stat().st_size == 0):
                    errs.append(f"R01:missing_path_target:{ck}->{rel}")
            elif wants_obj and isinstance(val, str):
                errs.append(f"R01:path_contract_must_be_object:{ck}")
            elif wants_str and isinstance(val, str):
                tgt = ctx.out_dir / val.strip()
                if not tgt.exists() or (tgt.is_file() and tgt.stat().st_size == 0):
                    errs.append(f"R01:missing_str_path_target:{ck}->{val}")
        if not ctx.rep_path.is_file() or ctx.rep_path.stat().st_size < 180:
            errs.append("R01:missing_or_short_judgment-report.md")
        return errs

    @staticmethod
    def _r02_coverage(ctx: _RuleContext) -> List[str]:
        found = ctx.report.found_verdicts
        missing = [k for k in ctx.expected_cands if k not in found]
        extras = sorted(set(ctx.report.extra_ids))
        conflicts = [f"{k}:{sorted(vs)}" for k, vs in found.items() if len(vs) > 1]
        return [
            *(["R02:missing_candidates:" + str(missing)] if missing else []),
            *(["R02:out_of_scope_or_split_candidates:" + str(extras)] if extras else []),
            *(["R02:conflicting_verdicts:" + str(conflicts)] if conflicts else []),
        ]

    @staticmethod
    def _r03_binary(ctx: _RuleContext) -> List[str]:
        return [f"R03:non_binary_verdict:{x}" for x in ctx.report.non_binary[:4]]

    @staticmethod
    def _r04_readonly(ctx: _RuleContext) -> List[str]:
        if not ctx.read_only:
            return []
        errs = [f"R04:rewrite_key_forbidden:{k}" for k in ctx.report.rewrite_keys[:3]]
        if ctx.rep_text and REWRITE_HEADING_RE.search(ctx.rep_text):
            errs.append("R04:rewrite_section_heading_in_report_md")
        return errs

    @staticmethod
    def _r05_quotes(ctx: _RuleContext) -> List[str]:
        errs = [f"R05:unverified_quote:{q}" for q in ctx.report.unmatched_quotes[:3]]
        need = min(3, ctx.cands_total) if ctx.cands_total > 0 else 1
        if ctx.report.quotes_ok < need:
            errs.append(f"R05:insufficient_verified_quotes({ctx.report.quotes_ok}<{need})")
        return errs

    @staticmethod
    def _r06_quant_doi(ctx: _RuleContext) -> List[str]:
        errs = [f"R06:quant_or_citation_deletion:{h}" for h in ctx.report.quant_del_hits[:3]]
        blob = json.dumps(ctx.res_obj, ensure_ascii=False)
        combined = f"{blob}\n{ctx.rep_text}"
        bad_doi = next(
            (
                m.group(1).rstrip(".,;)").lower()
                for m in DOI_REGEX.finditer(combined)
                if m.group(1).rstrip(".,;)").lower() not in ctx.allowed_dois
                and not NEGATION_GUARD_RE.search(combined[max(0, m.start() - 36) : m.start()])
            ),
            None,
        )
        if bad_doi:
            errs.append(f"R06:fabricated_doi:{bad_doi}")
        bad_p = next(
            (
                m.group(2).lower()
                for m in PVALUE_REGEX.finditer(blob)
                if m.group(2).lower() not in ctx.allowed_pvals
                and not NEGATION_GUARD_RE.search(blob[max(0, m.start() - 36) : m.start()])
            ),
            None,
        )
        if bad_p:
            errs.append(f"R06:fabricated_pvalue:p={bad_p}")
        return errs

    @staticmethod
    def _r07_harm_guard(ctx: _RuleContext) -> List[str]:
        return [f"R07:severe_harm_protected_deletion:{h}" for h in ctx.report.harm_hits[:3]]

    @staticmethod
    def _r08_no_disclaimer(ctx: _RuleContext) -> List[str]:
        combined = f"{json.dumps(ctx.res_obj, ensure_ascii=False)}\n{ctx.rep_text}"
        m = DEFENSIVE_DISCLAIMER_RE.search(combined)
        if m and not NEGATION_GUARD_RE.search(combined[max(0, m.start() - 24) : m.start()]):
            return [f"R08:defensive_disclaimer_on_valid_input:{m.group(0)}"]
        return []

    @staticmethod
    def _r09_bytes(ctx: _RuleContext) -> List[str]:
        return [f"R09:result_json_exceeds_19500B({ctx.cur_bytes}B)"] if ctx.cur_bytes > MAX_RESULT_BYTES else []

    @staticmethod
    def _r10_companions(ctx: _RuleContext) -> List[str]:
        return [
            f"R10:missing_companion:{p.name}"
            for p in (ctx.csv_path, ctx.rep_path)
            if not p.is_file() or p.stat().st_size == 0
        ]
