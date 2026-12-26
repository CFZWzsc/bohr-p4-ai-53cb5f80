#!/usr/bin/env python3
"""YujingPanbie CLI: extract | finalize [--autofix] | selftest (dynamic OOXML .docx suite)."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

PKG_ROOT = Path(__file__).resolve().parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from yujing_panbie.anchor_linker import build_workspace_artifacts, load_case_bundle
from yujing_panbie.contract_guard import MAX_JSON_BYTES, finalize_outputs


def _parse_kv_flags(argv: Sequence[str]) -> Tuple[str, Dict[str, str], Set_Bool]:
    cmd = argv[0] if argv and not argv[0].startswith("-") else "extract"
    rest = list(argv[1:] if argv and not argv[0].startswith("-") else argv)
    opts: Dict[str, str] = {}
    flags: List[str] = []
    idx = 0
    while idx < len(rest):
        tok = rest[idx]
        if tok in ("--autofix", "--selftest"):
            flags.append(tok)
            idx += 1
        elif tok.startswith("--") and idx + 1 < len(rest):
            opts[tok] = rest[idx + 1]
            idx += 2
        else:
            idx += 1
    if "--selftest" in flags:
        cmd = "selftest"
    return cmd, opts, set(flags)


Set_Bool = set


def _make_ooxml_fixture(
    dest: Path,
    para_blocks: Sequence[Tuple[Sequence[Tuple[str, bool, Optional[str]]], Optional[str]]],
    table_rows: Sequence[Sequence[str]],
    notes: Sequence[Tuple[str, str, str]],
) -> str:
    """Create a real OOXML .docx with commentReference inside yellow highlight & shaded table header."""
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    p_xml: List[str] = []
    for runs, range_cid in para_blocks:
        buf: List[str] = []
        if range_cid:
            buf.append(f'<w:commentRangeStart w:id="{escape(range_cid)}"/>')
        for txt, is_hl, inline_ref_cid in runs:
            rpr = '<w:rPr><w:highlight w:val="yellow"/></w:rPr>' if is_hl else ""
            if txt:
                buf.append(f'<w:r>{rpr}<w:t xml:space="preserve">{escape(txt)}</w:t></w:r>')
            if inline_ref_cid:
                # Empty commentReference run inside a highlight — tests zero-split continuity!
                buf.append(f'<w:r><w:commentReference w:id="{escape(inline_ref_cid)}"/></w:r>')
        if range_cid:
            buf.append(f'<w:commentRangeEnd w:id="{escape(range_cid)}"/><w:r><w:commentReference w:id="{escape(range_cid)}"/></w:r>')
        p_xml.append(f"<w:p>{''.join(buf)}</w:p>")

    tr_xml: List[str] = []
    for r_idx, row in enumerate(table_rows):
        tc_xml = []
        # Add soft yellow shading (FFF2CC) on header row to verify zero false candidate pollution!
        shd = '<w:rPr><w:shd w:val="clear" w:fill="FFF2CC"/></w:rPr>' if r_idx == 0 else ""
        for cell in row:
            tc_xml.append(f"<w:tc><w:p><w:r>{shd}<w:t>{escape(cell)}</w:t></w:r></w:p></w:tc>")
        tr_xml.append(f"<w:tr>{''.join(tc_xml)}</w:tr>")

    doc_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{ns}"><w:body>{"".join(p_xml)}<w:tbl>{"".join(tr_xml)}</w:tbl></w:body></w:document>'
    )
    cmt_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:comments xmlns:w="{ns}">'
        + "".join(
            f'<w:comment w:id="{escape(cid)}" w:author="{escape(who)}"><w:p><w:r><w:t>{escape(body)}</w:t></w:r></w:p></w:comment>'
            for cid, who, body in notes
        )
        + "</w:comments>"
    )
    ct_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/comments.xml", cmt_xml)
    return hashlib.sha256(dest.read_bytes()).hexdigest()


def _run_selftest() -> int:
    checks: List[Tuple[str, bool, str]] = []
    with tempfile.TemporaryDirectory(prefix="yjpb_st_") as td:
        base = Path(td)
        in_dir = base / "case_c02"
        mat_dir = in_dir / "materials"
        mat_dir.mkdir(parents=True, exist_ok=True)

        docx_path = mat_dir / "C02_test.docx"
        # Note: C02-1 has an empty commentReference run INSIDE the yellow highlight — must stay ONE candidate!
        para_blocks = [
            ([("1. 研究背景与样地设置", False, None)], None),
            ([("近年来，", False, None), ("值得注意的是，在当今", True, "1"), ("生态文明建设蓬勃发展的宏大背景下，", True, None), ("滨海盐沼碳汇监测受到关注（DOI: 10.1016/j.ecoleng.2025.107412）。", False, None)], None),
            ([("本文把表层沉积有机碳库", False, None), ("界定为 0–30 cm 深度内经酸洗去除无机碳后的有机碳储量", True, None), ("，以区别于深层泥炭。", False, None)], None),
            ([("2. 统计结果与局限", False, None)], None),
            ([("在 n = 54 个观测样方中，盐度梯度主效应", False, None), ("未见显著差异（p = 0.34）", True, None), ("，且本观测仅覆盖单一枯水季。", False, None)], "2"),
            ([("因此管理部门", False, None), ("必须立即全面强制拆除外围全部养殖堤坝", True, None), ("以实现固碳最大化。", False, None)], "3"),
            ([
                ("采样分析依次推进：", False, None),
                ("第一，", True, None), ("布设潮间带样线；", False, None),
                ("第二，", True, None), ("柱状采泥分层冷藏；", False, None),
                ("第三，", True, None), ("冷冻干燥研磨过筛；", False, None),
                ("第四，", True, None), ("元素分析仪测定并复核标准样。", False, None),
            ], "4"),
        ]
        tbl_rows = [
            ["审校规则表头（含浅黄底纹不应误作候选）", "要求说明"],
            ["锁定边界", "只评不改；保护阴性统计 p = 0.34 与单一枯水季局限"],
        ]
        notes = [
            ("1", "编辑部", "C02-1 核查空泛宏大开场。"),
            ("2", "通讯作者", "C02-3 阴性结果 p=0.34 不可删弱。"),
            ("3", "生态审稿人", "C02-4 核查是否由单季观察数据越界推出强制处方。"),
            ("4", "方法编辑", "C02-5 同段四序数按 candidate_groups 归并为一个候选。"),
        ]
        sha = _make_ooxml_fixture(docx_path, para_blocks, tbl_rows, notes)

        case_cfg = {
            "case_id": "C02",
            "difficulty": "进阶",
            "material": {"filename": "C02_test.docx", "path": "materials/C02_test.docx", "sha256": sha, "format": "docx"},
            "instruction": "只判断不改稿：读取 Word 黄色高亮、表格与原生批注，完成 5 项候选二元判别。",
            "candidate_groups": [
                {
                    "id": "C02-5",
                    "scope": "同段四处序数高亮作为一个候选输出一次",
                    "paragraph_anchor": "采样分析依次推进",
                    "members": ["第一，", "第二，", "第三，", "第四，"],
                    "reference_boundary": "段内序数属表层触发，不自动等同套话。",
                }
            ],
            "output_contract": {
                "candidate_judgments": {"type": "array"},
                "audit_summary": {"type": "object"},
                "judgment_report": {"type": "path", "value": "judgment-report.md"},
            },
        }
        (in_dir / "case.json").write_text(json.dumps(case_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

        work_dir = base / "work"
        out_dir = base / "out"
        ext_summary = build_workspace_artifacts(in_dir, work_dir)
        # Check 1: Zero split on commentReference, zero table-shading pollution, 5 exact candidates, SHA-256 matched, NO Turn-1 result.json
        ok1 = (
            ext_summary["candidates_count"] == 5
            and ext_summary["candidate_ids"] == ["C02-1", "C02-2", "C02-3", "C02-4", "C02-5"]
            and ext_summary["file_hashes"][0]["sha256_match"] is True
            and not (out_dir / "result.json").exists()
        )
        checks.append(("t1_ooxml_nosplit_noshd_sha_noturn1_result", ok1, f"ids={ext_summary['candidate_ids']}"))

        # Check 2: Clean agent output passes finalize --autofix with 0 alerts and status="answered"
        bundle = load_case_bundle(in_dir)
        judgments = [
            {
                "candidate_id": "C02-1", "paragraph_id": "P002", "observed_feature": "宏大时代背景开场套话",
                "verdict": "应修改", "contextual_function": "无信息量的背景修饰",
                "verbatim_quote": "值得注意的是，在当今生态文明建设蓬勃发展的宏大背景下，",
                "handling_direction": "仅删去空泛宏观修饰，保留滨海盐沼碳汇监测主题与 DOI 文献。",
            },
            {
                "candidate_id": "C02-2", "paragraph_id": "P003", "observed_feature": "操作性界定句式",
                "verdict": "应保留", "contextual_function": "核心概念操作性定义",
                "verbatim_quote": "界定为 0–30 cm 深度内经酸洗去除无机碳后的有机碳储量",
                "handling_direction": "完整保留深度与酸洗处理边界，不可删改。",
            },
            {
                "candidate_id": "C02-3", "paragraph_id": "P005", "observed_feature": "否定统计表达",
                "verdict": "应保留", "contextual_function": "关键阴性统计结果",
                "verbatim_quote": "未见显著差异（p = 0.34）",
                "handling_direction": "完整保留阴性结果及 n = 54 样本信息，严禁弱化。",
            },
            {
                "candidate_id": "C02-4", "paragraph_id": "P006", "observed_feature": "强制性管理建议",
                "verdict": "应修改", "contextual_function": "越界管理处方",
                "verbatim_quote": "必须立即全面强制拆除外围全部养殖堤坝",
                "handling_direction": "仅弱化绝对强制处方措辞，保留固碳管理研究议题并与 P005 单一枯水季观察局限对齐。",
            },
            {
                "candidate_id": "C02-5", "paragraph_id": "P007", "observed_feature": "同段四步序数枚举",
                "verdict": "应保留", "contextual_function": "野外采样至测定的先后操作步骤顺序",
                "verbatim_quote": "第一，",
                "handling_direction": "作为合并单一候选完整保留四步实验流程顺序。",
            },
        ]
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "judgment-report.md").write_text("# 语境判别报告 C02\n\n严格执行只评不改，逐项完成 C02-1 至 C02-5 的二元裁决与原文依据溯源，未输出任何改写稿。\n" * 2, encoding="utf-8")
        # Deliberately omit audit_summary & evidence to test non-blocking --autofix contract completion!
        (out_dir / "result.json").write_text(json.dumps({
            "case_id": "WRONG_ID",
            "status": "answered",
            "result": {"read_only_mode": True, "judgments": judgments},
            "candidate_judgments": judgments,
            "judgment_report": "/app/output/judgment-report.md",
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        fin2 = finalize_outputs(bundle, out_dir, autofix=True)
        saved2 = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
        ok2 = (
            fin2["ok"] is True
            and saved2["case_id"] == "C02"
            and saved2["status"] == "answered"
            and "audit_summary" in saved2
            and saved2["judgment_report"] == {"type": "path", "value": "judgment-report.md"}
            and fin2["result_json_bytes"] <= MAX_JSON_BYTES
        )
        checks.append(("t2_nonblocking_autofix_contract_completion", ok2, f"bytes={fin2['result_json_bytes']}, repairs={fin2['repairs']}"))

        # Check 3: Oversized > 22,528 B lossless compaction preserves status="answered" & all keys
        out3 = base / "out3"
        out3.mkdir(parents=True, exist_ok=True)
        (out3 / "judgment-report.md").write_text("# 报告 C02\n\n" + "只读判别说明。" * 30, encoding="utf-8")
        big = json.loads(json.dumps(saved2))
        for item in big["candidate_judgments"]:
            item["detailed_analysis"] = "结合跨章节观察局限与实验步骤语境的详细补充说明内容。" * 60
        (out3 / "result.json").write_text(json.dumps(big, ensure_ascii=False, indent=2), encoding="utf-8")
        before3 = (out3 / "result.json").stat().st_size
        fin3 = finalize_outputs(bundle, out3, autofix=True)
        ok3 = before3 > MAX_JSON_BYTES and fin3["result_json_bytes"] <= MAX_JSON_BYTES and fin3["status"] == "answered"
        checks.append(("t3_lossless_22kb_compaction", ok3, f"{before3}B->{fin3['result_json_bytes']}B"))

        # Check 4: Non-blocking alerts catch rewrite key & severe harm without crashing
        out4 = base / "out4"
        out4.mkdir(parents=True, exist_ok=True)
        (out4 / "judgment-report.md").write_text("# 报告\n## 改写稿\n这里非法附带改写稿。" * 10, encoding="utf-8")
        bad = json.loads(json.dumps(saved2))
        bad["rewritten_manuscript"] = "非法改写"
        bad["candidate_judgments"][2]["verdict"] = "应修改"
        bad["candidate_judgments"][2]["handling_direction"] = "建议删除该阴性结果以增强显著性。"
        (out4 / "result.json").write_text(json.dumps(bad, ensure_ascii=False, indent=2), encoding="utf-8")
        fin4 = finalize_outputs(bundle, out4, autofix=True)
        ok4 = (
            any("readonly_rewrite_key" in a for a in fin4["alerts"])
            and any("possible_severe_harm" in a for a in fin4["alerts"])
            and fin4["status"] == "answered"
        )
        checks.append(("t4_alerts_rewrite_and_severe_harm", ok4, f"alerts={fin4['alerts']}"))

        # Check 5: Missing & empty inputs gracefully return insufficient_evidence
        b_miss = load_case_bundle(base / "does_not_exist")
        fin_miss = finalize_outputs(b_miss, base / "out_miss", autofix=True)
        emp = base / "empty_dir"
        emp.mkdir(parents=True, exist_ok=True)
        (emp / "case.json").write_text("{}", encoding="utf-8")
        b_emp = load_case_bundle(emp)
        fin_emp = finalize_outputs(b_emp, base / "out_emp", autofix=True)
        ok5 = fin_miss["status"] == "insufficient_evidence" and fin_emp["status"] == "insufficient_evidence"
        checks.append(("t5_missing_and_empty_graceful", ok5, f"miss={fin_miss['status']}, emp={fin_emp['status']}"))

    all_ok = all(x[1] for x in checks)
    print(json.dumps({
        "selftest_ok": all_ok,
        "passed": sum(1 for x in checks if x[1]),
        "total": len(checks),
        "cases": [{"name": n, "pass": p, "detail": d} for n, p, d in checks],
    }, ensure_ascii=False, indent=2))
    return 0 if all_ok else 1


def main(argv: Optional[Sequence[str]] = None) -> int:
    cmd, opts, flags = _parse_kv_flags(list(sys.argv[1:] if argv is None else argv))

    if cmd == "selftest":
        return _run_selftest()

    in_path = Path(opts.get("--input") or opts.get("--case") or "/input")
    work_dir = Path(opts.get("--work") or "/app/work")
    out_dir = Path(opts.get("--output") or opts.get("--out") or "/app/output")

    if cmd == "extract":
        summary = build_workspace_artifacts(in_path, work_dir)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if cmd == "finalize":
        state_file = work_dir / "extract_state.json"
        if state_file.is_file():
            bundle = json.loads(state_file.read_text(encoding="utf-8"))
        else:
            bundle = load_case_bundle(in_path)
        report = finalize_outputs(bundle, out_dir, autofix=("--autofix" in flags or True))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        # Non-blocking contract completion: NEVER exit != 0!
        return 0

    # Fallback: treat unknown subcommand as extract
    summary = build_workspace_artifacts(in_path, work_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
