"""Neutral brief, manuscript dossier, CSV inventory, and compact stdout publisher."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Set, Tuple

from .schema_consolidator import CaseWorkspace

BRIEF_BYTE_BUDGET = 6000
STDOUT_BYTE_BUDGET = 2000

POSITIVE_STATUS_ORDER: Tuple[str, ...] = ("answered", "complete", "completed", "success", "成功", "ok")
NEGATIVE_STATUS_SET = frozenset({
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


def dump_json_file(path: Path, data: Any, compact: bool = False) -> int:
    """Atomically write UTF-8 JSON (pretty or compact) and return exact byte length."""
    path.parent.mkdir(parents=True, exist_ok=True)
    kw = {"separators": (",", ":")} if compact else {"indent": 2}
    raw = json.dumps(data, ensure_ascii=False, **kw) + "\n"
    path.write_text(raw, encoding="utf-8", newline="\n")
    return len(raw.encode("utf-8"))


def emit_compact_stdout(payload: Mapping[str, Any], limit_bytes: int = STDOUT_BYTE_BUDGET) -> str:
    """Serialize CLI output strictly within <= 2 KB compact JSON."""
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) <= limit_bytes:
        return encoded

    shrunk = dict(payload)
    for k in ("fail_reasons", "autofix_actions", "candidate_ids", "source_files"):
        seq = shrunk.get(k)
        if isinstance(seq, list) and len(seq) > 4:
            shrunk[k] = [*seq[:4], "..."]
            encoded = json.dumps(shrunk, ensure_ascii=False, separators=(",", ":"))
            if len(encoded.encode("utf-8")) <= limit_bytes:
                return encoded

    step = shrunk.get("next_step")
    if isinstance(step, str) and len(step) > 150:
        shrunk["next_step"] = f"{step[:147]}..."
        encoded = json.dumps(shrunk, ensure_ascii=False, separators=(",", ":"))
        if len(encoded.encode("utf-8")) <= limit_bytes:
            return encoded

    fallback = {
        "ok": bool(payload.get("ok")),
        "case_id": str(payload.get("case_id") or ""),
        "status": str(payload.get("status") or ""),
        "hard_fails": list(payload.get("hard_fails") or [])[:6],
        "result_json_bytes": int(payload.get("result_json_bytes") or 0),
    }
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
    """Choose preferred completed status and accepted completed enum set without downgrading to partial."""
    enum_vals = extract_contract_status_enum(contract)
    cur = (current or "").strip()
    if enum_vals:
        positives = [v for v in enum_vals if v.lower() not in NEGATIVE_STATUS_SET]
        allowed = set(positives or enum_vals)
        if cur in allowed:
            return cur, allowed
        preferred = next((item for pref in POSITIVE_STATUS_ORDER for item in positives if item.lower() == pref), None)
        return (preferred or (positives[0] if positives else enum_vals[0])), allowed

    allowed_default = set(POSITIVE_STATUS_ORDER)
    return (cur if cur.lower() in allowed_default else "answered"), allowed_default


def format_hedge_summary(hedge_map: Mapping[str, Sequence[str]]) -> List[str]:
    return [f"{cat}:{','.join(vals[:3])}" for cat, vals in hedge_map.items() if vals]


class BriefAndDossierWriter:
    """Publishes unbiased factual CSV inventory, manuscript dossier, and <=6 KB triage brief."""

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

    def emit_workspace(self, ws: CaseWorkspace, work_dir: Path, out_dir: Path) -> Dict[str, Any]:
        work_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        state = ws.to_state_dict()
        dump_json_file(work_dir / "adjudication_state.json", state)

        if ws.candidates or ws.paragraphs:
            self.write_inventory_csv(state, out_dir / "candidate-inventory.csv")

        (work_dir / "manuscript_dossier.txt").write_text(
            self._compose_dossier(ws), encoding="utf-8", newline="\n"
        )
        brief_md = self._compose_brief(ws)
        (work_dir / "triage_brief.md").write_text(brief_md, encoding="utf-8", newline="\n")

        pref_status, _ = select_completed_status(ws.output_contract, "")
        return {
            "ok": True,
            "case_id": ws.case_id,
            "source_files": [p["file"] for p in ws.source_provenance],
            "paragraphs_total": len(ws.paragraphs),
            "tables_total": len(ws.tables),
            "comments_total": len(ws.comments),
            "candidates_total": len(ws.candidates),
            "candidate_ids": [c.candidate_id for c in ws.candidates],
            "read_only_mode": ws.read_only_mode,
            "preferred_status": pref_status,
            "contract_keys": list(ws.output_contract.keys()),
            "brief_bytes": len(brief_md.encode("utf-8")),
            "next_step": "Read /app/work/triage_brief.md & /app/work/manuscript_dossier.txt (+ /input/case.json if present), write judgment-report.md & result.json, then run finalize --autofix.",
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

    def _compose_dossier(self, ws: CaseWorkspace) -> str:
        s = io.StringIO()
        s.write(f"=== 稿件全文上下文与中性事实档案 — {ws.case_id} ===\n")

        if ws.source_provenance:
            s.write("\n[源文件溯源]\n")
            for p in ws.source_provenance:
                suffix = f" | expected_match={p['sha256_match']}" if "sha256_match" in p else ""
                s.write(f"- {p['file']} ({p['bytes']} B) sha256={p['sha256'][:16]}...{suffix}\n")

        if ws.comments:
            s.write("\n[原生批注与审校备注]\n")
            for cm in ws.comments:
                stamp = f" | {cm.date}" if cm.date else ""
                s.write(f"- #{cm.comment_id}（{cm.author}{stamp}）：{cm.text}\n")

        if ws.tables:
            s.write("\n[表格内容]\n")
            for t_idx, tbl in enumerate(ws.tables, start=1):
                for r_idx, row in enumerate(tbl, start=1):
                    s.write(f"- TBL{t_idx}.R{r_idx}: {' | '.join(row)}\n")

        s.write("\n[冻结候选清单与中性事实摘录]\n")
        for c in ws.candidates:
            fp = c.factual_profile
            s.write(
                f"* {c.candidate_id} | {c.paragraph_id} | 节={c.section} | 表内={c.in_table} | 归并序数={c.is_grouped_ordinal}\n"
            )
            s.write(f"  高亮片段: {c.highlighted_span}\n")
            s.write(f"  所在整段: {c.paragraph_text}\n")
            if c.group_rule:
                s.write(f"  分组边界: {c.group_rule}\n")
            if c.prev_paragraph or c.next_paragraph:
                win = " || ".join(x for x in (c.prev_paragraph, c.next_paragraph) if x)
                s.write(f"  邻段窗口: {win}\n")
            if c.linked_comments:
                joined_notes = " ; ".join(f"#{n['comment_id']}({n['author']}): {n['text']}" for n in c.linked_comments)
                s.write(f"  关联批注: {joined_notes}\n")

            fact_items = [
                label
                for cond, label in (
                    (fp.numbers_and_units, f"数值单位={list(fp.numbers_and_units)}"),
                    (fp.p_values, f"p值={list(fp.p_values)}"),
                    (fp.citations_and_dois, f"引文DOI={list(fp.citations_and_dois)}"),
                    (fp.hyland_epistemic_hedges, f"Hyland限定={format_hedge_summary(fp.hyland_epistemic_hedges)}"),
                    (fp.negative_stat_markers, f"阴性/否定={list(fp.negative_stat_markers)}"),
                    (fp.clinical_ethics_markers, f"临床/伦理={list(fp.clinical_ethics_markers)}"),
                    (fp.has_definition_cue, "含界定动词=True"),
                    (fp.has_sequence_cue, "含顺序标记=True"),
                )
                if cond
            ]
            if fact_items:
                s.write(f"  中性事实: {' | '.join(fact_items)}\n")
            if fp.cross_section_refs:
                s.write(f"  远距参照: {' ; '.join(fp.cross_section_refs)}\n")

        s.write("\n[全文段落流]\n")
        for para in ws.paragraphs:
            mark = " | TBL" if para.in_table else ""
            s.write(f"[{para.paragraph_id} | {para.section}{mark}] {para.text}\n")
        return s.getvalue()

    def _compose_brief(self, ws: CaseWorkspace) -> str:
        pref_status, _ = select_completed_status(ws.output_contract, "")
        contract_block = json.dumps(ws.output_contract, ensure_ascii=False, indent=2) if ws.output_contract else "{}"
        if len(contract_block) > 1100:
            contract_block = f"{contract_block[:1100]}\n...（完整契约请见 /input/case.json）"

        head_parts = [
            f"# 学术语境判别简报 — `{ws.case_id}`",
            "",
            f"- **文档规模**：`{len(ws.paragraphs)}` 段、`{len(ws.tables)}` 表、`{len(ws.comments)}` 条批注 | **冻结候选**：`{len(ws.candidates)}` 项（1-to-1 覆盖）",
            f"- **只读原则**：`read_only_mode={ws.read_only_mode}`（只判断不改稿，严禁输出改写后段落）",
            f"- **交付要求**：`/app/output/judgment-report.md` + `/app/output/result.json`（`<= 19,500 B`，`status=\"{pref_status}\"`，顶层直写五外层键与全部 `output_contract` 键）",
        ]
        if ws.source_provenance:
            prov_tags = ", ".join(f"`{p['file']}` (`{p['sha256'][:12]}`)" for p in ws.source_provenance[:3])
            head_parts.append(f"- **输入溯源**：{prov_tags}")
        if ws.genre or ws.author_scope:
            head_parts.append(f"- **体裁与范围**：genre=`{ws.genre or 'unspecified'}` | author_scope=`{ws.author_scope[:120] or '见原稿与批注'}`")

        head_parts.extend(["", "## 原样 `output_contract`（全部根键须置于 result.json 顶层）", "```json", contract_block, "```"])

        if ws.comments:
            head_parts.append("## 审校批注与锁定提示")
            head_parts.extend(f"- `#{cm.comment_id}`（{cm.author}）：{cm.text[:140]}" for cm in ws.comments[:5])

        if ws.task_instruction:
            snip = ws.task_instruction[:860] + ("\n*（更多任务细则见 /input/task.md）*" if len(ws.task_instruction) > 860 else "")
            head_parts.extend(["", "## 任务说明", snip])

        head_parts.extend(["", "## 冻结候选与中性事实索引（不含预设倾向，请结合上下文独立裁决）"])
        footer = (
            "\n## 下一步\n"
            f"通读 `/app/work/manuscript_dossier.txt` 后，并行写入 `/app/output/judgment-report.md` 与 `/app/output/result.json`（`status=\"{pref_status}\"`，严格二元 `应修改`/`应保留`，`<= 19,500 B`），随即运行 `finalize --autofix`。\n"
        )

        budget_left = BRIEF_BYTE_BUDGET - len(("\n".join(head_parts) + "\n" + footer).encode("utf-8")) - 120
        for c in ws.candidates:
            fp = c.factual_profile
            fact_tags = [
                lbl
                for cond, lbl in (
                    (fp.p_values, "p值"),
                    (fp.numbers_and_units, "数值"),
                    (fp.citations_and_dois, "引文"),
                    (fp.hyland_epistemic_hedges, "Hyland限定"),
                    (fp.negative_stat_markers, "阴性/否定"),
                    (fp.clinical_ethics_markers, "临床/伦理"),
                    (fp.has_definition_cue, "界定"),
                    (c.is_grouped_ordinal, f"归并×{len(c.grouped_members)}"),
                )
                if cond
            ]
            row = f"- `{c.candidate_id}` | `{c.paragraph_id}` | 事实=`{','.join(fact_tags) or '纯文本'}` | \"{c.highlighted_span[:54]}\""
            row_sz = len((row + "\n").encode("utf-8"))
            if row_sz > budget_left:
                head_parts.append("*（其余候选见 /app/work/manuscript_dossier.txt）*")
                break
            head_parts.append(row)
            budget_left -= row_sz

        combined = "\n".join(head_parts) + "\n" + footer
        raw_bytes = combined.encode("utf-8")
        if len(raw_bytes) > BRIEF_BYTE_BUDGET:
            combined = raw_bytes[: BRIEF_BYTE_BUDGET - 20].decode("utf-8", errors="ignore").rstrip() + "\n"
        return combined
