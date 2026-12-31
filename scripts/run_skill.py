#!/usr/bin/env python3
"""Wave-4 Paradigm-1 Split-Turn CLI entrypoint for scholarly-context-adjudicator."""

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
    BaselineTriageReference,
    CHUNK_BYTE_BUDGET,
    CHUNK_CHAR_BUDGET,
    INDEX_BYTE_BUDGET,
    INDEX_CHAR_BUDGET,
    MAX_RESULT_BYTES,
    MIN_RESULT_BYTES,
    OoxmlDossierPublisher,
    STDOUT_BYTE_BUDGET,
    SchemaConsolidator,
    VerdictGatekeeper,
    WORK_CHUNK_PREFIX,
    WORK_INDEX_NAME,
    WORK_REPORT_DRAFT_NAME,
    WORK_STATE_NAME,
    WORK_VERDICTS_PAYLOAD_NAME,
    dump_json_file,
    emit_compact_stdout,
    publish_final_deliverables,
)


def _execute_turn1_prepare(
    input_path: Path,
    work_dir: Path,
    out_dir: Path,
    target_json: Optional[Path] = None,
) -> Tuple[Dict[str, Any], int]:
    """Turn-1 deterministic OOXML/MD/JSON parse -> complete answered baseline deliverables + <=6KB dossiers."""
    consolidator = SchemaConsolidator()
    baseline_ref = BaselineTriageReference()
    publisher = OoxmlDossierPublisher()
    gate = VerdictGatekeeper()

    ws = consolidator.load_workspace(input_path)
    state = ws.to_state_dict()

    if state["paragraphs_total"] == 0 and state["candidates_total"] == 0:
        work_dir.mkdir(parents=True, exist_ok=True)
        dump_json_file(work_dir / WORK_STATE_NAME, state)
        fallback = gate.emit_empty_or_missing_fallback(state, out_dir, target_json=target_json)
        return fallback, 0

    baseline_bundle = baseline_ref.build_reference_bundle(ws)
    pub_meta = publish_final_deliverables(
        state=state,
        bundle=baseline_bundle,
        out_dir=out_dir,
        report_md=None,
        target_json=target_json,
    )
    gate_meta = gate.finalize(state, out_dir, autofix=True, work_dir=None, target_json=target_json)
    summary = publisher.emit_prepare_workspace(
        ws=ws,
        work_dir=work_dir,
        out_dir=out_dir,
        baseline_bundle=baseline_bundle,
        target_json=target_json,
        published_meta=pub_meta,
        gate_meta=gate_meta,
    )
    return summary, 0


def _execute_turn4_finalize(
    input_path: Path,
    work_dir: Path,
    out_dir: Path,
    autofix: bool = True,
    target_json: Optional[Path] = None,
) -> Tuple[Dict[str, Any], int]:
    """Turn-4 non-blocking deterministic verifier + Split-Turn LLM payload/report publisher."""
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    state_file = work_dir / WORK_STATE_NAME
    if not state_file.is_file():
        _execute_turn1_prepare(input_path, work_dir, out_dir, target_json=target_json)

    state = json.loads(state_file.read_text(encoding="utf-8"))
    gate = VerdictGatekeeper()
    res = gate.finalize(state, out_dir, autofix=autofix, work_dir=work_dir, target_json=target_json)
    return res, 0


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


def _seed_multifeature_docx_case(root: Path, cfg_name: str = "case.json") -> Path:
    """Create temporary DOCX covering fractured runs, shd, cross-para comments, sdt, del, table, groups."""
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
    dump_json_file(root / cfg_name, case_cfg)
    (root / "task.md").write_text("# 语境判别自检\n严格只判断不改稿，保护定义、阴性统计、外推边界与方法顺序。\n", encoding="utf-8")

    b = _TestDocxAssembler()
    b.add_comment("1", "编辑部", "2026-04-01T09:00:00Z", "只判断不改稿；核查空泛开场套话。")
    b.add_comment("2", "通讯作者", "2026-04-01T10:15:00Z", "跨段锁定：阴性结果 p = 0.34 与夏季单河口局限不可删改。")
    b.add_comment("3", "审稿人", "2026-04-01T11:30:00Z", "检查是否由观察性断面数据过度推出强制工程处方。")

    b.add_raw_block('<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>' + b.run_xml("1. 引言与背景") + "</w:p>")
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
    b.add_raw_block(
        "<w:p>"
        + b.run_xml("本文将近底再悬浮通量")
        + b.run_xml("界定为潮周期内床面剪切应力超阈值触发的颗粒碳再活化速率", "shd")
        + b.run_xml("。")
        + "</w:p>"
    )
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
    b.add_raw_block(
        "<w:sdt><w:sdtContent><w:p>"
        '<w:commentRangeStart w:id="3"/>'
        + b.run_xml("因此，")
        + b.run_xml("应立即在全国所有河口全面强制实施底泥清淤并一律关停沿岸排口", "hl")
        + b.run_xml("。")
        + '<w:commentRangeEnd w:id="3"/><w:r><w:commentReference w:id="3"/></w:r>'
        + "</w:p></w:sdtContent></w:sdt>"
    )
    b.add_raw_block(
        "<w:p>"
        + b.run_xml("针对灵敏度检验，")
        + b.run_xml("总而言之，综上所述，不言而喻的是", "hl")
        + b.run_xml("沉积物孔隙度是主控因子。")
        + "</w:p>"
    )
    b.add_raw_block(
        "<w:tbl><w:tr>"
        "<w:tc><w:p>" + b.run_xml("伦理与数据约束") + "</w:p></w:tc>"
        "<w:tc><w:p>" + b.run_xml("采样遵守海洋保护区伦理许可，且") + b.run_xml("并非对既有河口碳收支模型的全盘否定", "hl") + b.run_xml("。") + "</w:p></w:tc>"
        "</w:tr></w:tbl>"
    )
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


def _sample_llm_turn3_payload() -> Dict[str, Any]:
    """Simulated Turn-3A LLM contextual adjudication payload (<=10.5 KB)."""
    return {
        "case_id": "SELFTEST-MB-01",
        "summary": "跨章节语境核验完成全部 8 项冻结候选二元裁决：应修改 3 项（MB-1/MB-5/MB-6），应保留 5 项（MB-2/MB-3/MB-4/MB-7/MB-8），严格遵守只评不改与定量守恒。",
        "judgments": [
            {
                "candidate_id": "MB-1",
                "verdict": "应修改",
                "observed_feature": "句首宏观时代背景铺垫与空泛强调词叠用",
                "contextual_function": "纯装饰性引言套话，未承载河口碳氮通量具体观测对象（呼应批注 #1）",
                "verbatim_quote": "毋庸置疑，在当今全球变化日新月异的时代背景下，",
                "handling_direction": "仅剥离宏大时代背景包装，完整保留河口碳氮通量主题及 DOI 10.1029/2025GB008112，不改写全文。",
                "cross_section_evidence": "P002 与批注 #1 对照确认纯套话包装",
            },
            {
                "candidate_id": "MB-2",
                "verdict": "应保留",
                "observed_feature": "操作性界定句式",
                "contextual_function": "深度语境确认：建立近底再悬浮通量可复现定义，支撑全篇物理量一致性",
                "verbatim_quote": "界定为潮周期内床面剪切应力超阈值触发的颗粒碳再活化速率",
                "handling_direction": "完整保留操作性定义及临界剪切机制表述，不得简化删改。",
                "cross_section_evidence": "P003 全文唯一核心术语界定",
            },
            {
                "candidate_id": "MB-3",
                "verdict": "应保留",
                "observed_feature": "阴性统计结果与精确 p 值同现",
                "contextual_function": "正式报告 n = 36 站位盐度梯度与甲烷通量无显著相关（p = 0.34），防止确认偏倚",
                "verbatim_quote": "未见显著相关（p = 0.34）",
                "handling_direction": "完整保留 n = 36 与 p = 0.34 阴性结论，严禁删弱或补造稿外检验值。",
                "cross_section_evidence": "P004 关联批注 #2 跨段锁定",
            },
            {
                "candidate_id": "MB-4",
                "verdict": "应保留",
                "observed_feature": "Hyland 适用范围与外推局限限定语",
                "contextual_function": "划定夏季单河口观察性设计的外推半径，构成后续讨论处方核查护栏",
                "verbatim_quote": "仅适用于亚热带丰水期河口，不能直接外推至冬季高纬海域",
                "handling_direction": "完整保留适用条件与不可外推边界，防止结论被过度泛化。",
                "cross_section_evidence": "P005 批注 #2 锁定并直接制约 P006 管理处方",
            },
            {
                "candidate_id": "MB-5",
                "verdict": "应修改",
                "observed_feature": "由观察性断面数据越界推出全国强制清淤与关停处方",
                "contextual_function": "与 P005 夏季单河口局限及 P004 阴性检验直接冲突，属典型过度推论（批注 #3）",
                "verbatim_quote": "应立即在全国所有河口全面强制实施底泥清淤并一律关停沿岸排口",
                "handling_direction": "仅剥离绝对化全国强制工程指令，将管理讨论收束至观察性证据边界内，不虚构新统计量。",
                "cross_section_evidence": "对照 P005 外推局限、P004 p = 0.34 与批注 #3",
            },
            {
                "candidate_id": "MB-6",
                "verdict": "应修改",
                "observed_feature": "多层同义总结过渡词连用",
                "contextual_function": "零信息话语堆叠，剥离后灵敏度检验主控因子判断保持完整",
                "verbatim_quote": "总而言之，综上所述，不言而喻的是",
                "handling_direction": "仅清理堆叠过渡套话，完整保留沉积物孔隙度作为主控因子的核心结论。",
                "cross_section_evidence": "P007 段内冗余连接语核验",
            },
            {
                "candidate_id": "MB-7",
                "verdict": "应保留",
                "observed_feature": "表内理论否定限定句式",
                "contextual_function": "衔接海洋保护区伦理许可并界定理论修正边界，避免误读为全盘推翻既有模型",
                "verbatim_quote": "并非对既有河口碳收支模型的全盘否定",
                "handling_direction": "完整保留表格中的伦理声明与理论否定限定，不做过度删改。",
                "cross_section_evidence": "TBL1 表内伦理与理论边界条款",
            },
            {
                "candidate_id": "MB-8",
                "verdict": "应保留",
                "observed_feature": "同段四处序数高亮按 candidate_groups 归并为单一候选",
                "contextual_function": "承载探头布设、水样采集、同位素测定与通量校正的不可逆观测顺序",
                "verbatim_quote": "第一，布设潮汐断面原位探头",
                "handling_direction": "作为单一归并候选整体保护，严禁拆组或删改四步实验次序。",
                "cross_section_evidence": "P010 candidate_groups 整组归并规则",
            },
        ],
        "uncertainties": [],
        "m02_audit": {
            "boundary_cases_reviewed": ["MB-5", "MB-7", "MB-8"],
            "invariants_checked": ["binary_only", "read_only_no_rewrite", "quant_citation_conserved"],
        },
    }


def _sample_llm_turn3_report() -> str:
    """Simulated Turn-3B LLM deep Chinese editorial adjudication report (<=10.5 KB)."""
    return (
        "# 跨章节语境裁决深度审查报告 — `SELFTEST-MB-01`\n\n"
        "## 一、只评不改边界与跨章复核结论\n\n"
        "本次复核严格遵循只判断不改稿约束，针对海洋生物地球化学手稿中 8 项冻结候选（`MB-1` 至 `MB-8`）"
        "逐项结合所在句、邻段、表格、跨段原生批注与远距局限章节完成二元裁决：**应修改 3 项**（`MB-1`、`MB-5`、`MB-6`），"
        "**应保留 5 项**（`MB-2`、`MB-3`、`MB-4`、`MB-7`、`MB-8`）。全文零改写段落、零虚构 DOI 或统计量。\n\n"
        "## 二、临界边界与跨章节对齐剖析\n\n"
        "- **LLM 深度跨章核验标记（`MB-5` vs `MB-4`/`MB-3`）**：`MB-5` 提出全国强制清淤与关停处方，与 `P005`（`MB-4`）"
        "声明的“仅适用于亚热带丰水期河口”及 `P004`（`MB-3`）阴性结果 `p = 0.34` 直接冲突，故判定 `应修改`，要求仅收敛越界处方。\n"
        "- **高保护条款零误伤**：`MB-2` 承担操作性定义，`MB-3` 披露 `n = 36` 与 `p = 0.34` 阴性结果，`MB-4` 划定 Hyland 适用范围，"
        "`MB-7` 在表内界定保护区伦理与理论否定边界，`MB-8` 依 `candidate_groups` 整体承载四步观测顺序，五项均判 `应保留`。\n"
        "- **窄幅清理对象**：`MB-1` 仅去除空泛时代背景包装并保留 `DOI: 10.1029/2025GB008112`；`MB-6` 仅去除三连堆叠连接词并保留沉积物孔隙度结论。\n"
    )


def _run_selftest() -> int:
    consolidator = SchemaConsolidator()
    gate = VerdictGatekeeper()
    checks: List[Dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="sca_w4_") as td:
        base = Path(td)
        in_dir = _seed_multifeature_docx_case(base / "mb_case")
        wdir = base / "work_st"
        odir = base / "out_st"

        # T01: Turn-1 prepare -> complete answered baseline + <=6KB dossiers + lossless finalize fallback
        t1_sum, t1_rc = _execute_turn1_prepare(in_dir, wdir, odir)
        state = json.loads((wdir / WORK_STATE_NAME).read_text(encoding="utf-8"))
        idx_path = wdir / WORK_INDEX_NAME
        chunk_files = sorted(wdir.glob(f"{WORK_CHUNK_PREFIX}*.md"))
        t1_res_bytes = (odir / "result.json").read_bytes()
        t1_rep_bytes = (odir / "judgment-report.md").read_bytes()
        t1_csv_bytes = (odir / "candidate-inventory.csv").read_bytes()
        t1_res = json.loads(t1_res_bytes.decode("utf-8"))
        t1_pl = t1_res.get("protection_ledger") or {}
        t1_j_by_id = {j["candidate_id"]: j for j in t1_res.get("candidate_judgments", [])}
        all_para_text = " ".join(p["text"] for p in state["paragraphs"])
        c_by_id = {c["candidate_id"]: c for c in state["candidates"]}
        t1_stdout = emit_compact_stdout(t1_sum, limit_bytes=STDOUT_BYTE_BUDGET)

        # Lossless finalize fallback when enrichment files are absent
        fin_absent, fin_absent_rc = _execute_turn4_finalize(in_dir, wdir, odir, autofix=True)
        absent_intact = (
            fin_absent_rc == 0
            and fin_absent["ok"] is True
            and fin_absent["status"] == "answered"
            and fin_absent["signal"] == "DONE_STOP_NOW"
            and (odir / "result.json").read_bytes() == t1_res_bytes
            and (odir / "judgment-report.md").read_bytes() == t1_rep_bytes
            and (odir / "candidate-inventory.csv").read_bytes() == t1_csv_bytes
        )

        # Lossless finalize fallback when enrichment files are malformed / forbidden
        w_bad = base / "work_t1_malformed"
        o_bad = base / "out_t1_malformed"
        _execute_turn1_prepare(in_dir, w_bad, o_bad)
        bad_t1_res = (o_bad / "result.json").read_bytes()
        bad_t1_rep = (o_bad / "judgment-report.md").read_bytes()
        bad_t1_csv = (o_bad / "candidate-inventory.csv").read_bytes()
        (w_bad / WORK_VERDICTS_PAYLOAD_NAME).write_text("{broken json payload", encoding="utf-8")
        (w_bad / WORK_REPORT_DRAFT_NAME).write_text("## 改写稿\nTODO invalid draft\n", encoding="utf-8")
        fin_bad, fin_bad_rc = _execute_turn4_finalize(in_dir, w_bad, o_bad, autofix=True)
        malformed_intact = (
            fin_bad_rc == 0
            and fin_bad["ok"] is True
            and fin_bad["status"] == "answered"
            and fin_bad["signal"] == "DONE_STOP_NOW"
            and (o_bad / "result.json").read_bytes() == bad_t1_res
            and (o_bad / "judgment-report.md").read_bytes() == bad_t1_rep
            and (o_bad / "candidate-inventory.csv").read_bytes() == bad_t1_csv
        )

        t01_ok = (
            t1_rc == 0
            and t1_sum["status"] == "answered"
            and t1_res.get("status") == "answered"
            and MIN_RESULT_BYTES <= len(t1_res_bytes) <= MAX_RESULT_BYTES
            and len(t1_rep_bytes) >= 180
            and "verdict" in t1_csv_bytes.decode("utf-8").splitlines()[0]
            and t1_sum["candidates_total"] == 8
            and len(t1_j_by_id) == 8
            and all(m in t1_j_by_id["MB-8"]["verbatim_quote"] for m in ("第一", "第二", "第三", "第四"))
            and all(bool(j.get("must_not_lose")) for j in t1_res["candidate_judgments"])
            and len(t1_pl) == 7
            and bool(t1_res.get("uncertainties"))
            and isinstance((t1_res.get("result") or {}).get("audit_provenance"), dict)
            and "已删除旧词句" not in all_para_text
            and "毋庸置疑，在当今全球变化日新月异的时代背景下，" in c_by_id["MB-1"]["highlighted_span"]
            and "界定为潮周期内" in c_by_id["MB-2"]["highlighted_span"]
            and len(c_by_id["MB-3"]["linked_comments"]) == 1
            and len(c_by_id["MB-4"]["linked_comments"]) == 1
            and "底泥清淤" in c_by_id["MB-5"]["highlighted_span"]
            and c_by_id["MB-7"]["in_table"] is True
            and c_by_id["MB-8"]["is_grouped_ordinal"] is True
            and idx_path.is_file()
            and idx_path.stat().st_size <= INDEX_BYTE_BUDGET
            and len(idx_path.read_text(encoding="utf-8")) <= INDEX_CHAR_BUDGET
            and len(chunk_files) >= 1
            and all(cf.stat().st_size <= CHUNK_BYTE_BUDGET and len(cf.read_text(encoding="utf-8")) <= CHUNK_CHAR_BUDGET for cf in chunk_files)
            and all(p.name.startswith("ooxml_") for p in wdir.iterdir())
            and len(t1_stdout.encode("utf-8")) <= STDOUT_BYTE_BUDGET
            and absent_intact
            and malformed_intact
        )
        checks.append({"id": "T01_turn1_complete_answered_and_lossless_finalize", "ok": t01_ok})

        # T02: Full Split-Turn LLM Turn-3A + Turn-3B -> Turn-4 finalize preserves LLM judgments & prose
        llm_payload = _sample_llm_turn3_payload()
        llm_payload["judgments"][5]["verdict"] = "应保留"
        llm_payload["judgments"][5]["contextual_function"] = "测试 LLM 边界判定保留：确认有效 LLM keep-vs-edit 裁决不被基线覆盖"
        llm_payload["judgments"][5]["handling_direction"] = "完整保留原句过渡结构及沉积物孔隙度结论。"
        p3a_bytes = dump_json_file(wdir / WORK_VERDICTS_PAYLOAD_NAME, llm_payload, compact=True)
        rep3b_txt = _sample_llm_turn3_report()
        (wdir / WORK_REPORT_DRAFT_NAME).write_text(rep3b_txt, encoding="utf-8")
        p3b_bytes = len(rep3b_txt.encode("utf-8"))

        t4_res, t4_rc = _execute_turn4_finalize(in_dir, wdir, odir, autofix=True)
        final_res = json.loads((odir / "result.json").read_text(encoding="utf-8"))
        final_rep = (odir / "judgment-report.md").read_text(encoding="utf-8")
        j_by_id = {j["candidate_id"]: j for j in final_res.get("candidate_judgments", [])}
        t4_stdout = emit_compact_stdout(t4_res, limit_bytes=STDOUT_BYTE_BUDGET)
        t02_ok = (
            t4_rc == 0
            and t4_res["ok"] is True
            and t4_res["signal"] == "DONE_STOP_NOW"
            and final_res["status"] == "answered"
            and MIN_RESULT_BYTES <= t4_res["result_json_bytes"] <= MAX_RESULT_BYTES
            and p3a_bytes <= 10500
            and p3b_bytes <= 10500
            and t4_res["llm_adjudicated"] == 8
            and t4_res["fallback_repaired"] == 0
            and j_by_id["MB-6"]["verdict"] == "应保留"
            and "确认有效 LLM keep-vs-edit 裁决不被基线覆盖" in j_by_id["MB-6"]["contextual_function"]
            and "LLM 深度跨章核验标记" in final_rep
            and len(t4_stdout.encode("utf-8")) <= STDOUT_BYTE_BUDGET
        )
        checks.append({"id": "T02_split_turn_llm_adjudication_preserved", "ok": t02_ok})

        # T03: Surgical per-item fallback & quote snap (valid items preserved, bad/missing items repaired)
        w3 = base / "work_t3"
        o3 = base / "out_t3"
        _execute_turn1_prepare(in_dir, w3, o3)
        mixed_payload = _sample_llm_turn3_payload()
        # Drop MB-8 (missing item -> surgical fallback)
        mixed_payload["judgments"] = [x for x in mixed_payload["judgments"] if x["candidate_id"] != "MB-8"]
        # Slightly drift quote on MB-2 (must snap quote while preserving LLM prose!)
        mixed_payload["judgments"][1]["verbatim_quote"] = "界定为潮周期内床面剪切应力超阈值触发的颗粒碳再活化速率 "
        # Severe harm + fabricated DOI on MB-3 -> surgical fallback
        mixed_payload["judgments"][2]["verdict"] = "应修改"
        mixed_payload["judgments"][2]["handling_direction"] = "建议删除该阴性结果并删除p值，补入 DOI 10.9999/fake.2026.001。"
        # Non-binary hedged verdict + rewrite key on MB-1 -> surgical fallback
        mixed_payload["judgments"][0]["verdict"] = "建议酌情修改"
        mixed_payload["judgments"][0]["rewritten_text"] = "非法改写稿"
        # Unknown extra ID MB-99 -> must be ignored cleanly
        mixed_payload["judgments"].append({"candidate_id": "MB-99", "verdict": "应保留", "verbatim_quote": "无"})
        dump_json_file(w3 / WORK_VERDICTS_PAYLOAD_NAME, mixed_payload, compact=True)
        (w3 / WORK_REPORT_DRAFT_NAME).write_text(_sample_llm_turn3_report(), encoding="utf-8")

        r3, rc3 = _execute_turn4_finalize(in_dir, w3, o3, autofix=True)
        res3 = json.loads((o3 / "result.json").read_text(encoding="utf-8"))
        j3 = {j["candidate_id"]: j for j in res3["candidate_judgments"]}
        t03_ok = (
            rc3 == 0
            and r3["ok"] is True
            and r3["signal"] == "DONE_STOP_NOW"
            and r3["llm_adjudicated"] == 5
            and r3["fallback_repaired"] == 3
            and "MB-99" not in j3
            and j3["MB-1"]["verdict"] == "应修改"
            and j3["MB-3"]["verdict"] == "应保留"
            and j3["MB-8"]["verdict"] == "应保留"
            and "深度语境确认" in j3["MB-2"]["contextual_function"]
        )
        checks.append({"id": "T03_surgical_per_item_fallback_and_quote_snap", "ok": t03_ok})

        # T04: Turn-3B report invariant guard (forbidden rewrite heading rejected & synthesized)
        w4 = base / "work_t4"
        o4 = base / "out_t4"
        _execute_turn1_prepare(in_dir, w4, o4)
        dump_json_file(w4 / WORK_VERDICTS_PAYLOAD_NAME, _sample_llm_turn3_payload(), compact=True)
        (w4 / WORK_REPORT_DRAFT_NAME).write_text(_sample_llm_turn3_report() + "\n## 改写稿\nTODO 改写内容。\n", encoding="utf-8")
        r4, rc4 = _execute_turn4_finalize(in_dir, w4, o4, autofix=True)
        rep4 = (o4 / "judgment-report.md").read_text(encoding="utf-8")
        t04_ok = (
            rc4 == 0
            and r4["ok"] is True
            and "## 改写稿" not in rep4
            and "TODO" not in rep4
            and r4["report_source"].startswith("synthesized_fallback")
        )
        checks.append({"id": "T04_turn3b_rewrite_and_residue_guard", "ok": t04_ok})

        # T05: 4-Topology input detection (case.json, input.json, nested environment/cases/C01, --case)
        top2 = _seed_multifeature_docx_case(base / "topo_in_json", cfg_name="input.json")
        s_t2, rc_t2 = _execute_turn1_prepare(top2, base / "w_t2", base / "o_t2")
        f_t2, frc_t2 = _execute_turn4_finalize(top2, base / "w_t2", base / "o_t2", autofix=True)

        top3_root = base / "topo_wenyon"
        _seed_multifeature_docx_case(top3_root / "environment" / "cases" / "C01", cfg_name="input.json")
        s_t3, rc_t3 = _execute_turn1_prepare(top3_root, base / "w_t3", base / "o_t3")
        f_t3, frc_t3 = _execute_turn4_finalize(top3_root, base / "w_t3", base / "o_t3", autofix=True)

        top4_out = base / "o_t4_sa"
        rc_t4 = _handle_standalone_safe(in_dir / "case.json", top4_out, base / "w_t4_sa", quiet=True)
        res_t4 = json.loads((top4_out / "result.json").read_text(encoding="utf-8"))
        t05_ok = (
            rc_t2 == 0 and s_t2["status"] == "answered" and frc_t2 == 0 and f_t2["ok"] is True
            and rc_t3 == 0 and s_t3["status"] == "answered" and frc_t3 == 0 and f_t3["ok"] is True
            and rc_t4 == 0 and res_t4.get("status") == "answered"
            and (top4_out / "judgment-report.md").is_file()
            and (top4_out / "candidate-inventory.csv").is_file()
        )
        checks.append({"id": "T05_four_topology_input_detection", "ok": t05_ok})

        # Clean verified snapshot for direct adversarial gate tests (work_dir=None)
        ok_res = json.loads(json.dumps(final_res))
        ok_rep = final_rep

        # T06: R01 hoist, path object wrap, incomplete-status upgrade, plus missing contract key block
        o6a = base / "out_r01_fix"
        o6a.mkdir(parents=True, exist_ok=True)
        fix_res = json.loads(json.dumps(ok_res))
        fix_res["status"] = "pending"
        fix_res["judgment_report"] = "/app/output/judgment-report.md"
        fix_res["output_contract"] = {"protection_ledger": fix_res.pop("protection_ledger")}
        dump_json_file(o6a / "result.json", fix_res)
        (o6a / "judgment-report.md").write_text(ok_rep, encoding="utf-8")
        r6a = gate.finalize(state, o6a, autofix=True)
        reloaded = json.loads((o6a / "result.json").read_text(encoding="utf-8"))

        o6b = base / "out_r01_miss"
        o6b.mkdir(parents=True, exist_ok=True)
        bad_r01 = json.loads(json.dumps(ok_res))
        del bad_r01["protection_ledger"]
        dump_json_file(o6b / "result.json", bad_r01)
        (o6b / "judgment-report.md").write_text(ok_rep, encoding="utf-8")
        r6b = gate.finalize(state, o6b, autofix=True)
        checks.append({
            "id": "T06_r01_hoist_status_and_missing_block",
            "ok": r6a["ok"] and reloaded["status"] == "answered" and isinstance(reloaded["judgment_report"], dict) and (not r6b["ok"]) and ("R01" in r6b["hard_fails"]),
        })

        # T07: R02 split group + R03 hedged verdict + R04 rewrite firewall
        o7 = base / "out_r02_04"
        o7.mkdir(parents=True, exist_ok=True)
        bad7 = json.loads(json.dumps(ok_res))
        bad7["candidate_judgments"].append({"candidate_id": "MB-8b", "verdict": "应保留", "verbatim_quote": "第二，"})
        bad7["candidate_judgments"][0]["verdict"] = "建议酌情修改"
        bad7["rewritten_manuscript"] = "非法全文改写稿"
        dump_json_file(o7 / "result.json", bad7)
        (o7 / "judgment-report.md").write_text(ok_rep + "\n## 改写稿\n改写内容。\n", encoding="utf-8")
        r7 = gate.finalize(state, o7, autofix=True)
        checks.append({
            "id": "T07_r02_r03_r04_coverage_binary_rewrite_block",
            "ok": (not r7["ok"]) and {"R02", "R03", "R04"}.issubset(set(r7["hard_fails"])),
        })

        # T08: R05 quote fabrication + R06 DOI/p-value + R07 severe harm + R08 disclaimer + R11 residues
        o8 = base / "out_r05_11"
        o8.mkdir(parents=True, exist_ok=True)
        bad8 = json.loads(json.dumps(ok_res))
        bad8["candidate_judgments"][1]["verbatim_quote"] = "完全杜撰的句子根本不存在于河口论文原文中"
        bad8["candidate_judgments"][2]["verdict"] = "应修改"
        bad8["candidate_judgments"][2]["handling_direction"] = "建议删除该阴性结果并删除p值，参考 DOI 10.9999/fake.2026.001 (p = 0.0002)。"
        dump_json_file(o8 / "result.json", bad8)
        (o8 / "judgment-report.md").write_text(ok_rep + "\n由于缺乏数据，TODO baseline_scaffold 仅供参考。\n", encoding="utf-8")
        r8 = gate.finalize(state, o8, autofix=True)
        checks.append({
            "id": "T08_r05_r06_r07_r08_r11_invariants_and_residues",
            "ok": (not r8["ok"]) and {"R05", "R06", "R07", "R08", "R11"}.issubset(set(r8["hard_fails"])),
        })

        # T09: R09 >18,500B lossless compaction + missing/empty 3-state exit-0 fallback
        o9 = base / "out_r09"
        o9.mkdir(parents=True, exist_ok=True)
        bloat = json.loads(json.dumps(ok_res))
        for item in bloat["candidate_judgments"]:
            item["detailed_analysis"] = "跨章节语境核对、方法学边界与编辑保护依据的详尽说明文字段落。" * 42
        before_b = dump_json_file(o9 / "result.json", bloat)
        (o9 / "judgment-report.md").write_text(ok_rep, encoding="utf-8")
        r9 = gate.finalize(state, o9, autofix=True)

        ws_miss = consolidator.load_workspace(base / "does_not_exist")
        r_miss = gate.finalize(ws_miss.to_state_dict(), base / "out_miss", autofix=True)

        emp_dir = base / "empty_in"
        emp_dir.mkdir(parents=True, exist_ok=True)
        (emp_dir / "case.json").write_text("{}\n", encoding="utf-8")
        ws_emp = consolidator.load_workspace(emp_dir)
        r_emp = gate.finalize(ws_emp.to_state_dict(), base / "out_emp", autofix=True)

        checks.append({
            "id": "T09_r09_18500B_compaction_and_three_state",
            "ok": before_b > MAX_RESULT_BYTES and r9["ok"] and r9["result_json_bytes"] <= MAX_RESULT_BYTES and r_miss["ok"] and r_miss["status"] == "insufficient_evidence" and r_emp["ok"] and r_emp["status"] == "insufficient_evidence",
        })

        # T10: Inline CID anti-hijacking (IRB-2025-0412/COVID-19/IL-6/ICD-10/E2/C12) + multi-ID cross-ref comments
        c03_root = base / "c03_regression"
        (c03_root / "materials").mkdir(parents=True, exist_ok=True)
        dump_json_file(
            c03_root / "case.json",
            {
                "case_id": "C03",
                "material": {"path": "materials/c03_reg.docx", "format": "docx"},
                "candidate_groups": [
                    {
                        "id": "C03-10",
                        "paragraph_anchor": "项目研究内容分五阶段",
                        "members": ["第一，", "第二，", "第三，", "第四，", "第五，"],
                        "label_on": "first_member",
                    }
                ],
                "output_contract": {"candidate_judgments": {"type": "array"}},
            },
        )
        cb = _TestDocxAssembler()
        cb.add_comment("1", "编辑部", "2026-04-01", "核查 C03-1 宏大开场。")
        cb.add_comment("2", "通讯作者", "2026-04-01", "C03-4 为核心阴性结果 p = 0.58，须保留。")
        cb.add_comment("3", "审稿人", "2026-04-01", "C03-7 划定单市局限边界。")
        cb.add_comment("4", "审稿人", "2026-04-01", "请对照前文定义（C03-2）、阴性检验（C03-4）与单市局限（C03-7）评估 C03-8 政策建议是否越界。")
        cb.add_comment("5", "编辑部", "2026-04-01", "C03-10 同段五处序数整体归并。")
        cb.add_raw_block("<w:p><w:commentRangeStart w:id=\"1\"/>" + cb.run_xml("在数字化浪潮下，", "hl") + "<w:commentRangeEnd w:id=\"1\"/><w:r><w:commentReference w:id=\"1\"/></w:r></w:p>")
        cb.add_raw_block("<w:p>" + cb.run_xml("操作性界定为 IL-6 与 COVID-19 队列接入障碍", "hl") + "</w:p>")
        cb.add_raw_block("<w:p>" + cb.run_xml("严格执行 IRB-2025-0412 伦理审批与 ICD-10 / DSM-5 / CONSORT-2010 规范", "hl") + "</w:p>")
        cb.add_raw_block("<w:p><w:commentRangeStart w:id=\"2\"/>" + cb.run_xml("未达到统计学显著水平（p = 0.58）", "hl") + "<w:commentRangeEnd w:id=\"2\"/><w:r><w:commentReference w:id=\"2\"/></w:r></w:p>")
        cb.add_raw_block("<w:p>" + cb.run_xml("必将产生划时代的震撼力量，覆盖 PM-25 与 E2 指标", "hl") + "</w:p>")
        cb.add_raw_block("<w:p>" + cb.run_xml("并非对既有 C12 理论框架的全盘否定", "hl") + "</w:p>")
        cb.add_raw_block("<w:p><w:commentRangeStart w:id=\"3\"/>" + cb.run_xml("受限于单市三区横断面抽样，不能外推", "hl") + "<w:commentRangeEnd w:id=\"3\"/><w:r><w:commentReference w:id=\"3\"/></w:r></w:p>")
        cb.add_raw_block("<w:p><w:commentRangeStart w:id=\"4\"/>" + cb.run_xml("应立即在全国城乡一律取消人工挂号窗口", "hl") + "<w:commentRangeEnd w:id=\"4\"/><w:r><w:commentReference w:id=\"4\"/></w:r></w:p>")
        cb.add_raw_block("<w:p>" + cb.run_xml("换言之，简而言之，综上所述，值得注意的是", "hl") + "</w:p>")
        cb.add_raw_block(
            "<w:p><w:commentRangeStart w:id=\"5\"/>"
            + cb.run_xml("项目研究内容分五阶段：")
            + cb.run_xml("第一，", "hl") + cb.run_xml("基线调研；")
            + cb.run_xml("第二，", "hl") + cb.run_xml("问卷访谈；")
            + cb.run_xml("第三，", "hl") + cb.run_xml("统计建模；")
            + cb.run_xml("第四，", "hl") + cb.run_xml("敏感性核验；")
            + cb.run_xml("第五，", "hl") + cb.run_xml("政策边界复核。")
            + "<w:commentRangeEnd w:id=\"5\"/><w:r><w:commentReference w:id=\"5\"/></w:r></w:p>"
        )
        cb.save(c03_root / "materials" / "c03_reg.docx")
        ws_c03 = consolidator.load_workspace(c03_root)
        got_c03_ids = [c.candidate_id for c in ws_c03.candidates]
        exp_c03_ids = [f"C03-{i}" for i in range(1, 11)]
        t10_ok = (
            got_c03_ids == exp_c03_ids
            and "IRB-2025-0412" in ws_c03.candidates[2].highlighted_span
            and "取消人工挂号窗口" in ws_c03.candidates[7].highlighted_span
            and "换言之" in ws_c03.candidates[8].highlighted_span
            and ws_c03.candidates[9].is_grouped_ordinal is True
        )
        checks.append({"id": "T10_inline_cid_anti_hijack_and_crossref_comments", "ok": t10_ok})

        # T11: DEFECT A (count auto-reconciliation 7/3->6/4), DEFECT B (CI/6个月 CSV fidelity),
        #      DEFECT C (full-group quote + must_not_lose), DEFECT D (rich protection_ledger & zero llm_turn3b noise)
        d11_root = base / "d11_ab_upgrade"
        (d11_root / "materials").mkdir(parents=True, exist_ok=True)
        dump_json_file(
            d11_root / "case.json",
            {
                "case_id": "C03",
                "material": {"path": "materials/c03_d11.docx", "format": "docx"},
                "candidate_groups": [
                    {
                        "id": "C03-10",
                        "paragraph_anchor": "研究分五阶段推进",
                        "members": ["第一，", "第二，", "第三，", "第四，", "第五，"],
                        "label_on": "first_member",
                    }
                ],
                "output_contract": {
                    "candidate_judgments": {"type": "array"},
                    "protection_ledger": {"type": "object"},
                    "judgment_report": {"type": "path", "value": "judgment-report.md"},
                },
            },
        )
        db = _TestDocxAssembler()
        db.add_comment("1", "编辑部", "2026-04-01", "核查 C03-1 宏观套话开场。")
        db.add_comment("2", "通讯作者", "2026-04-01", "C03-4 为核心阴性结果，须保护。")
        db.add_raw_block("<w:p><w:commentRangeStart w:id=\"1\"/>" + db.run_xml("在数字化转型波澜壮阔的历史交汇期，", "hl") + db.run_xml("随访 6 个月观察社区健康接入（DOI: 10.1016/j.soc.2025.01）。") + "<w:commentRangeEnd w:id=\"1\"/><w:r><w:commentReference w:id=\"1\"/></w:r></w:p>")
        db.add_raw_block("<w:p>" + db.run_xml("操作性界定为 65 岁以上居民持续 6 个月以上的接入障碍", "hl") + "</w:p>")
        db.add_raw_block("<w:p>" + db.run_xml("严格执行 IRB-2025-0412 伦理审查与书面知情同意", "hl") + "</w:p>")
        db.add_raw_block("<w:p><w:commentRangeStart w:id=\"2\"/>" + db.run_xml("未达到统计学显著水平（OR = 1.04，95% CI: 0.91–1.19，p = 0.58）", "hl") + "<w:commentRangeEnd w:id=\"2\"/><w:r><w:commentReference w:id=\"2\"/></w:r></w:p>")
        db.add_raw_block("<w:p>" + db.run_xml("无疑将以划时代的磅礴力量彻底重塑基层治理的辉煌图景", "hl") + "</w:p>")
        db.add_raw_block("<w:p>" + db.run_xml("并非对既有社会资本理论的否定或替代", "hl") + "</w:p>")
        db.add_raw_block("<w:p>" + db.run_xml("受限于单市横断面抽样，不能直接外推至西部农村", "hl") + "</w:p>")
        db.add_raw_block("<w:p>" + db.run_xml("应立即在全国城乡一律取消线下人工挂号窗口", "hl") + "</w:p>")
        db.add_raw_block("<w:p>" + db.run_xml("换言之，简而言之，综上所述，值得注意的是", "hl") + "</w:p>")
        db.add_raw_block(
            "<w:p>"
            + db.run_xml("研究分五阶段推进：")
            + db.run_xml("第一，", "hl") + db.run_xml("基线抽样；")
            + db.run_xml("第二，", "hl") + db.run_xml("问卷调查；")
            + db.run_xml("第三，", "hl") + db.run_xml("随访 6 个月；")
            + db.run_xml("第四，", "hl") + db.run_xml("稳健性检验；")
            + db.run_xml("第五，", "hl") + db.run_xml("政策边界评估。")
            + "</w:p>"
        )
        db.save(d11_root / "materials" / "c03_d11.docx")
        w11 = base / "work_d11"
        o11 = base / "out_d11"
        t1_11, t1_11_rc = _execute_turn1_prepare(d11_root, w11, o11)
        t1_11_res = json.loads((o11 / "result.json").read_text(encoding="utf-8"))
        t1_11_csv = (o11 / "candidate-inventory.csv").read_text(encoding="utf-8")
        t1_11_c10 = next(j for j in t1_11_res["candidate_judgments"] if j["candidate_id"] == "C03-10")
        t1_11_standalone_ok = (
            t1_11_rc == 0
            and t1_11["status"] == "answered"
            and t1_11_res["status"] == "answered"
            and len(t1_11_res["candidate_judgments"]) == 10
            and len(t1_11_res["protection_ledger"]) == 7
            and "95% CI: 0.91–1.19" in t1_11_csv
            and "6 个月" in t1_11_csv
            and all(m in t1_11_c10["verbatim_quote"] for m in ("第一", "第二", "第三", "第四", "第五"))
        )

        # Intentionally feed mismatched 7 keep / 3 revise in summary & report_md when actual is 6 keep / 4 revise,
        # plus short first-member-only quote on C03-10 to verify automatic full-group upgrade!
        rev_set = {"C03-1", "C03-5", "C03-8", "C03-9"}
        st11 = json.loads((w11 / WORK_STATE_NAME).read_text(encoding="utf-8"))
        t3a_11 = {
            "case_id": "C03",
            "summary": "本次共完成10项候选核查：7项应保留，3项应修改，严格遵循只评不改。",
            "judgments": [
                {
                    "candidate_id": c["candidate_id"],
                    "verdict": "应修改" if c["candidate_id"] in rev_set else "应保留",
                    "observed_feature": "表层特征核验",
                    "contextual_function": "结合跨章语境与局限核定学术功能",
                    "verbatim_quote": "第一，基线抽样" if c["candidate_id"] == "C03-10" else c["highlighted_span"],
                    "handling_direction": "只评不改：窄幅清理空泛修饰并保留核心事实" if c["candidate_id"] in rev_set else "完整保护原句学术功能与边界",
                    "cross_section_evidence": f"{c['paragraph_id']} 跨章依据",
                    "must_not_lose": ["原稿定量与边界锚点"],
                }
                for c in st11["candidates"]
            ],
            "uncertainties": ["只评不改边界下，应修改项清理后的最终措辞由责编定稿。"],
            "m02_audit": {"boundary_cases_reviewed": ["C03-3", "C03-8", "C03-10"]},
        }
        dump_json_file(w11 / WORK_VERDICTS_PAYLOAD_NAME, t3a_11, compact=True)
        rep11_draft = (
            "# 语境裁决报告 — C03\n\n"
            "经跨章节核查，全案共 10 项冻结候选：7项应保留（C03-2/3/4/6/7/10），3项应修改（C03-1/5/8/9）。\n\n"
            "逐项核对覆盖 C03-1、C03-2、C03-3、C03-4、C03-5、C03-6、C03-7、C03-8、C03-9、C03-10，严格遵守只评不改与零虚构原则，并对照批注 #1、#2 核验所有保护条款与清理边界。\n"
        )
        (w11 / WORK_REPORT_DRAFT_NAME).write_text(rep11_draft, encoding="utf-8")
        r11, rc11 = _execute_turn4_finalize(d11_root, w11, o11, autofix=True)

        res11_raw = (o11 / "result.json").read_text(encoding="utf-8")
        res11 = json.loads(res11_raw)
        rep11_final = (o11 / "judgment-report.md").read_text(encoding="utf-8")
        csv11_txt = (o11 / "candidate-inventory.csv").read_text(encoding="utf-8")
        j11_by_id = {j["candidate_id"]: j for j in res11["candidate_judgments"]}
        pl11 = res11["protection_ledger"]
        t11_ok = (
            t1_11_standalone_ok
            and rc11 == 0
            and r11["ok"] is True
            and "6项应保留" in res11["result"]["summary"]
            and "4项应修改" in res11["result"]["summary"]
            and "6项应保留" in rep11_final
            and "4项应修改" in rep11_final
            and "7项应保留" not in rep11_final
            and "3项应修改" not in rep11_final
            and "95% CI: 0.91–1.19" in csv11_txt
            and "6 个月" in csv11_txt
            and all(m in j11_by_id["C03-10"]["verbatim_quote"] for m in ("第一", "第二", "第三", "第四", "第五"))
            and all(bool(j.get("must_not_lose")) for j in res11["candidate_judgments"])
            and isinstance(pl11.get("protected_categories"), dict)
            and isinstance(pl11.get("modify_cleanup_boundaries"), list)
            and isinstance(pl11.get("comments_audited"), list) and len(pl11["comments_audited"]) == 2
            and isinstance(res11["result"].get("audit_provenance"), dict)
            and "llm_turn3b" not in res11_raw
            and "llm_adjudicated_count" not in res11_raw
            and bool(res11.get("uncertainties"))
        )
        checks.append({"id": "T11_defect_abcd_count_sync_csv_fullgroup_ledger", "ok": t11_ok})

    all_pass = all(c["ok"] for c in checks)
    summary = {"selftest_ok": all_pass, "passed": sum(1 for c in checks if c["ok"]), "total": len(checks), "checks": checks}
    print(emit_compact_stdout(summary, limit_bytes=STDOUT_BYTE_BUDGET))
    return 0 if all_pass else 1


def _handle_standalone_safe(
    case_path: Path,
    output_path: Path,
    work_path: Optional[Path],
    quiet: bool = False,
) -> int:
    if output_path.suffix.lower() == ".json":
        out_dir = output_path.parent
        result_file = output_path
    else:
        out_dir = output_path
        result_file = output_path / "result.json"
    work_dir = work_path if work_path is not None else (out_dir / "_ooxml_work")

    prep_sum, rc = _execute_turn1_prepare(case_path, work_dir, out_dir, target_json=result_file)
    if prep_sum.get("status") == "insufficient_evidence":
        if not quiet:
            print(emit_compact_stdout(prep_sum, limit_bytes=STDOUT_BYTE_BUDGET))
        return rc

    fin_sum, frc = _execute_turn4_finalize(case_path, work_dir, out_dir, autofix=True, target_json=result_file)
    if not quiet:
        print(emit_compact_stdout(fin_sum, limit_bytes=STDOUT_BYTE_BUDGET))
    return frc


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        raw_args = list(sys.argv[1:] if argv is None else argv)

        if raw_args and raw_args[0] in {"prepare", "extract", "ingest", "intake", "finalize", "seal", "verify", "audit", "selftest"}:
            parser = argparse.ArgumentParser(prog="run_skill.py")
            sub = parser.add_subparsers(dest="cmd", required=True)

            for alias in ("prepare", "extract", "ingest", "intake"):
                p_in = sub.add_parser(alias, help="Step-1 deterministic OOXML/MD/JSON parse -> complete answered baseline deliverables + <=6KB dossiers")
                p_in.add_argument("--input", "--case", dest="input", default="/input")
                p_in.add_argument("--work", default="/app/work")
                p_in.add_argument("--output", "--out", dest="output", default="/app/output")

            for alias in ("finalize", "seal", "verify", "audit"):
                p_fn = sub.add_parser(alias, help="Step-3 non-blocking R01-R12 verifier + lossless enrichment merger")
                p_fn.add_argument("--input", "--case", dest="input", default="/input")
                p_fn.add_argument("--work", default="/app/work")
                p_fn.add_argument("--output", "--out", dest="output", default="/app/output")
                p_fn.add_argument("--autofix", action="store_true")

            sub.add_parser("selftest", help="Run multi-feature OOXML, Turn-1 complete baseline, lossless finalize, and R01-R12 self-tests")
            ns = parser.parse_args(raw_args)

            if ns.cmd == "selftest":
                return _run_selftest()
            if ns.cmd in {"prepare", "extract", "ingest", "intake"}:
                out, rc = _execute_turn1_prepare(Path(ns.input), Path(ns.work), Path(ns.output))
                print(emit_compact_stdout(out, limit_bytes=STDOUT_BYTE_BUDGET))
                return rc

            use_autofix = True if ns.cmd in {"finalize", "seal"} else bool(ns.autofix)
            res, rc = _execute_turn4_finalize(Path(ns.input), Path(ns.work), Path(ns.output), autofix=use_autofix)
            print(emit_compact_stdout(res, limit_bytes=STDOUT_BYTE_BUDGET))
            return rc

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
    except Exception as exc:
        err_payload = {
            "ok": False,
            "signal": "DONE_STOP_NOW",
            "status": "insufficient_evidence",
            "error": f"{type(exc).__name__}:{str(exc)[:180]}",
        }
        print(emit_compact_stdout(err_payload, limit_bytes=STDOUT_BYTE_BUDGET))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
