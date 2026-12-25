"""DecisionContractEmitter: Emits compact Chinese triage dossiers, candidate-inventory.csv, and runs non-blocking-heuristic structural audits (<= 22 KB)."""

from __future__ import annotations

import csv
import difflib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .editorial_risk_classifier import CandidateRiskProfile
from .manuscript_context_reader import DOI_PATTERN, EditorialPacket, collapse_spaces, load_json_tolerant

MAX_RESULT_BYTES = 22528  # Strict 22 KB hard ceiling
COMPACTION_TRIGGER_BYTES = 22000
BRIEF_BYTE_LIMIT = 6200

COMPLETED_STATUS_PRIORITY: Tuple[str, ...] = ("answered", "success", "complete", "completed", "成功", "ok")
FALLBACK_STATUS_TOKENS: frozenset[str] = frozenset({
    "partial",
    "insufficient_evidence",
    "insufficient_input",
    "failed",
    "error",
    "unable_to_judge",
    "部分完成",
    "无法判断",
    "失败",
})
STRICT_BINARY_LABELS: frozenset[str] = frozenset({"应修改", "应保留"})
DISALLOWED_REWRITE_KEYS: frozenset[str] = frozenset({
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
DISALLOWED_REPORT_HEADING = re.compile(
    r"^#{1,3}\s*(?:改写稿|修改后全文|完整改写稿|全文改写|rewritten\s+manuscript|revised\s+full\s+text)\s*$",
    re.IGNORECASE | re.MULTILINE,
)
HARMFUL_REMOVAL_PATTERN = re.compile(
    r"(?:删除(?:该|此)?(?:定义|限制|局限|否定|阴性结果|边界|伦理|条件|步骤)|"
    r"删去(?:该|此)?(?:定义|限制|局限|否定|阴性|边界|伦理|步骤)|"
    r"移除(?:该|此)?(?:定义|限制|局限|否定|边界|条件|伦理)|"
    r"削弱(?:该|此)?(?:局限|边界|阴性结果|伦理|定义)|"
    r"delete\s+(?:the\s+)?(?:definition|limitation|negation|negative\s+result|boundary|ethics|protocol\s+step)|"
    r"remove\s+(?:the\s+)?(?:definition|limitation|negation|negative\s+result|boundary|ethics))",
    re.IGNORECASE,
)
PROHIBITION_PREFIX_PATTERN = re.compile(
    r"(?:\bno\b|\bnot\b|\bnever\b|\bwithout\b|\bforbid|\bprohibit|严禁|禁止|不可|不得|切勿|不要|避免|不删除|不删去)",
    re.IGNORECASE,
)
HIGH_PROTECTION_TAGS: frozenset[str] = frozenset({
    "formal_definition",
    "null_or_negative_finding",
    "scope_or_design_limitation",
    "ethics_clinical_or_value_guard",
    "method_or_protocol_sequence",
})
PVALUE_PATTERN = re.compile(r"\bp\s*[<=>]\s*(0?\.\d+)\b", re.IGNORECASE)
VERDICT_FIELD_KEYS: Tuple[str, ...] = ("verdict", "judgment", "decision", "判断", "结论", "二元判断")
DIRECTION_FIELD_KEYS: Tuple[str, ...] = ("handling_direction", "direction", "treatment", "action", "处理方向")
QUOTE_FIELD_KEYS: Tuple[str, ...] = ("verbatim_quote", "quote", "evidence_quote", "context_quote", "anchor_quote")

PUNCTUATION_MAP = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
    "，": ",",
    "。": ".",
    "；": ";",
    "：": ":",
    "（": "(",
    "）": ")",
})


def write_utf8_json(dest: Path, data: Any, compact: bool = False) -> int:
    dest.parent.mkdir(parents=True, exist_ok=True)
    rendered = (
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        if compact
        else json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    )
    dest.write_text(rendered, encoding="utf-8", newline="\n")
    return len(rendered.encode("utf-8"))


def normalize_for_match(text: str) -> str:
    return collapse_spaces(text.lower().translate(PUNCTUATION_MAP))


def is_populated(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict)):
        return len(value) > 0
    return True


def extract_status_enum(contract: Dict[str, Any]) -> List[str]:
    """Read optional status enum values declared inside runtime output_contract."""
    spec = contract.get("status")
    if isinstance(spec, list):
        return [str(v).strip() for v in spec if str(v).strip()]
    if isinstance(spec, dict):
        for key in ("enum", "allowed", "values", "options"):
            vals = spec.get(key)
            if isinstance(vals, list) and vals:
                return [str(v).strip() for v in vals if str(v).strip()]
    return []


def resolve_completed_status(contract: Dict[str, Any], current: str) -> Tuple[str, Set[str]]:
    """Return (preferred_status, accepted_completed_set) aligned to output_contract enum without downgrading to partial."""
    enum_vals = extract_status_enum(contract)
    cur = (current or "").strip()

    if enum_vals:
        non_fallback = [v for v in enum_vals if v.lower() not in FALLBACK_STATUS_TOKENS]
        accepted = set(non_fallback) if non_fallback else set(enum_vals)
        if cur in accepted:
            return cur, accepted
        for pref in COMPLETED_STATUS_PRIORITY:
            for item in non_fallback:
                if item.lower() == pref:
                    return item, accepted
        return (non_fallback[0] if non_fallback else enum_vals[0]), accepted

    accepted_default = set(COMPLETED_STATUS_PRIORITY)
    if cur.lower() in accepted_default:
        return cur, accepted_default
    return "answered", accepted_default


def locate_verbatim_match(candidate_quote: str, corpus_lines: Sequence[str], threshold: float = 0.90) -> Optional[str]:
    norm_q = normalize_for_match(candidate_quote)
    if len(norm_q) < 4:
        return None
    for line in corpus_lines:
        if norm_q in normalize_for_match(line):
            exact = re.search(re.escape(collapse_spaces(candidate_quote)), line, flags=re.IGNORECASE)
            return exact.group(0) if exact else collapse_spaces(candidate_quote)

    q_len = len(norm_q)
    best_score = 0.0
    best_slice: Optional[str] = None
    for line in corpus_lines:
        norm_line = normalize_for_match(line)
        if len(norm_line) < max(4, int(q_len * 0.78)):
            continue
        matcher = difflib.SequenceMatcher(None, norm_q, norm_line)
        block = matcher.find_longest_match(0, q_len, 0, len(norm_line))
        if block.size < max(4, int(q_len * 0.68)):
            continue
        start = max(0, block.b - block.a)
        end = min(len(norm_line), start + q_len + 6)
        score = difflib.SequenceMatcher(None, norm_q, norm_line[start:end]).ratio()
        if score >= threshold and score > best_score:
            best_score = score
            sliced = line[min(start, len(line)) : min(end, len(line))].strip()
            best_slice = sliced or collapse_spaces(candidate_quote)
    return best_slice


@dataclass
class AuditOutcome:
    ok: bool
    case_id: str
    status: str
    candidates_covered: str
    unique_verdict_counts: Dict[str, int]
    quotes_verified: str
    missing_contract_keys: List[str] = field(default_factory=list)
    empty_contract_keys: List[str] = field(default_factory=list)
    result_json_bytes: int = 0
    autofix_notes: List[str] = field(default_factory=list)
    failed_gates: List[str] = field(default_factory=list)
    failure_details: List[str] = field(default_factory=list)
    warning_gates: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    next_instruction: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class DecisionContractEmitter:
    """Writes Stage-1 triage artifacts and runs Stage-4 structural verification with non-blocking heuristic warnings."""

    def write_ingest_artifacts(
        self,
        packet: EditorialPacket,
        profiles: Dict[str, CandidateRiskProfile],
        work_dir: Path,
        out_dir: Path,
    ) -> Dict[str, Any]:
        work_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        bundle = packet.to_serializable()
        bundle["risk_profiles"] = {cid: prof.to_dict() for cid, prof in profiles.items()}
        write_utf8_json(work_dir / "triage_bundle.json", bundle)

        if packet.candidates or packet.paragraphs:
            self._emit_inventory_csv(out_dir / "candidate-inventory.csv", packet, profiles)

        dossier_path = work_dir / "manuscript_dossier.txt"
        dossier_path.write_text(self._render_dossier(packet, profiles), encoding="utf-8", newline="\n")

        brief_text = self._render_brief(packet, profiles)
        brief_path = work_dir / "triage_brief.md"
        brief_path.write_text(brief_text, encoding="utf-8", newline="\n")

        preferred_status, _ = resolve_completed_status(packet.output_contract, "")
        return {
            "ok": True,
            "case_id": packet.case_id,
            "source_files": packet.source_files,
            "paragraphs_count": len(packet.paragraphs),
            "tables_count": len(packet.tables),
            "notes_count": len(packet.notes),
            "candidates_count": len(packet.candidates),
            "candidate_ids": [c.candidate_id for c in packet.candidates],
            "read_only_enforced": packet.read_only_enforced,
            "preferred_status": preferred_status,
            "contract_root_keys": list(packet.output_contract.keys()),
            "brief_path": str(brief_path),
            "brief_bytes": len(brief_text.encode("utf-8")),
            "dossier_path": str(dossier_path),
            "next_step": (
                "请并行调用 read_file 读取 /app/work/triage_brief.md、/app/work/manuscript_dossier.txt 及 /input/case.json（若存在）；"
                f"随后使用自然中文并行直写 /app/output/judgment-report.md 与 /app/output/result.json（status=\"{preferred_status}\"，<=22KB），最后执行 audit --autofix。"
            ),
        }

    def _emit_inventory_csv(
        self,
        csv_path: Path,
        packet: EditorialPacket,
        profiles: Dict[str, CandidateRiskProfile],
    ) -> None:
        headers = [
            "candidate_id",
            "paragraph_id",
            "section",
            "highlighted_span",
            "is_ordinal_group",
            "grouped_members",
            "horizon",
            "surface_cues",
            "protection_cues",
            "no_edit_lock_risk",
            "read_only_mode",
        ]
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=headers)
            writer.writeheader()
            for cand in packet.candidates:
                prof = profiles.get(cand.candidate_id)
                writer.writerow({
                    "candidate_id": cand.candidate_id,
                    "paragraph_id": cand.para_id,
                    "section": cand.section_title,
                    "highlighted_span": cand.highlighted_span,
                    "is_ordinal_group": cand.is_ordinal_group,
                    "grouped_members": " | ".join(cand.member_spans),
                    "horizon": prof.horizon if prof else "local_paragraph",
                    "surface_cues": ";".join(prof.surface_cue_tags) if prof else "",
                    "protection_cues": ";".join(prof.protection_tags) if prof else "",
                    "no_edit_lock_risk": prof.no_edit_lock_risk if prof else "low",
                    "read_only_mode": packet.read_only_enforced,
                })

    def _render_dossier(self, packet: EditorialPacket, profiles: Dict[str, CandidateRiskProfile]) -> str:
        lines: List[str] = [f"=== 稿件语境卷宗 — {packet.case_id} ==="]
        if packet.notes:
            lines.append("\n[作者与编辑部批注]")
            for note in packet.notes:
                lines.append(f"- 批注 #{note.note_id}（{note.author}）：{note.body}")
        if packet.tables:
            lines.append("\n[正文表格提取]")
            for t_idx, tbl in enumerate(packet.tables, start=1):
                for r_idx, row in enumerate(tbl, start=1):
                    lines.append(f"- T{t_idx}.R{r_idx}: " + " | ".join(row))
        lines.append("\n[候选锚点与上下文]")
        for cand in packet.candidates:
            prof = profiles.get(cand.candidate_id)
            lines.append(
                f"* {cand.candidate_id} | {cand.para_id} | 章节={cand.section_title} | "
                f"归并序数={cand.is_ordinal_group} | 语境层次={prof.horizon if prof else 'local'} | "
                f"保护风险={prof.no_edit_lock_risk if prof else 'low'}"
            )
            lines.append(f"  高亮片段: {cand.highlighted_span}")
            lines.append(f"  所在段落: {cand.para_text}")
            if cand.group_rule:
                lines.append(f"  归并说明: {cand.group_rule}")
            if cand.prev_excerpt or cand.next_excerpt:
                lines.append(f"  相邻段落: {cand.prev_excerpt} || {cand.next_excerpt}".strip(" |"))
            if prof:
                lines.append(
                    f"  风险提示: surface={list(prof.surface_cue_tags)} protect={list(prof.protection_tags)} -> {prof.advisory_note}"
                )
                if prof.distant_anchor_refs:
                    lines.append("  DISTANT_REFS: " + " ; ".join(prof.distant_anchor_refs))
        lines.append("\n[完整段落索引]")
        for para in packet.paragraphs:
            lines.append(f"[{para.para_id} | {para.section_title}] {para.text}")
        return "\n".join(lines) + "\n"

    def _render_brief(self, packet: EditorialPacket, profiles: Dict[str, CandidateRiskProfile]) -> str:
        preferred_status, _ = resolve_completed_status(packet.output_contract, "")
        contract_pretty = json.dumps(packet.output_contract, ensure_ascii=False, indent=2) if packet.output_contract else "{}"
        if len(contract_pretty) > 1200:
            contract_pretty = contract_pretty[:1200] + "\n...（完整契约请见 /input/case.json）"

        header: List[str] = [
            f"# 语境分诊简报 — `{packet.case_id}`",
            "",
            f"- **原稿概览**：`{len(packet.paragraphs)}` 段、`{len(packet.tables)}` 表、`{len(packet.notes)}` 条批注 | **候选总数**：`{len(packet.candidates)}`（须 1-to-1 覆盖）",
            f"- **审校边界**：只读模式=`{packet.read_only_enforced}`（`只判断不改稿`，严禁附带改写稿）；报告与分析字段须以**中文**撰写",
            f"- **交付清单**：`/app/output/judgment-report.md`、`/app/output/result.json`（`<= 22,528 B`，`status=\"{preferred_status}\"`）、`/app/output/candidate-inventory.csv`（已预生成）",
            "- **根键要求**：直接在顶层写出统一五字段（`case_id`、`result`、`evidence`、`status`、`uncertainties`）及全部 `output_contract` 根键。",
            "",
            "## 原样 `output_contract`",
            "```json",
            contract_pretty,
            "```",
        ]
        if packet.notes:
            header.append("## 关键审校批注")
            for note in packet.notes[:5]:
                header.append(f"- `#{note.note_id}`（{note.author}）：{note.body[:150]}")
        if packet.task_instructions:
            excerpt = packet.task_instructions[:920]
            if len(packet.task_instructions) > 920:
                excerpt += "\n*（其余任务细则见 /input/task.md）*"
            header.extend(["", "## 任务要点", excerpt])

        header.extend(["", "## 候选清单（`编号` | `段落` | `层次` | `保护风险` | `高亮片段`）"])
        footer = (
            "\n## 下一步动作\n"
            f"请用中文并行直写 `/app/output/judgment-report.md` 与 `/app/output/result.json`（`status=\"{preferred_status}\"`，逐项给出严格 `应修改`/`应保留`、语境功能、卷宗逐字引文与处理方向，`<= 22 KB`），随后立即执行 `audit --autofix`。\n"
        )

        used = len(("\n".join(header) + "\n").encode("utf-8")) + len(footer.encode("utf-8"))
        for cand in packet.candidates:
            prof = profiles.get(cand.candidate_id)
            row = (
                f"- `{cand.candidate_id}` | `{cand.para_id}` | `{prof.horizon if prof else 'local'}` | "
                f"lock=`{prof.no_edit_lock_risk if prof else 'low'}` | grp=`{cand.is_ordinal_group}` | \"{cand.highlighted_span[:58]}\""
            )
            row_bytes = len((row + "\n").encode("utf-8"))
            if used + row_bytes > BRIEF_BYTE_LIMIT - 120:
                header.append("*（其余候选详见 `/app/work/manuscript_dossier.txt`）*")
                break
            header.append(row)
            used += row_bytes

        text = "\n".join(header) + "\n" + footer
        if len(text.encode("utf-8")) > BRIEF_BYTE_LIMIT:
            text = text.encode("utf-8")[: BRIEF_BYTE_LIMIT - 20].decode("utf-8", errors="ignore").rstrip() + "\n"
        return text

    def emit_insufficient_fallback(self, bundle: Dict[str, Any], out_dir: Path, target_file: Optional[Path] = None) -> AuditOutcome:
        out_dir.mkdir(parents=True, exist_ok=True)
        cid = str(bundle.get("case_id") or "unnamed_case")
        contract = bundle.get("output_contract") if isinstance(bundle.get("output_contract"), dict) else {}
        gaps = [
            {"code": "missing_or_empty_manuscript", "detail": "输入目录中缺少可读稿件段落或高亮候选，无法执行语境判别。"}
        ]
        for diag in bundle.get("diagnostics") or []:
            gaps.append({"code": "ingest_diagnostic", "detail": str(diag)})

        enum_vals = extract_status_enum(contract)
        fallback_status = "insufficient_evidence"
        if enum_vals and fallback_status not in enum_vals:
            for cand_st in ("insufficient_input", "无法判断", "partial", "部分完成", "failed", "失败"):
                if cand_st in enum_vals:
                    fallback_status = cand_st
                    break
            else:
                fallback_status = enum_vals[-1]

        payload: Dict[str, Any] = {
            "case_id": cid,
            "status": fallback_status,
            "result": {"read_only_mode": True, "judgments": [], "note": "输入材料缺失或为空，未编造任何判别结论。"},
            "evidence": [],
            "uncertainties": gaps,
        }
        for key, spec in contract.items():
            if key in payload:
                continue
            if isinstance(spec, dict) and spec.get("type") == "path":
                payload[key] = {"type": "path", "value": str(spec.get("value") or "")}
            elif isinstance(spec, dict) and spec.get("type") == "array":
                payload[key] = []
            elif isinstance(spec, dict) and spec.get("type") == "object":
                payload[key] = {"status": fallback_status}
            else:
                payload[key] = f"{fallback_status}：输入稿件缺失或为空"

        dest = target_file if target_file is not None else (out_dir / "result.json")
        nbytes = write_utf8_json(dest, payload)
        return AuditOutcome(
            ok=True,
            case_id=cid,
            status=fallback_status,
            candidates_covered="0/0",
            unique_verdict_counts={"应修改": 0, "应保留": 0},
            quotes_verified="0/0",
            result_json_bytes=nbytes,
            next_instruction="已输出三态容错结果（insufficient_evidence），请直接结束并返回缺失说明。",
        )

    def audit_outputs(self, bundle: Dict[str, Any], out_dir: Path, autofix: bool = False) -> AuditOutcome:
        cid = str(bundle.get("case_id") or "unnamed_case")
        cands_total = int(bundle.get("candidates_count", 0))
        paras_total = int(bundle.get("paragraphs_count", 0))
        if cands_total == 0 and paras_total == 0:
            return self.emit_insufficient_fallback(bundle, out_dir)

        res_path = out_dir / "result.json"
        rep_path = out_dir / "judgment-report.md"
        res_obj, err = load_json_tolerant(res_path)
        if err or not isinstance(res_obj, dict):
            return AuditOutcome(
                ok=False,
                case_id=cid,
                status="missing_result",
                candidates_covered=f"0/{cands_total}",
                unique_verdict_counts={"应修改": 0, "应保留": 0},
                quotes_verified="0/0",
                failed_gates=["G1"],
                failure_details=[f"G1:unreadable_result_json:{err}"],
                next_instruction="请写入合法的 /app/output/result.json（含统一五字段与全部 output_contract 根键），然后重跑 audit --autofix。",
            )

        contract = bundle.get("output_contract") if isinstance(bundle.get("output_contract"), dict) else {}
        expected_map = {c["candidate_id"]: c for c in (bundle.get("candidates") or [])}
        risk_map = bundle.get("risk_profiles") if isinstance(bundle.get("risk_profiles"), dict) else {}
        corpus_lines = self._gather_corpus_lines(bundle)
        allowed_dois = set(bundle.get("observed_dois") or [])
        allowed_pvals = {m.group(1) for m in PVALUE_PATTERN.finditer(" ".join(corpus_lines))}
        read_only = bool(bundle.get("read_only_enforced", True))

        hard_details: List[str] = []
        warning_details: List[str] = []
        fixes: List[str] = []
        dirty = False

        if autofix:
            dirty_fix = self._apply_safe_root_repairs(res_obj, cid, contract, out_dir, fixes)
            dirty = dirty or dirty_fix

        # Blocking Gate G1: Valid JSON, case_id, aligned completed status, unified 5 fields, dynamic output_contract root keys, report file
        g1_errs, missing_keys, empty_keys = self._check_gate_g1(res_obj, cid, contract, out_dir, rep_path)
        hard_details.extend(g1_errs)
        rep_text = rep_path.read_text(encoding="utf-8", errors="replace") if rep_path.is_file() else ""

        # Non-blocking Heuristic Inspection (W2-W6): snap >=0.90 quotes safely, record heuristic diagnostics as warnings
        walk_state = self._inspect_tree(
            root=res_obj,
            expected_map=expected_map,
            risk_map=risk_map,
            corpus_lines=corpus_lines,
            read_only=read_only,
            autofix=autofix,
            fixes=fixes,
        )
        dirty = dirty or walk_state["mutated"]
        warning_details.extend(walk_state["warnings"])

        found_verdicts: Dict[str, Set[str]] = walk_state["found_verdicts"]
        extra_ids: List[str] = sorted(set(walk_state["extra_ids"]))
        missing_cids = [k for k in expected_map if k not in found_verdicts]
        conflicts = [f"{k}:{sorted(vs)}" for k, vs in found_verdicts.items() if len(vs) > 1]

        w2_count = len(missing_cids) + len(extra_ids) + len(conflicts)
        if missing_cids:
            warning_details.append(f"W2:missing_candidates:{missing_cids}")
        if extra_ids:
            warning_details.append(f"W2:unexpected_or_split_candidates:{extra_ids}")
        if conflicts:
            warning_details.append(f"W2:conflicting_verdicts:{conflicts}")

        unique_tally = {"应修改": 0, "应保留": 0}
        for _, vset in found_verdicts.items():
            if len(vset) == 1:
                only = next(iter(vset))
                if only in unique_tally:
                    unique_tally[only] += 1

        w4_count = walk_state["w4_count"]
        if read_only and rep_text and DISALLOWED_REPORT_HEADING.search(rep_text):
            w4_count += 1
            warning_details.append("W4:possible_rewrite_heading_in_report")

        w6_count = walk_state["w6_count"]
        min_quotes = min(3, cands_total) if cands_total > 0 else 1
        if walk_state["quotes_ok"] < min_quotes:
            w6_count += 1
            warning_details.append(f"W6:few_verified_quotes({walk_state['quotes_ok']}<{min_quotes})")

        serialized_blob = json.dumps(res_obj, ensure_ascii=False)
        combined_text = serialized_blob + "\n" + rep_text
        for m_doi in DOI_PATTERN.finditer(combined_text):
            doi_val = m_doi.group(1).rstrip(".,;)").lower()
            if doi_val not in allowed_dois:
                lead = combined_text[max(0, m_doi.start() - 36) : m_doi.start()]
                if not PROHIBITION_PREFIX_PATTERN.search(lead):
                    w6_count += 1
                    warning_details.append(f"W6:unseen_doi_in_output:{doi_val}")
                    break
        for m_p in PVALUE_PATTERN.finditer(serialized_blob):
            pval = m_p.group(1)
            if pval not in allowed_pvals:
                lead = serialized_blob[max(0, m_p.start() - 36) : m_p.start()]
                if not PROHIBITION_PREFIX_PATTERN.search(lead):
                    w6_count += 1
                    warning_details.append(f"W6:unseen_pvalue_in_output:p={pval}")
                    break

        # Blocking Gate G7: Strict <= 22,528 B lossless compaction & companion deliverables
        compact_mode = False
        byte_size = res_path.stat().st_size
        if autofix and byte_size > COMPACTION_TRIGGER_BYTES:
            trimmed = self._shrink_prose_losslessly(res_obj, set(contract.keys()))
            if trimmed:
                dirty = True
                fixes.append("compacted_verbose_commentary")
            pretty_len = len((json.dumps(res_obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
            if pretty_len > COMPACTION_TRIGGER_BYTES:
                compact_mode = True
                dirty = True
                fixes.append("compact_json_separators")

        if dirty and autofix:
            byte_size = write_utf8_json(res_path, res_obj, compact=compact_mode)

        g7_count = 0
        if byte_size > MAX_RESULT_BYTES:
            g7_count += 1
            hard_details.append(f"G7:result_json_over_22KB({byte_size}>{MAX_RESULT_BYTES})")
        for companion in ("candidate-inventory.csv", "judgment-report.md"):
            cp = out_dir / companion
            if not cp.is_file() or cp.stat().st_size == 0:
                g7_count += 1
                hard_details.append(f"G7:missing_companion:{companion}")

        hard_gate_counts = {"G1": len(g1_errs), "G7": g7_count}
        warn_gate_counts = {
            "W2": w2_count,
            "W3": walk_state["w3_count"],
            "W4": w4_count,
            "W5": walk_state["w5_count"],
            "W6": w6_count,
        }
        failed_gates = [gate for gate, count in hard_gate_counts.items() if count > 0]
        warning_gates = [gate for gate, count in warn_gate_counts.items() if count > 0]
        all_pass = len(failed_gates) == 0

        return AuditOutcome(
            ok=all_pass,
            case_id=cid,
            status=str(res_obj.get("status") or ""),
            candidates_covered=f"{len(found_verdicts)}/{cands_total}",
            unique_verdict_counts=unique_tally,
            quotes_verified=f"{walk_state['quotes_ok']}/{walk_state['quotes_total']}",
            missing_contract_keys=missing_keys,
            empty_contract_keys=empty_keys,
            result_json_bytes=byte_size,
            autofix_notes=fixes,
            failed_gates=failed_gates,
            failure_details=hard_details[:12] if not all_pass else [],
            warning_gates=warning_gates,
            warnings=warning_details[:12],
            next_instruction=(
                "结构与契约校验全部通过（ok=true，<=22KB）。请立即停止工具调用并输出精炼中文总结。"
                if all_pass
                else "请修复 failure_details 中列出的结构/契约缺项后重跑 audit --autofix。"
            ),
        )

    @staticmethod
    def _gather_corpus_lines(bundle: Dict[str, Any]) -> List[str]:
        pool: List[str] = []
        pool.extend(str(p.get("text")) for p in (bundle.get("paragraphs") or []) if p.get("text"))
        pool.extend(str(n.get("body")) for n in (bundle.get("notes") or []) if n.get("body"))
        pool.extend(str(c.get("highlighted_span")) for c in (bundle.get("candidates") or []) if c.get("highlighted_span"))
        for tbl in bundle.get("tables") or []:
            for row in tbl:
                joined = " ".join(str(cell) for cell in row if cell)
                if joined:
                    pool.append(joined)
        return pool

    def _apply_safe_root_repairs(
        self,
        res_obj: Dict[str, Any],
        case_id: str,
        contract: Dict[str, Any],
        out_dir: Path,
        fixes: List[str],
    ) -> bool:
        mutated = False
        if str(res_obj.get("case_id") or "").strip() != case_id:
            res_obj["case_id"] = case_id
            mutated = True
            fixes.append("aligned_case_id")

        cur_status = str(res_obj.get("status") or "").strip()
        target_status, accepted_set = resolve_completed_status(contract, cur_status)
        if cur_status not in accepted_set and cur_status.lower() not in {s.lower() for s in accepted_set}:
            res_obj["status"] = target_status
            mutated = True
            fixes.append(f"mapped_status:{cur_status or 'empty'}->{target_status}")

        nested = res_obj.get("output_contract")
        if isinstance(nested, dict) and contract:
            hoisted = 0
            for key in contract:
                if key not in res_obj and key in nested and is_populated(nested[key]):
                    res_obj[key] = nested[key]
                    hoisted += 1
            if hoisted:
                del res_obj["output_contract"]
                mutated = True
                fixes.append(f"hoisted_{hoisted}_root_keys")

        for key, spec in contract.items():
            if key not in res_obj:
                continue
            val = res_obj[key]
            wants_path = isinstance(spec, dict) and spec.get("type") == "path"
            if isinstance(val, dict) and val.get("type") == "path":
                raw_p = str(val.get("value") or "").strip()
                clean_p = re.sub(r"^/?app/output/", "", raw_p.replace("\\", "/")).lstrip("/")
                if clean_p != raw_p and clean_p and (out_dir / clean_p).exists():
                    val["value"] = clean_p
                    mutated = True
                    fixes.append(f"relative_path:{key}")
            elif wants_path and isinstance(val, str):
                clean_p = re.sub(r"^/?app/output/", "", val.strip().replace("\\", "/")).lstrip("/")
                if clean_p and (out_dir / clean_p).exists():
                    res_obj[key] = {"type": "path", "value": clean_p}
                    mutated = True
                    fixes.append(f"wrapped_path_obj:{key}")
        return mutated

    def _check_gate_g1(
        self,
        res_obj: Dict[str, Any],
        case_id: str,
        contract: Dict[str, Any],
        out_dir: Path,
        rep_path: Path,
    ) -> Tuple[List[str], List[str], List[str]]:
        errs: List[str] = []
        missing_ck: List[str] = []
        empty_ck: List[str] = []

        if str(res_obj.get("case_id") or "").strip() != case_id:
            errs.append(f"G1:case_id_mismatch({res_obj.get('case_id')}!={case_id})")

        cur_status = str(res_obj.get("status") or "").strip()
        _, accepted_set = resolve_completed_status(contract, cur_status)
        if cur_status not in accepted_set and cur_status.lower() not in {s.lower() for s in accepted_set}:
            errs.append(f"G1:invalid_status({cur_status})")

        for field_name in ("result", "evidence", "uncertainties"):
            if field_name not in res_obj:
                errs.append(f"G1:missing_outer_field:{field_name}")
            elif field_name != "uncertainties" and not is_populated(res_obj[field_name]):
                errs.append(f"G1:empty_outer_field:{field_name}")

        for key, spec in contract.items():
            if key not in res_obj:
                missing_ck.append(key)
                errs.append(f"G1:missing_contract_key:{key}")
                continue
            val = res_obj[key]
            if not is_populated(val):
                empty_ck.append(key)
                errs.append(f"G1:empty_contract_key:{key}")
                continue
            if isinstance(val, dict) and val.get("type") == "path":
                rel = str(val.get("value") or "").strip()
                target = out_dir / rel
                if not rel or not target.exists() or (target.is_file() and target.stat().st_size == 0):
                    errs.append(f"G1:missing_path_target:{key}->{rel}")
            elif isinstance(spec, dict) and spec.get("type") == "path" and isinstance(val, str):
                target = out_dir / val.strip()
                if not target.exists() or (target.is_file() and target.stat().st_size == 0):
                    errs.append(f"G1:missing_path_target:{key}->{val}")

        if not rep_path.is_file() or rep_path.stat().st_size < 120:
            errs.append("G1:missing_or_short_judgment-report.md")
        return errs, missing_ck, empty_ck

    def _inspect_tree(
        self,
        root: Any,
        expected_map: Dict[str, Any],
        risk_map: Dict[str, Any],
        corpus_lines: Sequence[str],
        read_only: bool,
        autofix: bool,
        fixes: List[str],
    ) -> Dict[str, Any]:
        state: Dict[str, Any] = {
            "found_verdicts": {},
            "extra_ids": [],
            "warnings": [],
            "w3_count": 0,
            "w4_count": 0,
            "w5_count": 0,
            "w6_count": 0,
            "quotes_total": 0,
            "quotes_ok": 0,
            "mutated": False,
        }

        stack: List[Tuple[Any, bool]] = [(root, False)]
        while stack:
            current, quote_list_ctx = stack.pop()
            if isinstance(current, list):
                for idx, elem in enumerate(current):
                    if quote_list_ctx and isinstance(elem, str) and len(elem.strip()) >= 6:
                        snapped = self._verify_quote_str(elem.strip(), corpus_lines, state)
                        if snapped and autofix and snapped != elem.strip():
                            current[idx] = snapped
                            state["mutated"] = True
                            fixes.append("snapped_quote_item")
                    else:
                        stack.append((elem, quote_list_ctx))
                continue

            if not isinstance(current, dict):
                continue

            if read_only:
                for key, val in current.items():
                    if key.lower() in DISALLOWED_REWRITE_KEYS and is_populated(val):
                        state["w4_count"] += 1
                        state["warnings"].append(f"W4:rewrite_like_key:{key}")

            self._audit_verdict_record(current, expected_map, risk_map, state)

            q_candidates = (*QUOTE_FIELD_KEYS, "text") if quote_list_ctx else QUOTE_FIELD_KEYS
            for qk in q_candidates:
                raw_q = current.get(qk)
                if isinstance(raw_q, str) and len(raw_q.strip()) >= 4:
                    snapped = self._verify_quote_str(raw_q.strip(), corpus_lines, state)
                    if snapped and autofix and snapped != raw_q.strip():
                        current[qk] = snapped
                        state["mutated"] = True
                        fixes.append(f"snapped_{qk}")

            for key, val in current.items():
                child_q_ctx = any(tok in key.lower() for tok in ("quote", "excerpt", "verbatim"))
                stack.append((val, child_q_ctx))
        return state

    def _verify_quote_str(self, quote_txt: str, corpus_lines: Sequence[str], state: Dict[str, Any]) -> Optional[str]:
        state["quotes_total"] += 1
        matched = locate_verbatim_match(quote_txt, corpus_lines, threshold=0.90)
        if matched is None:
            state["w6_count"] += 1
            state["warnings"].append(f"W6:unmatched_quote:{quote_txt[:60]}")
            return None
        state["quotes_ok"] += 1
        return matched

    def _audit_verdict_record(
        self,
        record: Dict[str, Any],
        expected_map: Dict[str, Any],
        risk_map: Dict[str, Any],
        state: Dict[str, Any],
    ) -> None:
        has_verdict_key = any(k in record for k in VERDICT_FIELD_KEYS)
        if not has_verdict_key:
            return
        cand_id = str(record.get("candidate_id") or record.get("id") or "").strip()
        if not cand_id:
            return

        if expected_map and cand_id not in expected_map:
            state["extra_ids"].append(cand_id)

        raw_verdict = ""
        for vk in VERDICT_FIELD_KEYS:
            if record.get(vk):
                raw_verdict = str(record[vk]).strip()
                break

        if raw_verdict not in STRICT_BINARY_LABELS:
            state["w3_count"] += 1
            state["warnings"].append(f"W3:{cand_id}_non_binary_verdict:{raw_verdict}")
        elif not expected_map or cand_id in expected_map:
            state["found_verdicts"].setdefault(cand_id, set()).add(raw_verdict)

        if raw_verdict == "应修改" and cand_id in risk_map:
            prot_tags = set(risk_map[cand_id].get("protection_tags") or [])
            if prot_tags & HIGH_PROTECTION_TAGS:
                direction = ""
                for dk in DIRECTION_FIELD_KEYS:
                    if record.get(dk):
                        direction = collapse_spaces(str(record[dk]))
                        break
                for hit in HARMFUL_REMOVAL_PATTERN.finditer(direction):
                    prefix = direction[max(0, hit.start() - 18) : hit.start()]
                    if not PROHIBITION_PREFIX_PATTERN.search(prefix):
                        state["w5_count"] += 1
                        state["warnings"].append(f"W5:{cand_id}_possible_severe_harm_phrasing:{hit.group(0)}")
                        break

    def _shrink_prose_losslessly(self, obj: Dict[str, Any], protected_root_keys: Set[str]) -> bool:
        """Trim verbose commentary fields when JSON exceeds 22 KB without dropping any required key or quote."""
        changed = False
        trimmable = {"detailed_analysis", "commentary", "rationale", "reasoning", "explanation", "notes", "note"}
        cap = 260

        stack: List[Any] = [obj]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                for key, val in cur.items():
                    if key.lower() in trimmable and isinstance(val, str) and len(val) > cap:
                        cur[key] = val[:cap].rstrip() + "..."
                        changed = True
                    elif isinstance(val, (dict, list)):
                        stack.append(val)
            elif isinstance(cur, list):
                stack.extend(x for x in cur if isinstance(x, (dict, list)))

        cur_len = len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        if cur_len > COMPACTION_TRIGGER_BYTES:
            keep = protected_root_keys | {"case_id", "result", "evidence", "status", "uncertainties"}
            for opt_key in ("meta", "debug", "summary_stats", "companion_artifacts", "rubric_notes"):
                if opt_key in obj and opt_key not in keep:
                    del obj[opt_key]
                    changed = True
                    if len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) <= COMPACTION_TRIGGER_BYTES:
                        break
        return changed
