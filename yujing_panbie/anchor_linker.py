"""Zero-bias anchor consolidation, candidate_groups linking, and full macro-context packager."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .ooxml_stream import (
    CommentItem,
    DocumentPayload,
    ParaBlock,
    RawSpan,
    parse_manuscript_file,
    squash_ws,
)

META_FILE_NAMES = frozenset({
    "case.json",
    "input.json",
    "task.md",
    "prompt.md",
    "instructions.md",
    "desktop.ini",
})
NOTE_FILE_MARKERS = ("comment", "note", "review", "feedback", "annotation")
CANDIDATE_ID_RE = re.compile(r"(?<![A-Za-z0-9])((?:C0\d|P0\d|CAND|WR|ITEM|H|S)[-_]\d{1,3})(?![A-Za-z0-9])")
DOI_EXTRACT_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b", re.IGNORECASE)
ALLOW_REWRITE_RE = re.compile(r"(?:允许输出完整改写稿|authorized\s+to\s+rewrite\s+full\s+manuscript)", re.IGNORECASE)

BRIEF_CAP_BYTES = 6000
MACRO_CONTEXT_CAP_CHARS = 42000


def load_json_clean(path: Path) -> Tuple[Optional[Any], Optional[str]]:
    if not path.is_file():
        return None, f"absent:{path.name}"
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError:
        return None, f"io_error:{path.name}"
    if not raw.strip():
        return {}, "empty_json"
    try:
        return json.loads(raw), None
    except ValueError:
        return None, f"invalid_json:{path.name}"


def _locate_configs(target: Path) -> Tuple[Path, Path, Dict[str, Any], List[str]]:
    root = target.parent if target.is_file() else target
    cfg_base = root
    merged: Dict[str, Any] = {}
    notes: List[str] = []

    picks: List[Path] = []
    if target.is_file() and target.suffix.lower() == ".json":
        picks.append(target)
    picks.extend(
        p for name in ("case.json", "input.json")
        if (p := root / name).is_file() and p not in picks
    )
    if not picks and root.is_dir():
        nested = sorted(root.rglob("input.json"))
        if nested:
            picks.append(nested[0])

    if not root.exists():
        notes.append("missing_input_directory")
    elif not picks:
        notes.append("missing_case_or_input_json")

    for jp in picks:
        obj, err = load_json_clean(jp)
        if err:
            notes.append(err)
        if isinstance(obj, dict):
            merged.update(obj)
            if "material" in obj or "common_task" in obj:
                cfg_base = jp.parent
    return root, cfg_base, merged, notes


def _collect_instructions(root: Path, cfg_base: Path, cfg: Dict[str, Any]) -> str:
    parts: List[str] = []
    if root.is_dir():
        parts.extend(
            p.read_text(encoding="utf-8-sig", errors="replace").strip()
            for name in ("task.md", "prompt.md", "instructions.md")
            if (p := root / name).is_file()
        )
    for key in ("common_task", "common_output"):
        rel = cfg.get(key)
        if isinstance(rel, str) and rel.strip():
            resolved = (cfg_base / rel).resolve()
            if resolved.is_file():
                parts.append(resolved.read_text(encoding="utf-8-sig", errors="replace").strip())
    for key in ("instruction", "task_instruction", "author_scope"):
        val = cfg.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())
    locked = cfg.get("locked_segments")
    if isinstance(locked, list) and locked:
        parts.append("锁定范围：" + "；".join(str(x) for x in locked if x))
    return "\n\n".join(p for p in parts if p)


def _discover_inputs(root: Path, cfg_base: Path, cfg: Dict[str, Any]) -> Tuple[List[Path], List[Path], List[Path]]:
    primary: List[Path] = []
    secondary: List[Path] = []
    note_jsons: List[Path] = []
    seen: Set[Path] = set()

    def _add(p: Path, bucket: List[Path]) -> None:
        rp = p.resolve()
        if rp not in seen and rp.is_file():
            seen.add(rp)
            bucket.append(p)

    mat = cfg.get("material")
    if isinstance(mat, dict) and isinstance(mat.get("path"), str):
        mp = (cfg_base / mat["path"]).resolve()
        _add(mp, primary if mp.suffix.lower() == ".docx" else secondary)

    if not root.is_dir():
        return primary, secondary, note_jsons

    for fp in sorted(root.rglob("*")):
        if not fp.is_file():
            continue
        low = fp.name.lower()
        if low in META_FILE_NAMES:
            continue
        if "task-instruction" in low or "output-requirements" in low or "expected_schema" in low:
            continue
        ext = fp.suffix.lower()
        if ext == ".docx":
            _add(fp, primary)
        elif ext == ".json" and any(tok in low for tok in NOTE_FILE_MARKERS):
            _add(fp, note_jsons)
        elif ext in (".md", ".txt", ".tex", ".pdf", ".json"):
            _add(fp, secondary)
    return primary, secondary, note_jsons


def _load_note_files(paths: Sequence[Path]) -> List[CommentItem]:
    items: List[CommentItem] = []
    for np in paths:
        obj, err = load_json_clean(np)
        if err or not isinstance(obj, dict):
            continue
        raw_list = obj.get("comments") or obj.get("notes") or obj.get("editor_notes") or []
        if not isinstance(raw_list, list):
            continue
        for idx, rec in enumerate(raw_list, start=1):
            if isinstance(rec, dict):
                body = squash_ws(str(rec.get("text") or rec.get("content") or rec.get("body") or ""))
                if body:
                    items.append(CommentItem(
                        cid=str(rec.get("id") or f"N{idx}"),
                        who=str(rec.get("author") or rec.get("role") or "审校说明"),
                        content=body,
                    ))
    return items


def _scan_table_candidate_hints(tables: Sequence[Tuple[Tuple[str, ...], ...]]) -> List[Dict[str, str]]:
    """Detect any script-generated candidate inventory table embedded inside Word tables."""
    hints: List[Dict[str, str]] = []
    seen_ids: Set[str] = set()
    for tbl in tables:
        for row in tbl:
            joined = " | ".join(row)
            m = CANDIDATE_ID_RE.search(row[0] if row else "")
            if m and m.group(1) not in seen_ids:
                seen_ids.add(m.group(1))
                hints.append({"candidate_id": m.group(1), "row_text": joined[:240]})
    return hints


def _select_active_spans(all_spans: Sequence[RawSpan]) -> List[RawSpan]:
    """Prefer true body yellow highlights; ignore table background shading unless table holds genuine highlights."""
    body_hl = [s for s in all_spans if (not s.in_table) and s.kind in ("highlight", "inline_markup")]
    if body_hl:
        return body_hl
    body_shd = [s for s in all_spans if (not s.in_table) and s.kind == "bright_shd"]
    if body_shd:
        return body_shd
    return [s for s in all_spans if s.kind == "highlight"]


def _strip_cn_punct(s: str) -> str:
    return re.sub(r"[，,、。.;；:：\s]+", "", s)


def _match_ordinal_group(span: RawSpan, groups: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    norm_para = squash_ws(span.para_text)
    sp_clean = _strip_cn_punct(span.span)
    for grp in groups:
        anchor = squash_ws(str(grp.get("paragraph_anchor") or ""))
        if anchor and anchor not in norm_para:
            continue
        members = [squash_ws(str(m)) for m in (grp.get("members") or []) if str(m).strip()]
        if not members:
            continue
        if any(
            (m in span.span or span.span in m or (_strip_cn_punct(m) and _strip_cn_punct(m) == sp_clean))
            for m in members
        ):
            return grp
    return None


def _derive_prefix(case_id: str, groups: Sequence[Dict[str, Any]], table_hints: Sequence[Dict[str, str]]) -> str:
    if re.match(r"^(?:C0\d|P0\d)$", case_id):
        return case_id
    for item in (*groups, *table_hints):
        raw_id = str(item.get("id") or item.get("candidate_id") or "").strip()
        m = re.match(r"^([A-Za-z0-9]+)-\d+$", raw_id)
        if m:
            return m.group(1)
    return "CAND"


def _consolidate_anchors(
    case_id: str,
    paragraphs: Sequence[ParaBlock],
    spans: Sequence[RawSpan],
    comments_by_id: Dict[str, CommentItem],
    groups: Sequence[Dict[str, Any]],
    explicit_list: Sequence[Any],
    table_hints: Sequence[Dict[str, str]],
) -> List[Dict[str, Any]]:
    para_pos = {p.pid: i for i, p in enumerate(paragraphs)}

    def _neighbors(pid: str) -> Tuple[str, str]:
        idx = para_pos.get(pid)
        if idx is None:
            return "", ""
        prev_s = f"[{paragraphs[idx - 1].pid}] {paragraphs[idx - 1].text[:300]}" if idx > 0 else ""
        next_s = f"[{paragraphs[idx + 1].pid}] {paragraphs[idx + 1].text[:300]}" if idx + 1 < len(paragraphs) else ""
        return prev_s, next_s

    if explicit_list and not spans:
        rows: List[Dict[str, Any]] = []
        for idx, raw in enumerate(explicit_list, start=1):
            if not isinstance(raw, dict):
                continue
            cid = str(raw.get("candidate_id") or raw.get("id") or f"{case_id}-{idx}").strip()
            span_txt = squash_ws(str(raw.get("span") or raw.get("highlighted_span") or raw.get("text") or ""))
            host = next((p for p in paragraphs if span_txt and span_txt in p.text), None)
            pid = host.pid if host else f"P{idx:03d}"
            ptxt = host.text if host else squash_ws(str(raw.get("paragraph") or raw.get("context") or span_txt))
            prev_s, next_s = _neighbors(pid)
            rows.append({
                "candidate_id": cid,
                "paragraph_id": pid,
                "section": host.heading if host else "正文",
                "highlighted_span": span_txt or ptxt[:80],
                "paragraph_text": ptxt,
                "prev_paragraph": prev_s,
                "next_paragraph": next_s,
                "is_grouped_ordinal": False,
                "grouped_members": [],
                "group_note": "",
                "attached_comments": [],
            })
        return rows

    prefix = _derive_prefix(case_id, groups, table_hints)
    reserved = {str(g.get("id") or "").strip() for g in groups if str(g.get("id") or "").strip()}
    claimed: Set[str] = set(reserved)
    seq_no = 1

    def _resolve_id(sp: RawSpan, attached: Sequence[CommentItem]) -> str:
        nonlocal seq_no
        # 1. Exact ID inside this highlight's own range-bound comments or span text
        for src in (*(c.content for c in attached), sp.span):
            m = CANDIDATE_ID_RE.search(src)
            if m and m.group(1) not in claimed:
                claimed.add(m.group(1))
                return m.group(1)
        # 2. Exact match against script candidate inventory table row
        sp_short = sp.span[:24]
        for hint in table_hints:
            hid = hint["candidate_id"]
            if hid not in claimed and sp_short and sp_short in hint["row_text"]:
                claimed.add(hid)
                return hid
        # 3. Deterministic sequential numbering
        while True:
            cand = f"{prefix}-{seq_no}"
            seq_no += 1
            if cand not in claimed:
                claimed.add(cand)
                return cand

    used_idx: Set[int] = set()
    output: List[Dict[str, Any]] = []

    for i, sp in enumerate(spans):
        if i in used_idx:
            continue
        grp = _match_ordinal_group(sp, groups)
        prev_s, next_s = _neighbors(sp.pid)
        if grp is not None:
            gid = str(grp.get("id") or "").strip()
            members_found = [sp.span]
            cids_acc = list(sp.comment_ids)
            for j in range(i + 1, len(spans)):
                if j not in used_idx and _match_ordinal_group(spans[j], [grp]) is grp:
                    members_found.append(spans[j].span)
                    cids_acc.extend(spans[j].comment_ids)
                    used_idx.add(j)
            attached = [comments_by_id[k] for k in dict.fromkeys(cids_acc) if k in comments_by_id]
            cid = gid or _resolve_id(sp, attached)
            claimed.add(cid)
            uniq_members = list(dict.fromkeys(members_found))
            gnote = squash_ws("；".join(
                str(grp.get(k) or "").strip()
                for k in ("scope", "reference_boundary")
                if str(grp.get(k) or "").strip()
            ))
            output.append({
                "candidate_id": cid,
                "paragraph_id": sp.pid,
                "section": sp.heading,
                "highlighted_span": " / ".join(uniq_members),
                "paragraph_text": sp.para_text,
                "prev_paragraph": prev_s,
                "next_paragraph": next_s,
                "is_grouped_ordinal": True,
                "grouped_members": uniq_members,
                "group_note": gnote,
                "attached_comments": [{"id": c.cid, "author": c.who, "text": c.content} for c in attached],
            })
        else:
            attached = [comments_by_id[k] for k in dict.fromkeys(sp.comment_ids) if k in comments_by_id]
            cid = _resolve_id(sp, attached)
            output.append({
                "candidate_id": cid,
                "paragraph_id": sp.pid,
                "section": sp.heading,
                "highlighted_span": sp.span,
                "paragraph_text": sp.para_text,
                "prev_paragraph": prev_s,
                "next_paragraph": next_s,
                "is_grouped_ordinal": False,
                "grouped_members": [],
                "group_note": "",
                "attached_comments": [{"id": c.cid, "author": c.who, "text": c.content} for c in attached],
            })

    return output


def load_case_bundle(input_target: Path) -> Dict[str, Any]:
    """Parse all input manuscripts, tables, native comments, SHA-256 hashes, and consolidated candidates."""
    root, cfg_base, cfg, warnings = _locate_configs(input_target)
    case_id = str(cfg.get("case_id") or cfg.get("id") or (root.name if root.name else "unnamed_case")).strip()
    contract = cfg.get("output_contract") if isinstance(cfg.get("output_contract"), dict) else {}
    instructions = _collect_instructions(root, cfg_base, cfg)

    docx_files, text_files, note_files = _discover_inputs(root, cfg_base, cfg)
    target_files = docx_files if docx_files else text_files
    external_notes = _load_note_files(note_files)

    payloads: List[DocumentPayload] = [parse_manuscript_file(fp, root) for fp in target_files]
    paragraphs: List[ParaBlock] = []
    tables: List[Tuple[Tuple[str, ...], ...]] = []
    comments: List[CommentItem] = list(external_notes)
    raw_spans: List[RawSpan] = []
    file_hashes: List[Dict[str, Any]] = []

    expected_sha = ""
    if isinstance(cfg.get("material"), dict):
        expected_sha = str(cfg["material"].get("sha256") or "").strip().lower()

    for pl in payloads:
        warnings.extend(pl.warnings)
        paragraphs.extend(pl.paragraphs)
        tables.extend(pl.tables)
        comments.extend(pl.comments)
        raw_spans.extend(pl.spans)
        match_flag = (pl.sha256.lower() == expected_sha) if expected_sha else None
        file_hashes.append({
            "file": pl.rel_name,
            "sha256": pl.sha256,
            "expected_sha256": expected_sha or None,
            "sha256_match": match_flag,
        })

    comments_by_id = {c.cid: c for c in comments}
    table_hints = _scan_table_candidate_hints(tables)
    active_spans = _select_active_spans(raw_spans)
    groups = [g for g in (cfg.get("candidate_groups") or []) if isinstance(g, dict)]
    explicit = cfg.get("candidates") if isinstance(cfg.get("candidates"), list) else []

    candidates = _consolidate_anchors(
        case_id=case_id,
        paragraphs=paragraphs,
        spans=active_spans,
        comments_by_id=comments_by_id,
        groups=groups,
        explicit_list=explicit,
        table_hints=table_hints,
    )

    policy_blob = " ".join((instructions, *(c.content for c in comments), *(p.text for p in paragraphs[:6])))
    read_only_mode = not bool(ALLOW_REWRITE_RE.search(policy_blob))
    full_corpus = " ".join(p.text for p in paragraphs)
    observed_dois = sorted({m.group(1).rstrip(".,;)").lower() for m in DOI_EXTRACT_RE.finditer(full_corpus)})

    return {
        "case_id": case_id,
        "genre": str(cfg.get("genre") or cfg.get("difficulty") or ""),
        "read_only_mode": read_only_mode,
        "output_contract": contract,
        "source_files": [h["file"] for h in file_hashes],
        "file_hashes": file_hashes,
        "instructions": instructions,
        "paragraphs_count": len(paragraphs),
        "tables_count": len(tables),
        "comments_count": len(comments),
        "candidates_count": len(candidates),
        "observed_dois": observed_dois,
        "candidate_groups": groups,
        "table_candidate_hints": table_hints,
        "warnings": list(dict.fromkeys(warnings)),
        "comments": [{"id": c.cid, "author": c.who, "text": c.content} for c in comments[:120]],
        "tables": [[list(r) for r in t] for t in tables[:30]],
        "paragraphs": [
            {"paragraph_id": p.pid, "section": p.heading, "in_table": p.in_table, "text": p.text}
            for p in paragraphs[:600]
        ],
        "candidates": candidates,
    }


def _render_manuscript_full(bundle: Dict[str, Any]) -> str:
    lines: List[str] = [f"=== 完整稿件与语境卷宗：{bundle['case_id']} ==="]
    if bundle["file_hashes"]:
        lines.append("\n[冻结输入文件与 SHA-256 核验]")
        for fh in bundle["file_hashes"]:
            status_tag = (
                "匹配" if fh["sha256_match"] is True
                else ("不匹配" if fh["sha256_match"] is False else "已计算")
            )
            lines.append(f"- {fh['file']} | sha256={fh['sha256']} | 核验={status_tag}")

    if bundle["comments"]:
        lines.append("\n[作者与编辑部原生批注 / 锁定要求]")
        for cm in bundle["comments"]:
            lines.append(f"- 批注 #{cm['id']}（{cm['author']}）：{cm['text']}")

    if bundle["tables"]:
        lines.append("\n[正文表格完整内容]")
        for ti, tbl in enumerate(bundle["tables"], start=1):
            for ri, row in enumerate(tbl, start=1):
                lines.append(f"- 表{ti}.行{ri}：{' | '.join(row)}")

    lines.append("\n[候选项锚点清单（零预判偏置，仅提供客观原文与前后邻段）]")
    for c in bundle["candidates"]:
        grp_flag = f"是（归并成员：{', '.join(c['grouped_members'])}）" if c["is_grouped_ordinal"] else "否"
        lines.append(f"### {c['candidate_id']} | 段落={c['paragraph_id']} | 章节={c['section']} | 同段序数归并={grp_flag}")
        lines.append(f"- 高亮片段：{c['highlighted_span']}")
        lines.append(f"- 所在段落：{c['paragraph_text']}")
        if c["group_note"]:
            lines.append(f"- 分组边界说明：{c['group_note']}")
        if c["attached_comments"]:
            cm_str = "；".join(f"#{x['id']}({x['author']}): {x['text']}" for x in c["attached_comments"])
            lines.append(f"- 锚定批注：{cm_str}")
        if c["prev_paragraph"]:
            lines.append(f"- 上一段：{c['prev_paragraph']}")
        if c["next_paragraph"]:
            lines.append(f"- 下一段：{c['next_paragraph']}")

    lines.append("\n[全篇正文段落流（供跨章节与长程语境回查）]")
    used_chars = sum(len(x) + 1 for x in lines)
    for p in bundle["paragraphs"]:
        if p["in_table"]:
            continue
        entry = f"[{p['paragraph_id']} | {p['section']}] {p['text']}"
        if used_chars + len(entry) > MACRO_CONTEXT_CAP_CHARS:
            lines.append("（后文超出 42K 字符窗口已截断；全部候选所在段及邻段已完整列于上方）")
            break
        lines.append(entry)
        used_chars += len(entry) + 1

    return "\n".join(lines) + "\n"


def _render_case_brief(bundle: Dict[str, Any]) -> str:
    contract = bundle.get("output_contract") or {}
    c_pretty = json.dumps(contract, ensure_ascii=False, indent=2) if contract else "{}"
    if len(c_pretty) > 1200:
        c_pretty = c_pretty[:1200] + "\n...（其余字段请核对 /input/case.json）"

    head: List[str] = [
        f"# 语境判别任务简报 — `{bundle['case_id']}`",
        "",
        f"- **材料统计**：正文与表内段落 `{bundle['paragraphs_count']}`、表格 `{bundle['tables_count']}`、批注 `{bundle['comments_count']}`、独立候选 **`{bundle['candidates_count']}`**（须 1-to-1 覆盖）。",
        f"- **审校红线**：只评不改=`{bundle['read_only_mode']}`；仅输出严格二元 `" + '"应修改"' + "` 或 `" + '"应保留"' + "`；严禁输出改写稿。",
        "- **交付契约**：顶层平铺统一五字段（`case_id`、`result`、`evidence`、`status`、`uncertainties`）及全部 `output_contract` 根键，`status` 填 `\"answered\"`，`result.json <= 22,528 B`。",
    ]
    if bundle["file_hashes"]:
        fh0 = bundle["file_hashes"][0]
        head.append(f"- **输入溯源**：`{fh0['file']}`（`sha256={fh0['sha256'][:16]}...`，核验=`{fh0['sha256_match']}`）")
    head.extend(["", "## 原样 `output_contract`", "```json", c_pretty, "```"])

    if bundle["comments"]:
        head.append("## 关键批注摘录")
        head.extend(f"- `#{c['id']}`（{c['author']}）：{c['text'][:140]}" for c in bundle["comments"][:6])

    if bundle["instructions"]:
        inst = bundle["instructions"][:950]
        if len(bundle["instructions"]) > 950:
            inst += "\n*（其余任务说明详见输入目录）*"
        head.extend(["", "## 任务与范围说明", inst])

    head.extend(["", "## 候选编号速览（零预判，完整上下文见 `/app/work/manuscript_full.txt`）"])
    tail = (
        "\n## 下一步动作\n"
        "请完整阅读 `/app/work/manuscript_full.txt`，结合局部邻句、跨章局限与长程命题独立作出二元判断，"
        "随后并行写入 `/app/output/judgment-report.md` 与 `/app/output/result.json`，并运行 `finalize --autofix`。\n"
    )

    used_b = len(("\n".join(head) + "\n").encode("utf-8")) + len(tail.encode("utf-8"))
    for c in bundle["candidates"]:
        grp = "归并序数" if c["is_grouped_ordinal"] else "独立锚点"
        row = f"- `{c['candidate_id']}` | `{c['paragraph_id']}` | {grp} | 「{c['highlighted_span'][:60]}」"
        rb = len((row + "\n").encode("utf-8"))
        if used_b + rb > BRIEF_CAP_BYTES - 120:
            head.append("*（其余候选请见 `/app/work/manuscript_full.txt`）*")
            break
        head.append(row)
        used_b += rb

    rendered = "\n".join(head) + "\n" + tail
    if len(rendered.encode("utf-8")) > BRIEF_CAP_BYTES:
        rendered = rendered.encode("utf-8")[: BRIEF_CAP_BYTES - 24].decode("utf-8", errors="ignore").rstrip() + "\n"
    return rendered


def build_workspace_artifacts(input_target: Path, work_dir: Path) -> Dict[str, Any]:
    """Turn-1 extractor: writes ONLY into /app/work (NEVER pre-writes empty result.json)."""
    bundle = load_case_bundle(input_target)
    work_dir.mkdir(parents=True, exist_ok=True)

    state_txt = json.dumps(bundle, ensure_ascii=False, indent=2) + "\n"
    (work_dir / "extract_state.json").write_text(state_txt, encoding="utf-8", newline="\n")

    full_txt = _render_manuscript_full(bundle)
    (work_dir / "manuscript_full.txt").write_text(full_txt, encoding="utf-8", newline="\n")

    brief_txt = _render_case_brief(bundle)
    (work_dir / "case_brief.md").write_text(brief_txt, encoding="utf-8", newline="\n")

    return {
        "ok": True,
        "case_id": bundle["case_id"],
        "source_files": bundle["source_files"],
        "file_hashes": [
            {"file": h["file"], "sha256_prefix": h["sha256"][:16], "sha256_match": h["sha256_match"]}
            for h in bundle["file_hashes"]
        ],
        "paragraphs_count": bundle["paragraphs_count"],
        "tables_count": bundle["tables_count"],
        "comments_count": bundle["comments_count"],
        "candidates_count": bundle["candidates_count"],
        "candidate_ids": [c["candidate_id"] for c in bundle["candidates"]],
        "read_only_mode": bundle["read_only_mode"],
        "output_contract_keys": list(bundle["output_contract"].keys()),
        "brief_bytes": len(brief_txt.encode("utf-8")),
        "manuscript_full_bytes": len(full_txt.encode("utf-8")),
        "work_files": ["case_brief.md", "manuscript_full.txt", "extract_state.json"],
        "next_step": "并行调用 read_file 读取 /app/work/case_brief.md 与 /app/work/manuscript_full.txt，随后并行直写 /app/output/judgment-report.md 与 /app/output/result.json，再执行 finalize --autofix。",
    }
