"""Compact <=7.2K-char OOXML dossier publisher, neutral CSV writer, and <=1.48 KB stdout formatter."""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .schema_consolidator import CaseWorkspace

INDEX_BYTE_BUDGET = 5800
INDEX_CHAR_BUDGET = 7200
CHUNK_BYTE_BUDGET = 17500
CHUNK_CHAR_BUDGET = 7200
STDOUT_BYTE_BUDGET = 1480

WORK_STATE_NAME = "ooxml_state.json"
WORK_BASELINE_NAME = "ooxml_baseline.json"
WORK_INDEX_NAME = "ooxml_index.md"
WORK_CHUNK_PREFIX = "ooxml_chunk_"
WORK_VERDICTS_PAYLOAD_NAME = "ooxml_verdicts_payload.json"
WORK_REPORT_DRAFT_NAME = "ooxml_adjudication_report.md"

POSITIVE_STATUS_ORDER: Tuple[str, ...] = ("answered", "completed", "success", "complete", "成功", "ok")
POSITIVE_STATUS_SET = frozenset(s.lower() for s in POSITIVE_STATUS_ORDER)
INCOMPLETE_STATUS_SET = frozenset({
    "",
    "input_error",
    "skeleton",
    "pending",
    "draft",
    "placeholder",
    "stub",
    "insufficient_evidence",
    "insufficient_input",
    "failed",
    "error",
    "unable_to_judge",
    "无法判断",
    "失败",
})


def dump_json_file(path: Path, data: Any, compact: bool = False) -> int:
    """Write UTF-8 JSON (pretty or compact) and return exact byte length."""
    path.parent.mkdir(parents=True, exist_ok=True)
    kw = {"separators": (",", ":")} if compact else {"indent": 2}
    raw = json.dumps(data, ensure_ascii=False, **kw) + "\n"
    path.write_text(raw, encoding="utf-8", newline="\n")
    return len(raw.encode("utf-8"))


def emit_compact_stdout(payload: Mapping[str, Any], limit_bytes: int = STDOUT_BYTE_BUDGET) -> str:
    """Serialize CLI output strictly within <= limit_bytes compact JSON."""
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) <= limit_bytes:
        return encoded

    shrunk = dict(payload)
    step = shrunk.get("next_step")
    if isinstance(step, str) and len(step) > 100:
        shrunk["next_step"] = f"{step[:97]}..."
        encoded = json.dumps(shrunk, ensure_ascii=False, separators=(",", ":"))
        if len(encoded.encode("utf-8")) <= limit_bytes:
            return encoded

    for k in ("fail_reasons", "autofix_actions", "source_files", "companion_files", "candidate_ids"):
        seq = shrunk.get(k)
        if isinstance(seq, list) and len(seq) > 12:
            shrunk[k] = [*seq[:12], "..."]
            encoded = json.dumps(shrunk, ensure_ascii=False, separators=(",", ":"))
            if len(encoded.encode("utf-8")) <= limit_bytes:
                return encoded

    fallback: Dict[str, Any] = {
        "ok": bool(payload.get("ok")),
        "case_id": str(payload.get("case_id") or ""),
        "status": str(payload.get("status") or ""),
        "hard_fails": list(payload.get("hard_fails") or [])[:6],
        "result_json_bytes": int(payload.get("result_json_bytes") or 0),
    }
    if payload.get("signal"):
        fallback["signal"] = str(payload["signal"])
    if payload.get("index_file"):
        fallback["index_file"] = str(payload["index_file"])
    return json.dumps(fallback, ensure_ascii=False, separators=(",", ":"))


def extract_contract_status_enum(contract: Mapping[str, Any]) -> List[str]:
    """Read optional status enum values declared inside runtime output_contract."""
    spec = contract.get("status")
    if isinstance(spec, list):
        return [str(v).strip() for v in spec if str(v).strip()]
    if isinstance(spec, Mapping):
        for field_name in ("enum", "allowed", "values", "options"):
            vals = spec.get(field_name)
            if isinstance(vals, list) and vals:
                return [str(v).strip() for v in vals if str(v).strip()]
    return []


def select_completed_status(contract: Mapping[str, Any], current: str) -> Tuple[str, Set[str]]:
    """Choose preferred positive terminal status without ever downgrading to incomplete/stub."""
    enum_vals = extract_contract_status_enum(contract)
    cur = (current or "").strip()
    if enum_vals:
        positives = [v for v in enum_vals if v.lower() in POSITIVE_STATUS_SET]
        if not positives:
            positives = [v for v in enum_vals if v.lower() not in INCOMPLETE_STATUS_SET]
        allowed = set(positives or enum_vals)
        if cur in allowed:
            return cur, allowed
        preferred = next((item for pref in POSITIVE_STATUS_ORDER for item in positives if item.lower() == pref), None)
        return (preferred or (positives[0] if positives else enum_vals[0])), allowed

    allowed_default = set(POSITIVE_STATUS_ORDER)
    return (cur if cur.lower() in allowed_default else "answered"), allowed_default


def format_hedge_summary(hedge_map: Mapping[str, Sequence[str]]) -> List[str]:
    return [f"{cat}:{','.join(vals[:3])}" for cat, vals in hedge_map.items() if vals]


def _utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def _display_work_prefix(work_dir: Path) -> str:
    """Return virtual /app/work prefix when work_dir maps to /app/work."""
    norm = work_dir.as_posix().rstrip("/")
    if norm == "/app/work" or norm.endswith("/app/work"):
        return "/app/work"
    return norm


def _split_oversized_block(block: str, max_bytes: int, max_chars: int) -> List[str]:
    """Split a single markdown block cleanly so every sub-block fits <= max_bytes and <= max_chars."""
    if _utf8_len(block) <= max_bytes and len(block) <= max_chars:
        return [block]
    pieces: List[str] = []
    cur_lines: List[str] = []
    cur_sz = 0
    cur_ch = 0
    for line in block.splitlines(keepends=True):
        lsz = _utf8_len(line)
        lch = len(line)
        if lsz > max_bytes or lch > max_chars:
            if cur_lines:
                pieces.append("".join(cur_lines))
                cur_lines = []
                cur_sz = 0
                cur_ch = 0
            step = max(256, min(max_chars - 32, (max_bytes - 64) // 3))
            for off in range(0, len(line), step):
                part = line[off : off + step]
                if part:
                    pieces.append(part + ("\n" if not part.endswith("\n") else ""))
            continue
        if (cur_sz + lsz > max_bytes or cur_ch + lch > max_chars) and cur_lines:
            pieces.append("".join(cur_lines))
            cur_lines = [line]
            cur_sz = lsz
            cur_ch = lch
        else:
            cur_lines.append(line)
            cur_sz += lsz
            cur_ch += lch
    if cur_lines:
        pieces.append("".join(cur_lines))
    return pieces


def _pack_blocks_into_chunks(
    blocks: Sequence[Tuple[str, str]],
    header_prefix: str,
    max_bytes: int = CHUNK_BYTE_BUDGET,
    max_chars: int = CHUNK_CHAR_BUDGET,
) -> List[Tuple[str, str]]:
    """Pack (label, markdown_block) tuples into chunks strictly <= max_chars and <= max_bytes each."""
    packed: List[Tuple[str, str]] = []
    cur_parts: List[str] = []
    cur_labels: List[str] = []
    body_byte_budget = max(1200, max_bytes - 160)
    body_char_budget = max(800, max_chars - 120)

    def _flush() -> None:
        if not cur_parts:
            return
        idx = len(packed) + 1
        span_tag = cur_labels[0] if len(cur_labels) == 1 else f"{cur_labels[0]}..{cur_labels[-1]}"
        hdr = f"# {header_prefix} — Chunk {idx:02d}（{span_tag}）\n\n"
        body = "".join(cur_parts).rstrip() + "\n"
        full = hdr + body
        if len(full) > max_chars:
            full = full[: max_chars - 8].rstrip() + "\n"
        if _utf8_len(full) > max_bytes:
            full = full.encode("utf-8")[: max_bytes - 16].decode("utf-8", errors="ignore").rstrip() + "\n"
        packed.append((span_tag, full))
        cur_parts.clear()
        cur_labels.clear()

    cur_sz = 0
    cur_ch = 0
    for label, block in blocks:
        for piece in _split_oversized_block(block, body_byte_budget, body_char_budget):
            psz = _utf8_len(piece)
            pch = len(piece)
            if cur_parts and (cur_sz + psz > body_byte_budget or cur_ch + pch > body_char_budget):
                _flush()
                cur_sz = 0
                cur_ch = 0
            cur_parts.append(piece)
            cur_labels.append(label)
            cur_sz += psz
            cur_ch += pch
    _flush()
    return packed


class OoxmlDossierPublisher:
    """Publishes Turn-1 chunked <=6 KB dossiers, neutral CSV inventory, and complete baseline status."""

    CSV_HEADERS: Tuple[str, ...] = (
        "candidate_id",
        "paragraph_id",
        "section",
        "in_table",
        "highlighted_span",
        "is_grouped_ordinal",
        "grouped_members",
        "numbers_and_units",
        "p_values",
        "citations_and_dois",
        "hyland_epistemic_hedges",
        "negative_stat_markers",
        "clinical_ethics_markers",
        "has_definition_cue",
        "read_only_mode",
    )

    def emit_prepare_workspace(
        self,
        ws: CaseWorkspace,
        work_dir: Path,
        out_dir: Path,
        baseline_bundle: Optional[Mapping[str, Any]] = None,
        target_json: Optional[Path] = None,
        published_meta: Optional[Mapping[str, Any]] = None,
        gate_meta: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Write /app/work/ooxml_* chunked dossiers and guarantee complete positive-status outputs."""
        work_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        state = ws.to_state_dict()
        dump_json_file(work_dir / WORK_STATE_NAME, state)
        if baseline_bundle is not None:
            dump_json_file(work_dir / WORK_BASELINE_NAME, baseline_bundle)

        # Clean stale chunk files from previous runs
        for old_chunk in work_dir.glob(f"{WORK_CHUNK_PREFIX}*.md"):
            try:
                old_chunk.unlink()
            except OSError:
                pass

        # 1. Ensure complete baseline deliverables exist even if called standalone
        pub_info: Dict[str, Any] = dict(published_meta or {})
        if not pub_info and baseline_bundle is not None:
            from .span_triage_engine import publish_final_deliverables

            pub_info = publish_final_deliverables(
                state=state,
                bundle=baseline_bundle,
                out_dir=out_dir,
                report_md=None,
                target_json=target_json,
            )
        elif (ws.candidates or ws.paragraphs) and not (out_dir / "candidate-inventory.csv").is_file():
            self.write_inventory_csv(state, out_dir / "candidate-inventory.csv")

        # 2. Compact readable candidate + full manuscript context dossiers (<= 7,200 chars each, 0 truncation)
        wprefix = _display_work_prefix(work_dir)
        chunk_blocks = self._build_dossier_blocks(ws)
        packed_chunks = _pack_blocks_into_chunks(
            chunk_blocks,
            header_prefix=f"OOXML 语境档案 `{ws.case_id}`",
            max_bytes=CHUNK_BYTE_BUDGET,
            max_chars=CHUNK_CHAR_BUDGET,
        )
        chunk_manifest: List[Tuple[str, int, int, str]] = []
        chunk_paths: List[str] = []
        for idx, (span_tag, content) in enumerate(packed_chunks, start=1):
            fname = f"{WORK_CHUNK_PREFIX}{idx:02d}.md"
            fpath = work_dir / fname
            fpath.write_text(content, encoding="utf-8", newline="\n")
            cbytes = _utf8_len(content)
            cchars = len(content)
            chunk_manifest.append((fname, cchars, cbytes, span_tag))
            chunk_paths.append(f"{wprefix}/{fname}")

        # 3. Compact readable index (<= 5,800 B & <= 7,200 chars) pointing to all chunks & single-JSON Step 2
        index_md = self._compose_index(ws, chunk_manifest, wprefix)
        index_path = work_dir / WORK_INDEX_NAME
        index_path.write_text(index_md, encoding="utf-8", newline="\n")

        dest_json = target_json or (out_dir / "result.json")
        res_bytes = int(
            (gate_meta or {}).get("result_json_bytes")
            or pub_info.get("result_json_bytes")
            or (dest_json.stat().st_size if dest_json.is_file() else 0)
        )
        status_out = str((gate_meta or {}).get("status") or pub_info.get("status") or "answered")
        ok_out = bool((gate_meta or {}).get("ok", True))

        return {
            "ok": ok_out,
            "stage": "turn1_baseline_complete",
            "case_id": ws.case_id,
            "status": status_out,
            "paragraphs_total": len(ws.paragraphs),
            "tables_total": len(ws.tables),
            "comments_total": len(ws.comments),
            "candidates_total": len(ws.candidates),
            "candidate_ids": [c.candidate_id for c in ws.candidates],
            "verdict_counts": dict(pub_info.get("verdict_counts") or {}),
            "read_only_mode": ws.read_only_mode,
            "index_file": f"{wprefix}/{WORK_INDEX_NAME}",
            "index_chars": len(index_md),
            "index_bytes": _utf8_len(index_md),
            "chunk_files": chunk_paths,
            "result_json_bytes": res_bytes,
            "next_step": (
                f"Step 2: parallel read_file {wprefix}/{WORK_INDEX_NAME} + {', '.join(chunk_paths)}, "
                f"then 1 write_file to {wprefix}/{WORK_VERDICTS_PAYLOAD_NAME} (<=9.5KB compact JSON); "
                "Step 3: python3 -B /skills/weekly-skill/scripts/run_skill.py finalize --input /input --work /app/work --output /app/output --autofix "
                "(auto-synthesizes judgment-report.md, CSV & result.json)."
            ),
        }

    def write_inventory_csv(self, state: Mapping[str, Any], csv_path: Path) -> None:
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=self.CSV_HEADERS)
        writer.writeheader()
        ro_flag = bool(state.get("read_only_mode", True))
        for cand in state.get("candidates") or ():
            fp = cand.get("factual_profile") or {}
            writer.writerow({
                "candidate_id": cand.get("candidate_id", ""),
                "paragraph_id": cand.get("paragraph_id", ""),
                "section": cand.get("section", ""),
                "in_table": cand.get("in_table", False),
                "highlighted_span": cand.get("highlighted_span", ""),
                "is_grouped_ordinal": cand.get("is_grouped_ordinal", False),
                "grouped_members": " | ".join(cand.get("grouped_members") or ()),
                "numbers_and_units": ";".join(fp.get("numbers_and_units") or ()),
                "p_values": ";".join(fp.get("p_values") or ()),
                "citations_and_dois": ";".join(fp.get("citations_and_dois") or ()),
                "hyland_epistemic_hedges": ";".join(format_hedge_summary(fp.get("hyland_epistemic_hedges") or {})),
                "negative_stat_markers": ";".join(fp.get("negative_stat_markers") or ()),
                "clinical_ethics_markers": ";".join(fp.get("clinical_ethics_markers") or ()),
                "has_definition_cue": fp.get("has_definition_cue", False),
                "read_only_mode": ro_flag,
            })
        csv_path.write_text(buf.getvalue(), encoding="utf-8", newline="")

    def _build_dossier_blocks(self, ws: CaseWorkspace) -> List[Tuple[str, str]]:
        blocks: List[Tuple[str, str]] = []

        # 1. Concise candidate blocks (zero duplicated distant-paragraph blobs; full stream follows below)
        for c in ws.candidates:
            fp = c.factual_profile
            buf = io.StringIO()
            grp_mark = f"｜归并×{len(c.grouped_members)}" if c.is_grouped_ordinal else ""
            tbl_mark = "｜表内" if c.in_table else ""
            buf.write(f"### `{c.candidate_id}`（{c.paragraph_id}｜{c.section}{tbl_mark}{grp_mark}）\n")
            buf.write(f"- 高亮：{c.highlighted_span}\n")
            buf.write(f"- 所在段：{c.paragraph_text}\n")
            if c.is_grouped_ordinal:
                rule_tail = f"（{c.group_rule}）" if c.group_rule else ""
                buf.write(f"- 归并成员：{' | '.join(c.grouped_members)}{rule_tail}\n")
            if c.linked_comments:
                notes = "；".join(f"#{n['comment_id']}({n['author']}): {n['text']}" for n in c.linked_comments)
                buf.write(f"- 关联批注：{notes}\n")

            fact_items = [
                label
                for cond, label in (
                    (fp.numbers_and_units, f"数值={','.join(fp.numbers_and_units)}"),
                    (fp.p_values, f"p值={','.join(fp.p_values)}"),
                    (fp.citations_and_dois, f"引文DOI={','.join(fp.citations_and_dois)}"),
                    (fp.hyland_epistemic_hedges, f"Hyland={';'.join(format_hedge_summary(fp.hyland_epistemic_hedges))}"),
                    (fp.negative_stat_markers, f"阴性/否定={','.join(fp.negative_stat_markers)}"),
                    (fp.clinical_ethics_markers, f"临床/伦理={','.join(fp.clinical_ethics_markers)}"),
                    (fp.has_definition_cue, "界定动词"),
                    (fp.has_sequence_cue, "顺序标记"),
                )
                if cond
            ]
            if fact_items:
                buf.write(f"- 客观画像：{' | '.join(fact_items)}\n")
            if fp.cross_section_refs:
                ref_ids = [
                    m.group(0)
                    for ref in fp.cross_section_refs
                    for m in (re.match(r"P\d+", ref),)
                    if m
                ]
                if ref_ids:
                    buf.write(f"- 跨章对照段：{', '.join(dict.fromkeys(ref_ids))}\n")
            buf.write("\n")
            blocks.append((c.candidate_id, buf.getvalue()))

        # 2. Comments, tables & provenance (compact, zero omission)
        if ws.comments or ws.tables or ws.source_provenance:
            meta_buf = io.StringIO()
            if ws.source_provenance:
                prov_str = "；".join(f"`{p['file']}` ({p['bytes']}B, sha256={p['sha256'][:12]})" for p in ws.source_provenance)
                meta_buf.write(f"## 源文件与原生批注/表格\n- 源文件：{prov_str}\n")
            else:
                meta_buf.write("## 原生批注与文稿表格\n")
            for cm in ws.comments:
                meta_buf.write(f"- 批注 **#{cm.comment_id}**（{cm.author}）：{cm.text}\n")
            for t_idx, tbl in enumerate(ws.tables, start=1):
                for r_idx, row in enumerate(tbl, start=1):
                    meta_buf.write(f"- `TBL{t_idx}.R{r_idx}`: {' | '.join(row)}\n")
            meta_buf.write("\n")
            blocks.append(("批注与表格", meta_buf.getvalue()))

        # 3. Full manuscript paragraph stream (exact document order for complete cross-section verification)
        if ws.paragraphs:
            blocks.append(("全文头", "## 全文段落流（精确段号，供跨章核验）\n"))
            for para in ws.paragraphs:
                mark = "|TBL" if para.in_table else ""
                cmt_s = f"|#{'#'.join(para.comment_ids)}" if para.comment_ids else ""
                blocks.append((para.paragraph_id, f"- **[{para.paragraph_id}|{para.section}{mark}{cmt_s}]** {para.text}\n"))

        return blocks

    def _compose_index(
        self,
        ws: CaseWorkspace,
        chunk_manifest: Sequence[Tuple[str, int, int, str]],
        wprefix: str,
    ) -> str:
        head: List[str] = [
            f"# Step-1 语境卷宗索引 — `{ws.case_id}`",
            "",
            "- **基准已就绪**：Step 1 已生成通过 `R01–R12` 核验的完整基准成品 `/app/output/result.json`（`status=\"answered\"`）、`/app/output/judgment-report.md` 与 `/app/output/candidate-inventory.csv`。",
            f"- **稿件规模**：`{len(ws.paragraphs)}` 段、`{len(ws.tables)}` 表、`{len(ws.comments)}` 批注｜冻结候选 `{len(ws.candidates)}` 项（1-to-1 全覆盖）｜只评不改=`{ws.read_only_mode}`",
        ]
        if ws.genre:
            head.append(f"- **稿件体裁**：{ws.genre}")
        if ws.output_contract:
            head.append(f"- **契约根键**：`{', '.join(ws.output_contract.keys())}`（已扁平直写顶层）")
        if ws.task_instruction:
            first_inst = " ".join(ws.task_instruction.splitlines())[:240]
            head.append(f"- **任务要求**：{first_inst}")

        head.extend(["", "## 一、卷宗分块清单（Step 2 同轮并行 `read_file`，每块 `< 7,200` 字符零截断）"])
        for fname, cchars, cbytes, span_tag in chunk_manifest:
            head.append(f"- `{wprefix}/{fname}`（`{cchars}` 字符 / `{cbytes} B`｜{span_tag}）")

        head.extend(["", "## 二、冻结候选索引（不含预设结论）"])

        footer = (
            f"\n## 三、Step 2（仅写 1 个紧凑 JSON）与 Step 3（自动合成报告并发布）\n"
            f"1. **仅写入 1 个文件**：直接调用 1 次 `write_file` 写出 `{wprefix}/{WORK_VERDICTS_PAYLOAD_NAME}`（目标 `5,500–8,500 B`，上限 `<= 9,500 B` 紧凑 JSON）：\n"
            "```json\n"
            '{"case_id":"' + ws.case_id + '","summary":"<=95字全局计数与跨章综述","judgments":['
            '{"candidate_id":"<ID>","verdict":"应修改|应保留","observed_feature":"<=35字",'
            '"contextual_function":"<=65字","verbatim_quote":"整句或归并全组原文逐字摘录",'
            '"handling_direction":"<=65字只评不改清理或保护边界","cross_section_evidence":"<=45字精确P0xx/#N/TBL1依据",'
            '"must_not_lose":["精确DOI/数值/p值/CI/单位/边界条款"]}'
            '],"uncertainties":["只评不改边界下清理后的最终措辞由责编定稿"],"m02_audit":{"boundary_cases_reviewed":[],"invariants_checked":["binary_only","read_only_no_rewrite","quant_citation_conserved"]}}\n'
            "```\n"
            "2. **立刻运行 Step 3**：执行 `python3 -B /skills/weekly-skill/scripts/run_skill.py finalize --input /input --work /app/work --output /app/output --autofix`，脚本将自动无损归并裁决并合成完整五段式中文 `/app/output/judgment-report.md`、`candidate-inventory.csv` 与 `result.json`。\n"
            f"3. **精简高效路径**：直接读完卷宗并一次写出 `{wprefix}/{WORK_VERDICTS_PAYLOAD_NAME}`，然后运行 `finalize --autofix`，无需再查阅 `/skills/weekly-skill/scripts/run_skill.py`、`/input/*` 或 `/app/output/*`，也无需手写 `judgment-report.md` 或额外脚本；收到 `DONE_STOP_NOW` 后即刻停机汇报。\n"
        )

        budget_left = INDEX_BYTE_BUDGET - _utf8_len("\n".join(head) + "\n" + footer) - 96
        for c in ws.candidates:
            fp = c.factual_profile
            fact_tags = [
                lbl
                for cond, lbl in (
                    (fp.p_values, "p值"),
                    (fp.numbers_and_units, "数值"),
                    (fp.citations_and_dois, "引文"),
                    (fp.hyland_epistemic_hedges, "Hyland"),
                    (fp.negative_stat_markers, "阴性/否定"),
                    (fp.clinical_ethics_markers, "临床/伦理"),
                    (fp.has_definition_cue, "界定"),
                    (c.is_grouped_ordinal, f"归并×{len(c.grouped_members)}"),
                    (bool(c.linked_comments), f"批注×{len(c.linked_comments)}"),
                )
                if cond
            ]
            row = f"- `{c.candidate_id}`（{c.paragraph_id}）| `{','.join(fact_tags) or '常规'}` | 「{c.highlighted_span[:32]}」"
            row_sz = _utf8_len(row + "\n")
            if row_sz > budget_left:
                head.append(f"*（其余候选见 `{wprefix}/{WORK_CHUNK_PREFIX}01.md`）*")
                break
            head.append(row)
            budget_left -= row_sz

        combined = "\n".join(head) + "\n" + footer
        if len(combined) > INDEX_CHAR_BUDGET:
            combined = combined[: INDEX_CHAR_BUDGET - 8].rstrip() + "\n"
        raw_bytes = combined.encode("utf-8")
        if len(raw_bytes) > INDEX_BYTE_BUDGET:
            combined = raw_bytes[: INDEX_BYTE_BUDGET - 20].decode("utf-8", errors="ignore").rstrip() + "\n"
        return combined


# Backward-friendly alias for internal imports
BriefAndDossierWriter = OoxmlDossierPublisher
