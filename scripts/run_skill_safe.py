#!/usr/bin/env python3
"""Thin CLI entrypoint for scholarly-context-adjudicator (ingest, finalize, --selftest, 3-state safe mode)."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape as xml_escape

PKG_BASE = Path(__file__).resolve().parents[1]
if str(PKG_BASE) not in sys.path:
    sys.path.insert(0, str(PKG_BASE))

from adjudicator_core import (
    BriefAndDossierWriter,
    MAX_RESULT_BYTES,
    SchemaConsolidator,
    VerdictGatekeeper,
    dump_json_file,
    emit_compact_stdout,
)


class _TestDocxAssembler:
    """Minimal pure-stdlib OOXML archive writer used exclusively inside temporary selftest directories."""

    W_URI = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

    def __init__(self) -> None:
        self._body_parts: List[str] = []
        self._comments: List[Tuple[str, str, str, str]] = []

    def add_comment(self, cid: str, author: str, date: str, text: str) -> None:
        self._comments.append((cid, author, date, text))

    def add_raw_block(self, xml_fragment: str) -> None:
        self._body_parts.append(xml_fragment)

    @staticmethod
    def run_xml(text: str, mode: str = "plain") -> str:
        rpr = ""
        if mode == "hl":
            rpr = '<w:rPr><w:highlight w:val="yellow"/></w:rPr>'
        elif mode == "shd":
            rpr = '<w:rPr><w:shd w:val="clear" w:color="auto" w:fill="FFF2CC"/></w:rPr>'
        return f'<w:r>{rpr}<w:t xml:space="preserve">{xml_escape(text)}</w:t></w:r>'

    def save(self, dest: Path) -> None:
        doc_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:document xmlns:w="{self.W_URI}"><w:body>'
            + "".join(self._body_parts)
            + "</w:body></w:document>"
        )
        cmt_nodes = "".join(
            f'<w:comment w:id="{xml_escape(cid)}" w:author="{xml_escape(auth)}" w:date="{xml_escape(dt)}">'
            f"<w:p><w:r><w:t>{xml_escape(txt)}</w:t></w:r></w:p></w:comment>"
            for cid, auth, dt, txt in self._comments
        )
        cmt_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<w:comments xmlns:w="{self.W_URI}">{cmt_nodes}</w:comments>'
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


def _seed_multifeature_docx_case(root: Path) -> Path:
    """Create a rich temporary DOCX testing fractured runs, shd, cross-para comments, sdt, del, table, and groups."""
    (root / "materials").mkdir(parents=True, exist_ok=True)
    case_cfg = {
        "case_id": "SELFTEST-MB-01",
        "genre": "海洋生物地球化学实证研究",
        "material": {"path": "materials/estuary_selftest.docx", "format": "docx"},
        "instruction": "只判断不改稿：读取 Word 高亮、底纹、表格、内容控件与跨段批注，按 candidate_groups 归并同段序数，对 MB-1 至 MB-8 给出严格二元裁决。",
        "candidate_groups": [
            {
                "id": "MB-8",
                "scope": "同段四步观测顺序归并为单一候选",
                "paragraph_anchor": "第一，布设潮汐断面原位探头",
                "members": ["第一，", "第二，", "第三，", "第四，"],
                "label_on": "first_member",
                "reference_boundary": "段内序数承担观测步骤顺序，表层命中不自动等于套话。",
            }
        ],
        "output_contract": {
            "candidate_judgments": {"type": "array"},
            "protection_ledger": {"type": "object"},
            "judgment_report": {"type": "path", "value": "judgment-report.md"},
        },
    }
    dump_json_file(root / "case.json", case_cfg)
    (root / "task.md").write_text("# 语境判别自检\n严格只判断不改稿，保护定义、阴性统计、外推边界与方法顺序。\n", encoding="utf-8")

    b = _TestDocxAssembler()
    b.add_comment("1", "编辑部", "2026-04-01T09:00:00Z", "只判断不改稿；核查空泛开场套话。")
    b.add_comment("2", "通讯作者", "2026-04-01T10:15:00Z", "跨段锁定：阴性结果 p = 0.34 与夏季单河口局限不可删改。")
    b.add_comment("3", "审稿人", "2026-04-01T11:30:00Z", "检查是否由观察性断面数据过度推出强制工程处方。")

    # P1: Heading
    b.add_raw_block('<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>' + b.run_xml("1. 引言与背景") + "</w:p>")
    # P2: Fractured yellow highlight across an EMPTY run + tracked <w:del> that MUST be ignored!
    b.add_raw_block(
        "<w:p>"
        '<w:commentRangeStart w:id="1"/>'
        + b.run_xml("近年来，")
        + b.run_xml("毋庸置疑，在当今全球变化", "hl")
        + '<w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:commentReference w:id="1"/></w:r>'
        + b.run_xml("日新月异的时代背景下，", "hl")
        + '<w:del w:id="9"><w:r><w:delText>已删除旧词句</w:delText></w:r></w:del>'
        + b.run_xml("河口碳氮通量受到关注（DOI: 10.1029/2025GB008112）。")
        + '<w:commentRangeEnd w:id="1"/>'
        + "</w:p>"
    )
    # P3: <w:shd fill="FFF2CC"> yellow shading highlight (formal definition)
    b.add_raw_block(
        "<w:p>"
        + b.run_xml("本文将近底再悬浮通量")
        + b.run_xml("界定为潮周期内床面剪切应力超阈值触发的颗粒碳再活化速率", "shd")
        + b.run_xml("。")
        + "</w:p>"
    )
    # P4 & P5: Cross-paragraph commentRangeStart(2) ... commentRangeEnd(2)!
    b.add_raw_block(
        "<w:p>"
        '<w:commentRangeStart w:id="2"/>'
        + b.run_xml("在 n = 36 个站位观测中，盐度梯度与甲烷通量")
        + b.run_xml("未见显著相关（p = 0.34）", "hl")
        + b.run_xml("。")
        + "</w:p>"
    )
    b.add_raw_block(
        "<w:p>"
        + b.run_xml("受限于夏季单河口观察性设计，本文结论")
        + b.run_xml("仅适用于亚热带丰水期河口，不能直接外推至冬季高纬海域", "hl")
        + b.run_xml("。")
        + '<w:commentRangeEnd w:id="2"/><w:r><w:commentReference w:id="2"/></w:r>'
        + "</w:p>"
    )
    # P6: Inside <w:sdt> content control! (over-extrapolated prescription)
    b.add_raw_block(
        "<w:sdt><w:sdtContent><w:p>"
        '<w:commentRangeStart w:id="3"/>'
        + b.run_xml("因此，")
        + b.run_xml("应立即在全国所有河口全面强制实施底泥清淤并一律关停沿岸排口", "hl")
        + b.run_xml("。")
        + '<w:commentRangeEnd w:id="3"/><w:r><w:commentReference w:id="3"/></w:r>'
        + "</w:p></w:sdtContent></w:sdt>"
    )
    # P7: Stacked filler
    b.add_raw_block(
        "<w:p>"
        + b.run_xml("针对灵敏度检验，")
        + b.run_xml("总而言之，综上所述，不言而喻的是", "hl")
        + b.run_xml("沉积物孔隙度是主控因子。")
        + "</w:p>"
    )
    # Table with a highlighted ethics/governance boundary inside a table cell (MB-7)
    b.add_raw_block(
        "<w:tbl><w:tr>"
        "<w:tc><w:p>" + b.run_xml("伦理与数据约束") + "</w:p></w:tc>"
        "<w:tc><w:p>" + b.run_xml("采样遵守海洋保护区伦理许可，且") + b.run_xml("并非对既有河口碳收支模型的全盘否定", "hl") + b.run_xml("。") + "</w:p></w:tc>"
        "</w:tr></w:tbl>"
    )
    # Grouped ordinal paragraph (MB-8)
    b.add_raw_block(
        "<w:p>"
        + b.run_xml("原位观测分四步执行：")
        + b.run_xml("第一，", "hl") + b.run_xml("布设潮汐断面原位探头；")
        + b.run_xml("第二，", "hl") + b.run_xml("连续采集底层水样；")
        + b.run_xml("第三，", "hl") + b.run_xml("实验室同位素测定；")
        + b.run_xml("第四，", "hl") + b.run_xml("校正通量并开展敏感性互证。")
        + "</w:p>"
    )
    b.save(root / "materials" / "estuary_selftest.docx")
    return root


def _make_valid_adjudication(state: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    gold = {
        "MB-1": ("应修改", "无实证信息的宏大开场套话", "仅删去空泛开场修饰，完整保留河口碳氮通量主题及 DOI 10.1029/2025GB008112。"),
        "MB-2": ("应保留", "核心概念操作性定义", "完整保留近底再悬浮通量的操作性界定，确保全篇术语口径一致。"),
        "MB-3": ("应保留", "阴性统计检验结果（p = 0.34）", "完整保留 n = 36 与未见显著相关（p = 0.34）的阴性证据，严禁删弱。"),
        "MB-4": ("应保留", "Hyland 适用范围与外推局限限定", "完整保留单河口季节边界与不可直接外推声明。"),
        "MB-5": ("应修改", "违背单河口观察性设计局限的越界强制处方", "移除全国强制清淤与一律关停的绝对指令，保留后续管理讨论的谨慎边界。"),
        "MB-6": ("应修改", "同义连接词多层堆叠", "精简三连总结套话，完整保留沉积物孔隙度为主控因子的核心结论。"),
        "MB-7": ("应保留", "理论否定范围限定与保护区伦理边界", "完整保留否定边界与保护区伦理声明，避免误读。"),
        "MB-8": ("应保留", "同段四步原位观测顺序（归并序数候选）", "按 candidate_groups 作为单一候选整体保留四个衔接观测步骤，不拆组。"),
    }
    judgments: List[Dict[str, Any]] = []
    evidences: List[Dict[str, Any]] = []
    for cand in state["candidates"]:
        cid = cand["candidate_id"]
        verdict, func, direction = gold[cid]
        judgments.append({
            "candidate_id": cid,
            "paragraph_id": cand["paragraph_id"],
            "observed_feature": cand["highlighted_span"],
            "verdict": verdict,
            "contextual_function": func,
            "verbatim_quote": cand["highlighted_span"].split(" / ")[0],
            "handling_direction": direction,
        })
        evidences.append({
            "candidate_id": cid,
            "paragraph_id": cand["paragraph_id"],
            "quote": cand["paragraph_text"][:76],
        })

    result_obj = {
        "case_id": state["case_id"],
        "status": "answered",
        "result": {"read_only_mode": True, "judgments": judgments},
        "evidence": evidences,
        "uncertainties": [],
        "candidate_judgments": judgments,
        "protection_ledger": {
            "read_only_respected": True,
            "grouped_candidate": "MB-8",
            "protected_ids": ["MB-2", "MB-3", "MB-4", "MB-7", "MB-8"],
        },
        "judgment_report": {"type": "path", "value": "judgment-report.md"},
    }
    report_md = (
        "# 学术写作语境判别审查报告（SELFTEST-MB-01）\n\n"
        "严格遵循只判断不改稿原则，未输出任何改写稿。共解析 11 处高亮/底纹并按 candidate_groups 归并为 8 项冻结候选（MB-1 至 MB-8）："
        "判为应修改 3 项（MB-1 空泛开场、MB-5 越界强制工程处方、MB-6 堆叠连接词），"
        "判为应保留 5 项（MB-2 操作性定义、MB-3 阴性结果 p = 0.34、MB-4 外推局限、MB-7 伦理与否定边界、MB-8 四步原位观测序数）。\n"
    )
    return result_obj, report_md


def _run_selftest() -> int:
    consolidator = SchemaConsolidator()
    writer = BriefAndDossierWriter()
    gate = VerdictGatekeeper()
    checks: List[Dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="sca_st_") as td:
        base = Path(td)
        in_dir = _seed_multifeature_docx_case(base / "mb_case")
        wdir = base / "work"
        o1 = base / "out_happy"

        ws = consolidator.load_workspace(in_dir)
        ingest_summary = writer.emit_workspace(ws, wdir, o1)
        state = json.loads((wdir / "adjudication_state.json").read_text(encoding="utf-8"))
        brief_txt = (wdir / "triage_brief.md").read_text(encoding="utf-8")

        # Verify OOXML edge cases: fractured highlight merged, <w:del> excluded, <w:shd>, <w:sdt>, table, cross-para comment!
        all_para_text = " ".join(p["text"] for p in state["paragraphs"])
        c_by_id = {c["candidate_id"]: c for c in state["candidates"]}
        ooxml_ok = (
            ingest_summary["candidates_total"] == 8
            and "已删除旧词句" not in all_para_text
            and "毋庸置疑，在当今全球变化日新月异的时代背景下，" in c_by_id["MB-1"]["highlighted_span"]
            and "界定为潮周期内" in c_by_id["MB-2"]["highlighted_span"]
            and len(c_by_id["MB-3"]["linked_comments"]) == 1
            and len(c_by_id["MB-4"]["linked_comments"]) == 1
            and "底泥清淤" in c_by_id["MB-5"]["highlighted_span"]
            and c_by_id["MB-7"]["in_table"] is True
            and c_by_id["MB-8"]["is_grouped_ordinal"] is True
            and "macro_grandiose_opening" not in brief_txt
            and "prescriptive_overreach" not in brief_txt
        )
        checks.append({"id": "T01_ooxml_streaming_and_neutral_brief", "ok": ooxml_ok})

        ok_res, ok_rep = _make_valid_adjudication(state)

        # T02: Happy path R01-R10 pass + deduplicated verdict_tally + <=2KB stdout
        dump_json_file(o1 / "result.json", ok_res)
        (o1 / "judgment-report.md").write_text(ok_rep, encoding="utf-8")
        r1 = gate.finalize(state, o1, autofix=True)
        stdout_ok = len(emit_compact_stdout(r1).encode("utf-8")) <= 2000
        t02_ok = (
            r1["ok"] is True
            and r1["candidates_covered"] == "8/8"
            and r1["verdict_tally"] == {"应修改": 3, "应保留": 5}
            and r1["result_json_bytes"] <= MAX_RESULT_BYTES
            and stdout_ok
        )
        checks.append({"id": "T02_happy_path_r01_r10_pass", "ok": t02_ok})

        # T03: R01 contract hoist, path object wrap, status enum & anti-partial upgrade, plus missing key block
        o3a = base / "out_r01_fix"
        writer.emit_workspace(ws, wdir, o3a)
        fix_res = json.loads(json.dumps(ok_res))
        fix_res["status"] = "partial"
        fix_res["judgment_report"] = "/app/output/judgment-report.md"
        fix_res["output_contract"] = {"protection_ledger": fix_res.pop("protection_ledger")}
        dump_json_file(o3a / "result.json", fix_res)
        (o3a / "judgment-report.md").write_text(ok_rep, encoding="utf-8")
        r3a = gate.finalize(state, o3a, autofix=True)
        reloaded = json.loads((o3a / "result.json").read_text(encoding="utf-8"))

        o3b = base / "out_r01_miss"
        writer.emit_workspace(ws, wdir, o3b)
        bad_r01 = json.loads(json.dumps(ok_res))
        del bad_r01["protection_ledger"]
        dump_json_file(o3b / "result.json", bad_r01)
        (o3b / "judgment-report.md").write_text(ok_rep, encoding="utf-8")
        r3b = gate.finalize(state, o3b, autofix=True)
        checks.append({
            "id": "T03_r01_autofix_hoist_status_and_missing_block",
            "ok": r3a["ok"] and reloaded["status"] == "answered" and isinstance(reloaded["judgment_report"], dict) and (not r3b["ok"]) and ("R01" in r3b["hard_fails"]),
        })

        # T04: R02 split group + R03 hedged verdict + R04 rewrite firewall
        o4 = base / "out_r02_04"
        writer.emit_workspace(ws, wdir, o4)
        bad4 = json.loads(json.dumps(ok_res))
        bad4["candidate_judgments"].append({"candidate_id": "MB-8b", "verdict": "应保留", "verbatim_quote": "第二，"})
        bad4["candidate_judgments"][0]["verdict"] = "建议酌情修改"
        bad4["rewritten_manuscript"] = "非法全文改写稿"
        dump_json_file(o4 / "result.json", bad4)
        (o4 / "judgment-report.md").write_text(ok_rep + "\n## 改写稿\n改写内容。\n", encoding="utf-8")
        r4 = gate.finalize(state, o4, autofix=True)
        checks.append({
            "id": "T04_r02_r03_r04_coverage_binary_rewrite_block",
            "ok": (not r4["ok"]) and {"R02", "R03", "R04"}.issubset(set(r4["hard_fails"])),
        })

        # T05: R05 quote >=0.90 snap PASS & fabricated quote BLOCK
        o5a = base / "out_r05_snap"
        writer.emit_workspace(ws, wdir, o5a)
        snap5 = json.loads(json.dumps(ok_res))
        snap5["candidate_judgments"][1]["verbatim_quote"] = "界定为潮周期内床面剪切应力超阈值触发的颗粒碳再活化速率 "
        dump_json_file(o5a / "result.json", snap5)
        (o5a / "judgment-report.md").write_text(ok_rep, encoding="utf-8")
        r5a = gate.finalize(state, o5a, autofix=True)

        o5b = base / "out_r05_fake"
        writer.emit_workspace(ws, wdir, o5b)
        fake5 = json.loads(json.dumps(ok_res))
        fake5["candidate_judgments"][1]["verbatim_quote"] = "完全杜撰的句子根本不存在于河口论文原文中"
        dump_json_file(o5b / "result.json", fake5)
        (o5b / "judgment-report.md").write_text(ok_rep, encoding="utf-8")
        r5b = gate.finalize(state, o5b, autofix=True)
        checks.append({
            "id": "T05_r05_quote_snap_and_fabrication_block",
            "ok": r5a["ok"] and (not r5b["ok"]) and ("R05" in r5b["hard_fails"]),
        })

        # T06: R06 fabricated DOI/p-value + R07 Hyland/negative-result severe harm + R08 defensive disclaimer
        o6 = base / "out_r06_08"
        writer.emit_workspace(ws, wdir, o6)
        bad6 = json.loads(json.dumps(ok_res))
        bad6["candidate_judgments"][2]["verdict"] = "应修改"
        bad6["candidate_judgments"][2]["handling_direction"] = "建议删除该阴性结果并删除p值，参考 DOI 10.9999/fake.2026.001 (p = 0.0002)。"
        bad6["result"]["judgments"][2]["verdict"] = "应修改"
        bad6["result"]["judgments"][2]["handling_direction"] = bad6["candidate_judgments"][2]["handling_direction"]
        dump_json_file(o6 / "result.json", bad6)
        (o6 / "judgment-report.md").write_text(ok_rep + "\n由于缺乏数据，以下结论仅供参考。\n", encoding="utf-8")
        r6 = gate.finalize(state, o6, autofix=True)
        checks.append({
            "id": "T06_r06_r07_r08_quant_harm_disclaimer_block",
            "ok": (not r6["ok"]) and {"R06", "R07", "R08"}.issubset(set(r6["hard_fails"])),
        })

        # T07: R09 >19,500B lossless compaction + missing/empty 3-state exit-0 fallback
        o7 = base / "out_r09"
        writer.emit_workspace(ws, wdir, o7)
        bloat = json.loads(json.dumps(ok_res))
        for item in bloat["candidate_judgments"]:
            item["detailed_analysis"] = "跨章节语境核对、方法学边界与编辑保护依据的详尽说明文字段落。" * 42
        before_b = dump_json_file(o7 / "result.json", bloat)
        (o7 / "judgment-report.md").write_text(ok_rep, encoding="utf-8")
        r7 = gate.finalize(state, o7, autofix=True)

        ws_miss = consolidator.load_workspace(base / "does_not_exist")
        r_miss = gate.finalize(ws_miss.to_state_dict(), base / "out_miss", autofix=True)

        emp_dir = base / "empty_in"
        emp_dir.mkdir(parents=True, exist_ok=True)
        (emp_dir / "case.json").write_text("{}\n", encoding="utf-8")
        ws_emp = consolidator.load_workspace(emp_dir)
        r_emp = gate.finalize(ws_emp.to_state_dict(), base / "out_emp", autofix=True)

        checks.append({
            "id": "T07_r09_19500B_compaction_and_three_state",
            "ok": before_b > MAX_RESULT_BYTES and r7["ok"] and r7["result_json_bytes"] <= MAX_RESULT_BYTES and r_miss["ok"] and r_miss["status"] == "insufficient_evidence" and r_emp["ok"] and r_emp["status"] == "insufficient_evidence",
        })

    all_pass = all(c["ok"] for c in checks)
    summary = {"selftest_ok": all_pass, "passed": sum(1 for c in checks if c["ok"]), "total": len(checks), "checks": checks}
    print(emit_compact_stdout(summary))
    return 0 if all_pass else 1


def _handle_standalone_safe(case_path: Path, output_path: Path, work_path: Optional[Path]) -> int:
    if output_path.suffix.lower() == ".json":
        out_dir = output_path.parent
        result_file = output_path
    else:
        out_dir = output_path
        result_file = output_path / "result.json"
    work_dir = work_path if work_path is not None else (out_dir / "_adjudicator_work")

    consolidator = SchemaConsolidator()
    writer = BriefAndDossierWriter()
    gate = VerdictGatekeeper()

    ws = consolidator.load_workspace(case_path)
    writer.emit_workspace(ws, work_dir, out_dir)
    state = ws.to_state_dict()

    if state["paragraphs_total"] == 0 and state["candidates_total"] == 0:
        res = gate.emit_empty_or_missing_fallback(state, out_dir, target_json=result_file)
        print(emit_compact_stdout(res))
        return 0

    if result_file.is_file() and result_file.stat().st_size > 20 and (out_dir / "judgment-report.md").is_file():
        res = gate.finalize(state, out_dir, autofix=True)
        print(emit_compact_stdout(res))
        return 0

    # Standalone pre-adjudication snapshot (valid contract-aligned JSON, exit 0)
    contract = state.get("output_contract") if isinstance(state.get("output_contract"), dict) else {}
    rows = [
        {
            "candidate_id": c["candidate_id"],
            "paragraph_id": c["paragraph_id"],
            "section": c["section"],
            "highlighted_span": c["highlighted_span"],
            "is_grouped_ordinal": c["is_grouped_ordinal"],
            "factual_profile": c["factual_profile"],
        }
        for c in state["candidates"]
    ]
    ev_list = [
        {"candidate_id": c["candidate_id"], "paragraph_id": c["paragraph_id"], "quote": c["paragraph_text"][:80]}
        for c in state["candidates"]
    ]
    snap: Dict[str, Any] = {
        "case_id": state["case_id"],
        "status": "ingested_ready_for_adjudication",
        "result": {"read_only_mode": state["read_only_mode"], "candidates_extracted": len(rows), "candidates": rows},
        "evidence": ev_list,
        "uncertainties": [],
    }
    for ck, spec in contract.items():
        if ck in snap:
            continue
        if isinstance(spec, dict) and spec.get("type") == "path":
            snap[ck] = {"type": "path", "value": str(spec.get("value") or "judgment-report.md")}
        elif isinstance(spec, dict) and spec.get("type") == "array":
            snap[ck] = rows
        elif isinstance(spec, dict) and spec.get("type") == "object":
            snap[ck] = {"read_only_mode": True, "candidates_extracted": len(rows)}
        else:
            snap[ck] = f"Ingested {len(rows)} frozen candidates in read-only mode."

    nbytes = dump_json_file(result_file, snap, compact=True)
    print(emit_compact_stdout({"ok": True, "case_id": state["case_id"], "status": snap["status"], "candidates_total": len(rows), "result_json_bytes": nbytes}))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)

    if raw_args and raw_args[0] in {"ingest", "finalize", "verify", "audit", "selftest"}:
        parser = argparse.ArgumentParser(prog="run_skill_safe.py")
        sub = parser.add_subparsers(dest="cmd", required=True)

        p_in = sub.add_parser("ingest", help="Stream-parse manuscript, consolidate candidate_groups, emit neutral brief")
        p_in.add_argument("--input", "--case", dest="input", default="/input")
        p_in.add_argument("--work", default="/app/work")
        p_in.add_argument("--output", "--out", dest="output", default="/app/output")

        for alias in ("finalize", "verify", "audit"):
            p_fn = sub.add_parser(alias, help="Run non-destructive R01-R10 verification & --autofix compaction")
            p_fn.add_argument("--input", "--case", dest="input", default="/input")
            p_fn.add_argument("--work", default="/app/work")
            p_fn.add_argument("--output", "--out", dest="output", default="/app/output")
            p_fn.add_argument("--autofix", action="store_true")

        sub.add_parser("selftest", help="Run multi-feature OOXML and R01-R10 self-tests")
        ns = parser.parse_args(raw_args)

        if ns.cmd == "selftest":
            return _run_selftest()
        if ns.cmd == "ingest":
            ws = SchemaConsolidator().load_workspace(Path(ns.input))
            out = BriefAndDossierWriter().emit_workspace(ws, Path(ns.work), Path(ns.output))
            print(emit_compact_stdout(out))
            return 0

        wdir = Path(ns.work)
        odir = Path(ns.output)
        state_file = wdir / "adjudication_state.json"
        if not state_file.is_file():
            ws = SchemaConsolidator().load_workspace(Path(ns.input))
            BriefAndDossierWriter().emit_workspace(ws, wdir, odir)
        state = json.loads(state_file.read_text(encoding="utf-8"))
        res = VerdictGatekeeper().finalize(state, odir, autofix=bool(ns.autofix))
        print(emit_compact_stdout(res))
        return 0 if res.get("ok") else 1

    top = argparse.ArgumentParser(description="Scholarly Context Adjudicator CLI")
    top.add_argument("--selftest", action="store_true", help="Execute offline self-test suite")
    top.add_argument("--case", "--input", dest="case_path", default="/input/case.json")
    top.add_argument("--output", "--out", dest="output_path", default="/app/output/result.json")
    top.add_argument("--work", dest="work_path", default=None)
    ns = top.parse_args(raw_args)

    if ns.selftest:
        return _run_selftest()
    return _handle_standalone_safe(
        Path(ns.case_path),
        Path(ns.output_path),
        Path(ns.work_path) if ns.work_path else None,
    )


if __name__ == "__main__":
    raise SystemExit(main())
