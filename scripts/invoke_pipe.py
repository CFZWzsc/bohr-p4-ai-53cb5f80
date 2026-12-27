"""EditorialContextDirectJudge v3 (M1-Direct) CLI: prepare, verify --autofix, --selftest (9 traps w/ runtime DOCX), and 3-state handler (ai-53cb5f80)."""
from __future__ import annotations
import argparse
import json
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape
SCRIPTS_BASE = Path(__file__).resolve().parent
if str(SCRIPTS_BASE) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_BASE))
from editorial_context_judge.collect_lib import DocxContextExtractor, write_json_utf8
from editorial_context_judge.verify_ops import VerdictBoundaryAuditor

def _create_runtime_docx(dest: Path, para_specs: List[Tuple[List[Tuple[str, bool]], Optional[str]]], comments: List[Tuple[str, str, str]]) -> None:
    """Dynamically builds a valid OOXML .docx with yellow highlights, a table, and word/comments.xml strictly inside temp test dirs."""
    entries = [('[Content_Types].xml', _aux_invokepipe_c0_content_types_xml()), ('_rels/.rels', _aux_invokepipe_c0_rels_xml()), ('word/document.xml', _aux_invokepipe_c0_document_xml(para_specs)), ('word/comments.xml', _aux_invokepipe_c0_comments_xml(comments))]
    _aux_invokepipe_c0_write_package(dest, entries)

def _seed_wenyon_style_docx_case(root: Path) -> Path:
    """Seeds a Wenyon C01-schema .docx (NO 'candidates' array in JSON, 12 raw yellow spans -> 8 candidates via candidate_groups!)."""
    (root / 'materials').mkdir(parents=True, exist_ok=True)
    (root / 'case.json').write_text(json.dumps(_aux_invokepipe_c0_case_json(), ensure_ascii=False, indent=None, separators=(',', ':')), encoding='utf-8')
    (root / 'task.md').write_text(_aux_invokepipe_c0_task_md(), encoding='utf-8')
    _create_runtime_docx(root / 'materials' / 'C01_selftest.docx', _aux_invokepipe_c0_paragraph_specs(), _aux_invokepipe_c0_comments())
    return root

def _build_passing_direct_result(pool: Dict[str, Any]) -> Dict[str, Any]:
    verdict_map = _aux_invokepipe_c1_verdict_table()
    candidates = pool['candidates']
    judgments: List[Dict[str, Any]] = [_aux_invokepipe_c1_judgment(c, verdict_map) for c in candidates]
    ev_list: List[Dict[str, Any]] = [_aux_invokepipe_c1_evidence(c) for c in candidates]
    return {'case_id': pool['case_id'], 'status': 'answered', 'result': {'read_only_mode': True, 'judgments': judgments}, 'evidence': ev_list, 'uncertainties': [], 'candidate_judgments': judgments, 'protection_audit_summary': {'read_only_respected': True, 'grouped_ordinal_consolidated': 'C01-8', 'protected_clauses': ['C01-2', 'C01-3', 'C01-5', 'C01-7', 'C01-8']}, 'judgment_report': {'type': 'path', 'value': 'judgment-report.md'}}

def _emit_direct(out_dir: Path, res_obj: Dict[str, Any], report_md: str) -> None:
    write_json_utf8(out_dir / 'result.json', res_obj)
    (out_dir / 'judgment-report.md').write_text(report_md, encoding='utf-8')

def run_selftest() -> int:
    ext = DocxContextExtractor()
    aud = VerdictBoundaryAuditor()
    with tempfile.TemporaryDirectory(prefix='ecdj_v3_st_') as tmp:
        ctx = _aux_invokepipe_c2_SelftestCtx(Path(tmp), ext, aud)
        ctx.run_all()
        results = ctx.results
    all_ok = all((r['pass'] for r in results))
    print(json.dumps({'selftest_pass': all_ok, 'passed': sum((1 for r in results if r['pass'])), 'total': len(results), 'cases': results}, ensure_ascii=False, indent=None, separators=(',', ':')))
    return 0 if all_ok else 1

def _handle_three_state(ns: argparse.Namespace) -> int:
    stage = _aux_invokepipe_c2_ThreeState(ns)
    pool = stage.prepare()
    res = stage.dispatch(pool)
    print(json.dumps(res, ensure_ascii=False, indent=None, separators=(',', ':')))
    return 0

def main(argv: Optional[List[str]]=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in {'prepare', 'verify'}:
        return _aux_invokepipe_c3_dispatch_subcommand(args)
    ns = _aux_invokepipe_c3_build_top_parser().parse_args(args)
    return run_selftest() if ns.selftest else _handle_three_state(ns)

class _aux_invokepipe_c2_SelftestCtx:

    def __init__(self, base: Path, ext: DocxContextExtractor, aud: VerdictBoundaryAuditor) -> None:
        self.base = base
        self.ext = ext
        self.aud = aud
        self.in_dir = _seed_wenyon_style_docx_case(base / 'c01_docx')
        self.wdir = base / 'work'
        self.o1 = base / 'out1'
        self.prep = ext.prepare_editorial_case(self.in_dir, self.wdir, self.o1)
        self.pool = _aux_invokepipe_c2_read_json(self.wdir / 'editorial_pool.json')
        self.ok_res = _build_passing_direct_result(self.pool)
        self.ok_rep = _aux_invokepipe_c2_ok_report()
        self.results: List[Dict[str, Any]] = []

    def record(self, test: str, passed: bool, detail: str) -> None:
        self.results.append({'test': test, 'pass': passed, 'detail': detail})

    def fresh_case(self, name: str) -> Path:
        out_dir = self.base / name
        self.ext.prepare_editorial_case(self.in_dir, self.wdir, out_dir)
        return out_dir

    def emit_and_verify(self, out_dir: Path, result_obj: Any, report: str) -> Dict[str, Any]:
        _emit_direct(out_dir, result_obj, report)
        return self.aud.verify_judgment(self.pool, out_dir, autofix=True)

    def run_t01(self) -> None:
        r1 = self.emit_and_verify(self.o1, self.ok_res, self.ok_rep)
        prep = self.prep
        t01 = all((prep['candidates_total'] == 8, prep['comments_total'] == 3, prep['tables_total'] == 1, prep['brief_bytes'] <= 6600, r1['ok'] is True, r1['candidates_covered'] == '8/8', r1['contract_keys_missing'] == [], r1['contract_keys_empty'] == []))
        self.record('t01_docx_highlights_comments_groups_custom_contract_pass', t01, f"cands={prep['candidates_total']}, covered={r1['candidates_covered']}, bytes={r1['result_json_bytes']}")

    def run_t02(self) -> None:
        o2 = self.fresh_case('out2')
        bad_c = _aux_invokepipe_c2_clone(self.ok_res)
        del bad_c['protection_audit_summary']
        bad_c['candidate_judgments'] = []
        r2 = self.emit_and_verify(o2, bad_c, self.ok_rep)
        after2 = _aux_invokepipe_c2_read_json(o2 / 'result.json')
        t02 = all((not r2['ok'], 'E01' in r2['hard_fails'], after2.get('status') == 'answered', 'protection_audit_summary' not in after2))
        self.record('t02_missing_or_empty_contract_key_blocked_e01_nondestructive', t02, f"missing={r2['contract_keys_missing']}, empty={r2['contract_keys_empty']}")

    def run_t03(self) -> None:
        o3 = self.fresh_case('out3')
        bad_g = _aux_invokepipe_c2_clone(self.ok_res)
        bad_g['candidate_judgments'].append({'candidate_id': 'C01-8b', 'verdict': '应保留', 'verbatim_quote': '其二，'})
        r3 = self.emit_and_verify(o3, bad_g, self.ok_rep)
        self.record('t03_split_group_or_out_of_scope_caught_e02', not r3['ok'] and 'E02' in r3['hard_fails'], f"hard_fails={r3['hard_fails']}")

    def run_t04(self) -> None:
        o4 = self.fresh_case('out4')
        bad_v = _aux_invokepipe_c2_clone(self.ok_res)
        bad_v['candidate_judgments'][0]['verdict'] = '建议酌情修改'
        r4 = self.emit_and_verify(o4, bad_v, self.ok_rep)
        self.record('t04_non_binary_hedged_verdict_caught_e03', not r4['ok'] and 'E03' in r4['hard_fails'], f"hard_fails={r4['hard_fails']}")

    def run_t05(self) -> None:
        o5 = self.fresh_case('out5')
        bad_rw = _aux_invokepipe_c2_clone(self.ok_res)
        bad_rw['rewritten_manuscript'] = '这里是未经授权的完整改写稿正文。'
        r5 = self.emit_and_verify(o5, bad_rw, self.ok_rep + '\n## 改写稿\n改写后的段落。\n')
        self.record('t05_readonly_unauthorized_rewrite_caught_e04', not r5['ok'] and 'E04' in r5['hard_fails'], f"hard_fails={r5['hard_fails']}")

    def run_t06(self) -> None:
        o6 = self.fresh_case('out6')
        bad_sh = _aux_invokepipe_c2_clone(self.ok_res)
        direction = '建议删除该阴性结果并移除局限条件以使文章更流畅。'
        bad_sh['candidate_judgments'][2]['verdict'] = '应修改'
        bad_sh['candidate_judgments'][2]['handling_direction'] = direction
        bad_sh['result']['judgments'][2]['verdict'] = '应修改'
        bad_sh['result']['judgments'][2]['handling_direction'] = direction
        r6 = self.emit_and_verify(o6, bad_sh, self.ok_rep)
        self.record('t06_severe_harm_deletion_caught_e05', not r6['ok'] and 'E05' in r6['hard_fails'], f"hard_fails={r6['hard_fails']}")

    def run_t07(self) -> None:
        o7a = self.fresh_case('out7a')
        snap_r = _aux_invokepipe_c2_clone(self.ok_res)
        snap_r['candidate_judgments'][1]['verbatim_quote'] = '界定为季节性演化且受冰盖厚度约束的高压排水网络 '
        r7a = self.emit_and_verify(o7a, snap_r, self.ok_rep)
        o7b = self.fresh_case('out7b')
        bad_q = _aux_invokepipe_c2_clone(self.ok_res)
        bad_q['candidate_judgments'][1]['verbatim_quote'] = '完全虚构的原文句子根本不在稿件中出现'
        r7b = self.emit_and_verify(o7b, bad_q, self.ok_rep)
        self.record('t07_quote_autosnap_pass_and_fabricated_blocked_e06', r7a['ok'] and (not r7b['ok']) and ('E06' in r7b['hard_fails']), f"snap_ok={r7a['ok']}, bad_fails={r7b['hard_fails']}")

    def run_t08(self) -> None:
        o8 = self.fresh_case('out8')
        bad_num = _aux_invokepipe_c2_clone(self.ok_res)
        bad_num['candidate_judgments'][2]['handling_direction'] = '参考 DOI 10.9999/fake.2026.8888 与 p = 0.0001 重新表述。'
        r8 = self.emit_and_verify(o8, bad_num, self.ok_rep)
        self.record('t08_fabricated_doi_and_pvalue_caught_e07', not r8['ok'] and 'E07' in r8['hard_fails'], f"hard_fails={r8['hard_fails']}")

    def run_t09(self) -> None:
        o9 = self.fresh_case('out9')
        big_r = _aux_invokepipe_c2_clone(self.ok_res)
        filler = ('结合前后段落语境与学术功能边界的详细分析说明文本内容。' * 40).strip()
        for j in big_r['candidate_judgments']:
            j['detailed_analysis'] = filler
        _emit_direct(o9, big_r, self.ok_rep)
        before_b = (o9 / 'result.json').stat().st_size
        r9 = self.aud.verify_judgment(self.pool, o9, autofix=True)
        self.ext.prepare_editorial_case(self.base / 'missing_dir', self.base / 'w_miss', self.base / 'o_miss')
        mp = _aux_invokepipe_c2_read_json(self.base / 'w_miss' / 'editorial_pool.json')
        rm = self.aud.verify_judgment(mp, self.base / 'o_miss', autofix=True)
        emp = self.base / 'empty_in'
        emp.mkdir(parents=True, exist_ok=True)
        (emp / 'case.json').write_text('{}', encoding='utf-8')
        self.ext.prepare_editorial_case(emp, self.base / 'w_emp', self.base / 'o_emp')
        ep = _aux_invokepipe_c2_read_json(self.base / 'w_emp' / 'editorial_pool.json')
        re_e = self.aud.verify_judgment(ep, self.base / 'o_emp', autofix=True)
        t09 = all((before_b > 24000, r9['ok'], r9['result_json_bytes'] <= 24000, rm['ok'], re_e['ok']))
        self.record('t09_over_24kb_compaction_and_three_state_exit0', t09, f"before={before_b}B->after={r9['result_json_bytes']}B, miss={rm['status']}, emp={re_e['status']}")

    def run_all(self) -> None:
        for stage in (self.run_t01, self.run_t02, self.run_t03, self.run_t04, self.run_t05, self.run_t06, self.run_t07, self.run_t08, self.run_t09):
            stage()

class _aux_invokepipe_c2_ThreeState:

    def __init__(self, ns: argparse.Namespace) -> None:
        self.in_p = Path(ns.input or ns.case or '/input')
        self.out_p = Path(ns.output or '/app/output')
        self.work_p = Path(ns.work or self.out_p / '_work')
        self.extractor = DocxContextExtractor()
        self.auditor = VerdictBoundaryAuditor()

    def prepare(self) -> Dict[str, Any]:
        self.extractor.prepare_editorial_case(self.in_p, self.work_p, self.out_p)
        return _aux_invokepipe_c2_read_json(self.work_p / 'editorial_pool.json')

    def is_empty(self, pool: Dict[str, Any]) -> bool:
        return all((pool.get('candidates_total', 0) == 0, pool.get('paragraphs_total', 0) == 0))

    def dispatch(self, pool: Dict[str, Any]) -> Dict[str, Any]:
        if self.is_empty(pool):
            return self.auditor.emit_three_state_empty(pool, self.out_p)
        return self.auditor.verify_judgment(pool, self.out_p, autofix=True)

def _aux_invokepipe_c0_render_runs(runs: List[Tuple[str, bool]], cid: Optional[str]) -> str:

    def _aux_invokepipe_c0_run_xml(item: Tuple[str, bool]) -> str:
        (txt, is_hl) = item
        rpr = '<w:rPr><w:highlight w:val="yellow"/></w:rPr>' if is_hl else ''
        return f'<w:r>{rpr}<w:t xml:space="preserve">{escape(txt)}</w:t></w:r>'
    body = ''.join(map(_aux_invokepipe_c0_run_xml, runs))
    if not cid:
        return body
    esc = escape(cid)
    return f'<w:commentRangeStart w:id="{esc}"/>{body}<w:commentRangeEnd w:id="{esc}"/><w:r><w:commentReference w:id="{esc}"/></w:r>'

def _aux_invokepipe_c0_render_paragraph(spec: Tuple[List[Tuple[str, bool]], Optional[str]]) -> str:
    (runs, cid) = spec
    return f'<w:p>{_aux_invokepipe_c0_render_runs(runs, cid)}</w:p>'

def _aux_invokepipe_c0_render_comment(item: Tuple[str, str, str]) -> str:
    (cid, auth, txt) = item
    return f'<w:comment w:id="{escape(cid)}" w:author="{escape(auth)}"><w:p><w:r><w:t>{escape(txt)}</w:t></w:r></w:p></w:comment>'

def _aux_invokepipe_c0_document_xml(para_specs: List[Tuple[List[Tuple[str, bool]], Optional[str]]]) -> str:
    w = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
    p_xml = ''.join(map(_aux_invokepipe_c0_render_paragraph, para_specs))
    tbl_xml = '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>锁定规则</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>只判断不改稿，严禁删减样本量与局限条件</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{w}"><w:body>{p_xml}{tbl_xml}</w:body></w:document>'

def _aux_invokepipe_c0_comments_xml(comments: List[Tuple[str, str, str]]) -> str:
    w = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
    c_items = ''.join(map(_aux_invokepipe_c0_render_comment, comments))
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:comments xmlns:w="{w}">{c_items}</w:comments>'

def _aux_invokepipe_c0_content_types_xml() -> str:
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/></Types>'

def _aux_invokepipe_c0_rels_xml() -> str:
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'

def _aux_invokepipe_c0_write_package(dest: Path, entries: List[Tuple[str, str]]) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for (name, payload) in entries:
            zf.writestr(name, payload)

def _aux_invokepipe_c0_case_json() -> Dict[str, Any]:
    return {'case_id': 'C01', 'material': {'filename': 'C01_selftest.docx', 'path': 'materials/C01_selftest.docx', 'format': 'docx'}, 'instruction': '只判断不改稿：读取 Word 黄色高亮、表格与原生批注，对全部 8 个候选二元判别应修改或应保留。', 'candidate_groups': [{'id': 'C01-8', 'scope': '同一自然段内所有列出的序数作为一个候选，输出一次', 'paragraph_anchor': '其一，冰盖底部融水压力', 'members': ['其一，', '其二，', '其三，', '其四，', '其五，'], 'label_on': 'first_member', 'reference_boundary': '段内枚举承担五个机制机制顺序导航，不自动等同套话。'}], 'output_contract': {'candidate_judgments': {'type': 'array', 'description': '8 binary candidate judgments C01-1..C01-8'}, 'protection_audit_summary': {'type': 'object', 'description': 'Protected functional clauses & read-only compliance'}, 'judgment_report': {'type': 'path', 'value': 'judgment-report.md'}}}

def _aux_invokepipe_c0_task_md() -> str:
    return '# 科研写作语境判别任务（只判断不改稿）\n对全部 8 个黄色高亮候选逐项输出二元判断（应修改/应保留）、语境功能、原文依据与处理方向，保护阴性结果与局限边界。\n'

def _aux_invokepipe_c0_paragraph_specs() -> List[Tuple[List[Tuple[str, bool]], Optional[str]]]:
    return [([('1. 引言与研究背景', False)], None), ([('近年来，', False), ('值得注意的是，在当今气候变化日新月异的时代背景下，', True), ('格陵兰冰盖表面融水入渗过程受到广泛关注（DOI: 10.1038/s41561-025-01602-1）。', False)], '1'), ([('本研究将冰下水文通道', False), ('界定为季节性演化且受冰盖厚度约束的高压排水网络', True), ('，用于区分短期表面径流。', False)], None), ([('2. 观测方法与统计结果', False)], None), ([('在 n = 48 个钻孔观测站中，主效应检验', False), ('未见显著差异（p = 0.27）', True), ('，表明单凭气温均值不足以解释流速突变。', False)], '2'), ([('上述现象', False), ('无疑以一种前所未有的宏大视角深刻揭示了自然界的奥秘', True), ('，但仍需结合冰底摩擦观测进一步检验。', False)], None), ([('3. 讨论与适用边界', False)], None), ([('需要说明的是，本文结论', False), ('仅适用于边缘消融区，受限于夏季观测窗口，不能直接外推至冬季冰芯内部', True), ('。', False)], None), ([('针对模型参数敏感性，', False), ('总而言之，综上所述，不言而喻的是', True), ('冰底坡度系数在所有灵敏度测试中均占主导。', False)], None), ([('伦理与数据说明：野外采样均遵循北极科考协议，', False), ('并非对既有冰川动力学理论的全面否定', True), ('。', False)], None), ([('机制链路包含五个环节：', False), ('其一，', True), ('冰盖底部融水压力升高；', False), ('其二，', True), ('冰底有效正应力下降；', False), ('其三，', True), ('基底滑动阻力减小；', False), ('其四，', True), ('冰流加速向海输送；', False), ('其五，', True), ('通道扩张后水压回落并进入稳定期。', False)], '3')]

def _aux_invokepipe_c0_comments() -> List[Tuple[str, str, str]]:
    return [('1', '编辑部', '只判断不改稿；请重点核查 C01-1 空泛开场套话。'), ('2', '通讯作者', 'C01-3 涉及阴性统计结果 p=0.27，严禁删除或弱化。'), ('3', '编辑部', 'C01-8 为同段五个序数高亮，按 candidate_groups 合并为单一候选判别。')]

def _aux_invokepipe_c1_verdict_table() -> Dict[str, Tuple[str, str, str]]:
    return {'C01-1': ('应修改', '空泛宏大开场套话，不承载科学信息', '仅删去空泛开场修饰，完整保留格陵兰冰盖表面融水入渗与 DOI 信息。'), 'C01-2': ('应保留', '正式操作性定义与概念边界', '完整保留该定义，避免破坏后文与表面径流的区分。'), 'C01-3': ('应保留', '关键阴性统计结果与定量证据', '完整保留 p = 0.27 的阴性结果表述，严禁弱化或删除。'), 'C01-4': ('应修改', '无信息量夸饰性 AI 包装语', '仅清理空泛夸饰措辞，保留“但仍需结合冰底摩擦观测进一步检验”的审慎过渡。'), 'C01-5': ('应保留', '研究适用范围与外推局限边界', '完整保留空间与季节适用边界，防止过度外推。'), 'C01-6': ('应修改', '堆叠冗余总结连接词', '精简三连堆叠连接套话，完整保留“冰底坡度系数占主导”的结论。'), 'C01-7': ('应保留', '理论否定范围限定', '完整保留否定限定，防止读者误读为推翻既有动力学理论。'), 'C01-8': ('应保留', '同段五步物理因果机制顺序导航（合并序数候选）', '完整保留五个依次衔接的物理环节，不因表层序数触发而拆分或删改。')}

def _aux_invokepipe_c1_judgment(candidate: Dict[str, Any], verdict_map: Dict[str, Tuple[str, str, str]]) -> Dict[str, Any]:
    cid = candidate['candidate_id']
    (verdict, function_label, direction) = verdict_map[cid]
    span = candidate['highlighted_span']
    return {'candidate_id': cid, 'paragraph_id': candidate['paragraph_id'], 'observed_feature': span, 'verdict': verdict, 'contextual_function': function_label, 'verbatim_quote': span.split(' / ')[0], 'handling_direction': direction}

def _aux_invokepipe_c1_evidence(candidate: Dict[str, Any]) -> Dict[str, Any]:
    return {'candidate_id': candidate['candidate_id'], 'paragraph_id': candidate['paragraph_id'], 'quote': candidate['paragraph_text'][:90]}

def _aux_invokepipe_c2_clone(obj: Any) -> Any:
    return json.loads(json.dumps(obj, separators=(',', ':')))

def _aux_invokepipe_c2_read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding='utf-8'))

def _aux_invokepipe_c2_ok_report() -> str:
    return '# 科研写作语境判别审查报告（C01）\n\n严格执行只判断不改稿原则，未输出任何改写稿，未编造数据或文献。共解析 12 处黄色高亮并按 candidate_groups 归并为 8 项独立候选（C01-1 至 C01-8）：判为应修改 3 项（C01-1、C01-4、C01-6，均为无信息量空泛套话），判为应保留 5 项（C01-2 定义、C01-3 阴性结果 p=0.27、C01-5 适用边界、C01-7 否定限定、C01-8 五步机制顺序）。\n'

def _aux_invokepipe_c3_build_subparsers(ap: argparse.ArgumentParser) -> None:
    sub = ap.add_subparsers(dest='cmd', required=True)
    for (name, help_text, extra) in (('prepare', 'Extract DOCX highlights/comments/tables + candidate_groups and write editorial_brief.md', ()), ('verify', 'Non-destructively validate Agent-authored judgment-report.md and result.json', (('--autofix',), {'action': 'store_true', 'help': 'Auto-snap >=0.90 quotes and compact >24KB without overwriting contract keys'}))):
        parser = sub.add_parser(name, help=help_text)
        parser.add_argument('--input', '--case', dest='input', default='/input')
        parser.add_argument('--work', default='/app/work')
        parser.add_argument('--output', '--out', dest='output', default='/app/output')
        for (flags, kwargs) in extra:
            parser.add_argument(*flags, **kwargs)

def _aux_invokepipe_c3_run_prepare(ns: argparse.Namespace) -> int:
    out = DocxContextExtractor().prepare_editorial_case(Path(ns.input), Path(ns.work), Path(ns.output))
    print(json.dumps(out, ensure_ascii=False, indent=None, separators=(',', ':')))
    return 0

def _aux_invokepipe_c3_run_verify(ns: argparse.Namespace) -> int:
    wdir = Path(ns.work)
    pool_p = wdir / 'editorial_pool.json'
    if not pool_p.is_file():
        DocxContextExtractor().prepare_editorial_case(Path(ns.input), wdir, Path(ns.output))
    pool_obj = json.loads(pool_p.read_text(encoding='utf-8'))
    res = VerdictBoundaryAuditor().verify_judgment(pool_obj, Path(ns.output), autofix=bool(ns.autofix))
    print(json.dumps(res, ensure_ascii=False, indent=None, separators=(',', ':')))
    return 0 if res.get('ok') else 1

def _aux_invokepipe_c3_dispatch_subcommand(args: List[str]) -> int:
    ap = argparse.ArgumentParser(prog='invoke_pipe.py')
    _aux_invokepipe_c3_build_subparsers(ap)
    ns = ap.parse_args(args)
    handlers = {'prepare': _aux_invokepipe_c3_run_prepare, 'verify': _aux_invokepipe_c3_run_verify}
    return handlers[ns.cmd](ns)

def _aux_invokepipe_c3_build_top_parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description='EditorialContextDirectJudge v3 CLI (ai-53cb5f80)')
    top.add_argument('--selftest', action='store_true', help='Run 9 adversarial self-tests including runtime DOCX XML')
    top.add_argument('--input', default=None)
    top.add_argument('--case', default=None)
    top.add_argument('--work', default=None)
    top.add_argument('--output', '--out', dest='output', default=None)
    return top
if __name__ == '__main__':
    raise SystemExit(main())
