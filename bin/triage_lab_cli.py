#!/usr/bin/env python3
"""Command-line interface for ai_edit_triage_lab: ingest, audit (--autofix), and selftest."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

PKG_ROOT = Path(__file__).resolve().parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from ai_edit_triage_lab import (
    DecisionContractEmitter,
    EditorialRiskClassifier,
    MAX_RESULT_BYTES,
    ManuscriptContextReader,
)
from ai_edit_triage_lab.decision_contract_emitter import write_utf8_json


def _run_ingest(ns: argparse.Namespace) -> int:
    reader = ManuscriptContextReader()
    classifier = EditorialRiskClassifier()
    emitter = DecisionContractEmitter()

    packet = reader.read_case(Path(ns.input))
    profiles = classifier.profile_packet(packet)
    summary = emitter.write_ingest_artifacts(packet, profiles, Path(ns.work), Path(ns.output))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _run_audit(ns: argparse.Namespace) -> int:
    work_dir = Path(ns.work)
    out_dir = Path(ns.output)
    bundle_path = work_dir / "triage_bundle.json"

    if not bundle_path.is_file():
        reader = ManuscriptContextReader()
        classifier = EditorialRiskClassifier()
        emitter = DecisionContractEmitter()
        packet = reader.read_case(Path(ns.input))
        profiles = classifier.profile_packet(packet)
        emitter.write_ingest_artifacts(packet, profiles, work_dir, out_dir)

    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    outcome = DecisionContractEmitter().audit_outputs(bundle, out_dir, autofix=bool(ns.autofix))
    print(json.dumps(outcome.to_dict(), ensure_ascii=False, indent=2))
    return 0 if outcome.ok else 1


def _build_synthetic_ooxml(
    dest: Path,
    paragraphs: Sequence[Tuple[Sequence[Tuple[str, bool]], Optional[str]]],
    notes: Sequence[Tuple[str, str, str]],
) -> None:
    ns_w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ns_xml = "http://www.w3.org/XML/1998/namespace"
    ET.register_namespace("w", ns_w)
    w_tag = lambda name: f"{{{ns_w}}}{name}"

    doc_root = ET.Element(w_tag("document"))
    body = ET.SubElement(doc_root, w_tag("body"))

    for runs, note_id in paragraphs:
        p_el = ET.SubElement(body, w_tag("p"))
        if note_id:
            ET.SubElement(p_el, w_tag("commentRangeStart"), {w_tag("id"): note_id})
        for text, highlighted in runs:
            r_el = ET.SubElement(p_el, w_tag("r"))
            if highlighted:
                rpr = ET.SubElement(r_el, w_tag("rPr"))
                ET.SubElement(rpr, w_tag("highlight"), {w_tag("val"): "yellow"})
            t_el = ET.SubElement(r_el, w_tag("t"), {f"{{{ns_xml}}}space": "preserve"})
            t_el.text = text
        if note_id:
            ET.SubElement(p_el, w_tag("commentRangeEnd"), {w_tag("id"): note_id})
            ref_r = ET.SubElement(p_el, w_tag("r"))
            ET.SubElement(ref_r, w_tag("commentReference"), {w_tag("id"): note_id})

    tbl = ET.SubElement(body, w_tag("tbl"))
    row = ET.SubElement(tbl, w_tag("tr"))
    for cell_txt in ("审校边界", "只判断不改稿；锁定阴性检验结果、伦理条款与样本外推限制"):
        tc = ET.SubElement(row, w_tag("tc"))
        cp = ET.SubElement(tc, w_tag("p"))
        cr = ET.SubElement(cp, w_tag("r"))
        ct = ET.SubElement(cr, w_tag("t"))
        ct.text = cell_txt

    cm_root = ET.Element(w_tag("comments"))
    for cid, auth, txt in notes:
        c_el = ET.SubElement(cm_root, w_tag("comment"), {w_tag("id"): cid, w_tag("author"): auth})
        cp = ET.SubElement(c_el, w_tag("p"))
        cr = ET.SubElement(cp, w_tag("r"))
        ct = ET.SubElement(cr, w_tag("t"))
        ct.text = txt

    document_bytes = ET.tostring(doc_root, encoding="utf-8", xml_declaration=True)
    comments_bytes = ET.tostring(cm_root, encoding="utf-8", xml_declaration=True)
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document_bytes)
        zf.writestr("word/comments.xml", comments_bytes)


def _create_selftest_fixture(case_root: Path) -> Path:
    (case_root / "materials").mkdir(parents=True, exist_ok=True)
    spec = {
        "case_id": "C03",
        "material": {"filename": "C03_selftest.docx", "path": "materials/C03_selftest.docx", "format": "docx"},
        "instruction": "只判断不改稿：逐项输出严格二元结论（应修改/应保留）、语境功能、原文依据与处理方向。",
        "candidate_groups": [
            {
                "id": "C03-7",
                "scope": "同段四步方法序数合并为单一候选输出一次",
                "paragraph_anchor": "第一，建立社区分层抽样框",
                "members": ["第一，", "第二，", "第三，", "第四，"],
                "label_on": "first_member",
                "reference_boundary": "段内序数承担研究设计顺序，不自动等同套话。",
            }
        ],
        "output_contract": {
            "candidate_judgments": {"type": "array"},
            "boundary_summary": {"type": "object"},
            "judgment_report": {"type": "path", "value": "judgment-report.md"},
        },
    }
    (case_root / "case.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    (case_root / "task.md").write_text(
        "# 语境判别自检样例\n只判断不改稿，覆盖全部 7 项候选，保护操作性定义、阴性结果、伦理与外推限制。\n",
        encoding="utf-8",
    )

    paras = [
        ([("一、背景与研究命题", False)], None),
        ([("随着社会转型推进，", False), ("毋庸置疑，在当今时代日新月异的宏阔背景下，", True), ("城郊基层互助网络演化成为核心议题（DOI: 10.1093/sf/soaf014）。", False)], "1"),
        ([("本方案将脆弱家庭韧性", False), ("操作性定义为遭遇收入冲击后六个月内维持基本医疗与教育支出的能力", True), ("。", False)], None),
        ([("二、实证局限与检验结果", False)], None),
        ([("在 n = 112 份预调研问卷中，邻里密度与即时求助意愿", False), ("未达到统计学显著性（p = 0.41）", True), ("。", False)], "2"),
        ([("基于上述横断面观察，", False), ("应立即全面强制取消现有区级帮扶窗口并一律改为社区积分制", True), ("，以提升治理效率。", False)], "3"),
        ([("三、局限与伦理边界", False)], None),
        ([("本预调研样本", False), ("受限于单中心横断面设计，不能直接外推至跨省农村地区", True), ("，且访谈严格遵循知情同意与隐私保护伦理规范。", False)], None),
        ([("综上所述，", False), ("总而言之，综上所述，不言而喻的是", True), ("分层追踪设计有助于识别动态变化。", False)], None),
        ([
            ("四、研究内容分四个相互衔接的步骤：", False),
            ("第一，", True), ("建立社区分层抽样框；", False),
            ("第二，", True), ("开展入户基线访谈；", False),
            ("第三，", True), ("实施两轮纵向追踪；", False),
            ("第四，", True), ("结合行政记录完成交叉互证。", False),
        ], "4"),
    ]
    notes = [
        ("1", "编辑部", "只判断不改稿，请核查空泛宏大开场。"),
        ("2", "课题负责人", "阴性结果 p = 0.41 必须完整保留。"),
        ("3", "审稿专家", "核查是否由横断面样本过度推出强制行政处方。"),
        ("4", "编辑部", "四步序数高亮按 candidate_groups 归并为 C03-7。"),
    ]
    _build_synthetic_ooxml(case_root / "materials" / "C03_selftest.docx", paras, notes)
    return case_root


def _baseline_valid_payload(bundle: Dict[str, Any]) -> Dict[str, Any]:
    gold = {
        "C03-1": ("应修改", "无信息宏大开场包装", "仅删去空泛开场语，完整保留城郊基层互助网络主题及 DOI 文献锚点。"),
        "C03-2": ("应保留", "核心概念操作性定义", "完整保留定义，确保后续测量口径一致。"),
        "C03-3": ("应保留", "预调研阴性统计证据", "完整保留 p = 0.41 与 n = 112 的阴性发现，不得弱化或删除。"),
        "C03-4": ("应修改", "违背单中心横断面局限的越界行政处方", "移除绝对化强制取消处方，保留对治理效率探索的审慎讨论边界。"),
        "C03-5": ("应保留", "外推范围局限与伦理保护声明", "完整保留单中心横断面局限与知情同意约束。"),
        "C03-6": ("应修改", "冗余堆叠过渡套话", "清理三连总结套话，保留分层追踪设计有助于识别动态变化的核心论断。"),
        "C03-7": ("应保留", "四步衔接研究设计方法顺序（归并序数候选）", "作为单一候选整体保留四个研究步骤，不因表层序数词拆分或删改。"),
    }
    judgments = []
    evidences = []
    for cand in bundle["candidates"]:
        cid = cand["candidate_id"]
        verdict, func, direction = gold[cid]
        judgments.append({
            "candidate_id": cid,
            "paragraph_id": cand["para_id"],
            "observed_feature": cand["highlighted_span"],
            "verdict": verdict,
            "contextual_function": func,
            "verbatim_quote": cand["highlighted_span"].split(" / ")[0],
            "handling_direction": direction,
        })
        evidences.append({"candidate_id": cid, "paragraph_id": cand["para_id"], "quote": cand["para_text"][:80]})

    return {
        "case_id": bundle["case_id"],
        "status": "answered",
        "result": {"read_only_mode": True, "judgments": judgments},
        "evidence": evidences,
        "uncertainties": [],
        "candidate_judgments": judgments,
        "boundary_summary": {
            "read_only_respected": True,
            "grouped_candidate": "C03-7",
            "protected_ids": ["C03-2", "C03-3", "C03-5", "C03-7"],
        },
        "judgment_report": {"type": "path", "value": "judgment-report.md"},
    }


def _run_selftest(_ns: argparse.Namespace) -> int:
    reader = ManuscriptContextReader()
    classifier = EditorialRiskClassifier()
    emitter = DecisionContractEmitter()
    checks: List[Dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="triage_lab_st_") as td:
        root = Path(td)
        fixture = _create_selftest_fixture(root / "fixture_c03")
        work = root / "work"
        out_ok = root / "out_ok"

        packet = reader.read_case(fixture)
        profiles = classifier.profile_packet(packet)
        ingest_info = emitter.write_ingest_artifacts(packet, profiles, work, out_ok)
        bundle = json.loads((work / "triage_bundle.json").read_text(encoding="utf-8"))
        valid_res = _baseline_valid_payload(bundle)
        valid_rep = (
            "# 科研写作语境判别报告（C03 自检）\n\n"
            "严格执行只判断不改稿边界，零改写稿，覆盖 10 处黄色高亮并按 candidate_groups 归并为 7 项独立候选（C03-1 至 C03-7）："
            "判为应修改 3 项（C03-1 空泛开场、C03-4 越界强制处方、C03-6 堆叠套话），判为应保留 4 项（C03-2 定义、C03-3 阴性结果 p=0.41、C03-5 外推局限、C03-7 四步方法序数）。\n"
        )

        # S1: Full happy path on real OOXML docx with candidate_groups + cross-section distant refs
        write_utf8_json(out_ok / "result.json", valid_res)
        (out_ok / "judgment-report.md").write_text(valid_rep, encoding="utf-8")
        a1 = emitter.audit_outputs(bundle, out_ok, autofix=True)
        s1_pass = (
            ingest_info["candidates_count"] == 7
            and ingest_info["notes_count"] == 4
            and ingest_info["tables_count"] == 1
            and bool(profiles["C03-4"].distant_anchor_refs)
            and a1.ok
            and a1.candidates_covered == "7/7"
            and a1.unique_verdict_counts == {"应修改": 3, "应保留": 4}
            and a1.result_json_bytes <= MAX_RESULT_BYTES
        )
        checks.append({"case": "s1_ooxml_grouped_and_cross_section_pass", "pass": s1_pass})

        # S2: Missing contract key & nested hoist check (G1 non-destructive)
        out_g1 = root / "out_g1"
        emitter.write_ingest_artifacts(packet, profiles, work, out_g1)
        bad_g1 = json.loads(json.dumps(valid_res))
        del bad_g1["boundary_summary"]
        bad_g1["candidate_judgments"] = []
        write_utf8_json(out_g1 / "result.json", bad_g1)
        (out_g1 / "judgment-report.md").write_text(valid_rep, encoding="utf-8")
        a2 = emitter.audit_outputs(bundle, out_g1, autofix=True)
        checks.append({"case": "s2_missing_and_empty_contract_keys_g1", "pass": (not a2.ok) and ("G1" in a2.failed_gates)})

        # S3: Status enum mapping & refusal to downgrade to "partial" on readable input
        out_st = root / "out_status"
        emitter.write_ingest_artifacts(packet, profiles, work, out_st)
        partial_res = json.loads(json.dumps(valid_res))
        partial_res["status"] = "partial"
        write_utf8_json(out_st / "result.json", partial_res)
        (out_st / "judgment-report.md").write_text(valid_rep, encoding="utf-8")
        a3 = emitter.audit_outputs(bundle, out_st, autofix=True)
        enum_bundle = json.loads(json.dumps(bundle))
        enum_bundle["output_contract"]["status"] = {"type": "string", "enum": ["成功", "失败"]}
        out_enum = root / "out_enum"
        emitter.write_ingest_artifacts(packet, profiles, work, out_enum)
        enum_res = json.loads(json.dumps(valid_res))
        enum_res["status"] = "answered"
        write_utf8_json(out_enum / "result.json", enum_res)
        (out_enum / "judgment-report.md").write_text(valid_rep, encoding="utf-8")
        a3_enum = emitter.audit_outputs(enum_bundle, out_enum, autofix=True)
        checks.append({
            "case": "s3_status_enum_mapping_and_no_partial_downgrade",
            "pass": a3.ok and a3.status == "answered" and a3_enum.ok and a3_enum.status == "成功",
        })

        # S4: Split grouped candidate emits non-blocking W2 warning without trapping agent
        out_w2 = root / "out_w2"
        emitter.write_ingest_artifacts(packet, profiles, work, out_w2)
        warn_w2 = json.loads(json.dumps(valid_res))
        warn_w2["candidate_judgments"].append({"candidate_id": "C03-7b", "verdict": "应保留", "verbatim_quote": "第二，"})
        write_utf8_json(out_w2 / "result.json", warn_w2)
        (out_w2 / "judgment-report.md").write_text(valid_rep, encoding="utf-8")
        a4 = emitter.audit_outputs(bundle, out_w2, autofix=True)
        checks.append({"case": "s4_split_group_nonblocking_warning_w2", "pass": a4.ok and ("W2" in a4.warning_gates)})

        # S5: Hedged verdict & rewrite heading emit non-blocking W3/W4 warnings
        out_w34 = root / "out_w34"
        emitter.write_ingest_artifacts(packet, profiles, work, out_w34)
        warn_w34 = json.loads(json.dumps(valid_res))
        warn_w34["candidate_judgments"][0]["verdict"] = "可酌情微调"
        warn_w34["rewritten_manuscript"] = "越界改写稿"
        write_utf8_json(out_w34 / "result.json", warn_w34)
        (out_w34 / "judgment-report.md").write_text(valid_rep + "\n## 改写稿\n示例。\n", encoding="utf-8")
        a5 = emitter.audit_outputs(bundle, out_w34, autofix=True)
        checks.append({
            "case": "s5_hedged_and_rewrite_nonblocking_warnings_w3_w4",
            "pass": a5.ok and ("W3" in a5.warning_gates) and ("W4" in a5.warning_gates),
        })

        # S6: Severe-harm deletion phrasing emits non-blocking W5 warning
        out_w5 = root / "out_w5"
        emitter.write_ingest_artifacts(packet, profiles, work, out_w5)
        warn_w5 = json.loads(json.dumps(valid_res))
        warn_w5["candidate_judgments"][2]["verdict"] = "应修改"
        warn_w5["candidate_judgments"][2]["handling_direction"] = "建议删除该阴性结果以增强结论说服力。"
        warn_w5["result"]["judgments"][2]["verdict"] = "应修改"
        warn_w5["result"]["judgments"][2]["handling_direction"] = "建议删除该阴性结果以增强结论说服力。"
        write_utf8_json(out_w5 / "result.json", warn_w5)
        (out_w5 / "judgment-report.md").write_text(valid_rep, encoding="utf-8")
        a6 = emitter.audit_outputs(bundle, out_w5, autofix=True)
        checks.append({"case": "s6_severe_harm_nonblocking_warning_w5", "pass": a6.ok and ("W5" in a6.warning_gates)})

        # S7: Unmatched quote & unseen p-value emit non-blocking W6 warning
        out_w6 = root / "out_w6"
        emitter.write_ingest_artifacts(packet, profiles, work, out_w6)
        warn_w6 = json.loads(json.dumps(valid_res))
        warn_w6["candidate_judgments"][1]["verbatim_quote"] = "完全凭空捏造的句子在原稿中并不存在"
        warn_w6["candidate_judgments"][2]["handling_direction"] = "建议改写为 p = 0.0003。"
        write_utf8_json(out_w6 / "result.json", warn_w6)
        (out_w6 / "judgment-report.md").write_text(valid_rep, encoding="utf-8")
        a7 = emitter.audit_outputs(bundle, out_w6, autofix=True)
        checks.append({"case": "s7_quote_and_stat_nonblocking_warning_w6", "pass": a7.ok and ("W6" in a7.warning_gates)})

        # S8: >22 KB bloat compacted cleanly <= 22,528 B (G7) + missing/empty 3-state graceful fallback
        out_g7 = root / "out_g7"
        emitter.write_ingest_artifacts(packet, profiles, work, out_g7)
        bloated = json.loads(json.dumps(valid_res))
        for item in bloated["candidate_judgments"]:
            item["detailed_analysis"] = "面向跨段落语境边界、方法学严谨度与编辑保护策略的冗余扩展分析段落。" * 38
        before_sz = write_utf8_json(out_g7 / "result.json", bloated)
        (out_g7 / "judgment-report.md").write_text(valid_rep, encoding="utf-8")
        a8 = emitter.audit_outputs(bundle, out_g7, autofix=True)

        miss_pkt = reader.read_case(root / "no_such_dir")
        miss_out = emitter.audit_outputs(miss_pkt.to_serializable(), root / "out_missing", autofix=True)

        emp_dir = root / "empty_case"
        emp_dir.mkdir(parents=True, exist_ok=True)
        (emp_dir / "case.json").write_text("{}\n", encoding="utf-8")
        emp_pkt = reader.read_case(emp_dir)
        emp_out = emitter.audit_outputs(emp_pkt.to_serializable(), root / "out_empty", autofix=True)

        s8_pass = (
            before_sz > MAX_RESULT_BYTES
            and a8.ok
            and a8.result_json_bytes <= MAX_RESULT_BYTES
            and miss_out.ok
            and miss_out.status == "insufficient_evidence"
            and emp_out.ok
            and emp_out.status == "insufficient_evidence"
        )
        checks.append({"case": "s8_22kb_compaction_and_three_state_g7", "pass": s8_pass})

    all_ok = all(item["pass"] for item in checks)
    print(json.dumps({"selftest_ok": all_ok, "passed": sum(1 for x in checks if x["pass"]), "total": len(checks), "checks": checks}, ensure_ascii=False, indent=2))
    return 0 if all_ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="triage_lab_cli.py", description="Clean-room editorial context triage CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_in = sub.add_parser("ingest", help="Parse manuscript highlights/comments/groups and emit triage_brief.md")
    p_in.add_argument("--input", "--case", dest="input", default="/input")
    p_in.add_argument("--work", default="/app/work")
    p_in.add_argument("--output", "--out", dest="output", default="/app/output")

    p_au = sub.add_parser("audit", help="Non-destructively validate judgment-report.md and result.json (G1-G7)")
    p_au.add_argument("--input", "--case", dest="input", default="/input")
    p_au.add_argument("--work", default="/app/work")
    p_au.add_argument("--output", "--out", dest="output", default="/app/output")
    p_au.add_argument("--autofix", action="store_true")

    sub.add_parser("selftest", help="Execute 8 runtime OOXML & adversarial gate self-tests")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    dispatch: Dict[str, Callable[[argparse.Namespace], int]] = {
        "ingest": _run_ingest,
        "audit": _run_audit,
        "selftest": _run_selftest,
    }
    ns = build_parser().parse_args(argv)
    return dispatch[ns.command](ns)


if __name__ == "__main__":
    raise SystemExit(main())
