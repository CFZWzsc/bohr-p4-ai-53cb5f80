"""DocxContextExtractor: Parses Wenyon input.json / Harbor case.json, .docx XML paragraphs/tables/yellow highlights/native comments, consolidates candidate_groups, freezes protective anchors, and emits <=6.5KB editorial_brief.md (ai-53cb5f80)."""
from __future__ import annotations
import csv
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
try:
    import aux_kernel_schema_util as _aux_kern_26
except ImportError:
    from . import aux_kernel_schema_util as _aux_kern_26
try:
    import aux_kernel_quality_gates as _aux_kern_25
except ImportError:
    from . import aux_kernel_quality_gates as _aux_kern_25
try:
    import qlib_stat_provenance_checks as _aux_kern_24
except ImportError:
    from . import qlib_stat_provenance_checks as _aux_kern_24
try:
    import qlib_text_flow_helpers as _aux_kern_23
except ImportError:
    from . import qlib_text_flow_helpers as _aux_kern_23
try:
    import qlib_math_record_audit as _aux_kern_22
except ImportError:
    from . import qlib_math_record_audit as _aux_kern_22
try:
    import fitz
    try:
        fitz.TOOLS.mupdf_display_errors(False)
    except Exception:
        pass
except ImportError:
    fitz = None
try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None
W_NS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
W_PREFIX = f'{{{W_NS}}}'
YELLOW_NAMES: Set[str] = {'yellow', 'lightyellow', 'darkyellow'}
YELLOW_HEXES: Set[str] = {'FFFF00', 'FFF2CC', 'FFFF99', 'FFEB9C', 'FFE699', 'FFF59D'}
META_SKIP: Set[str] = {'case.json', 'input.json', 'task.md', 'prompt.md', 'instructions.md', 'desktop.ini'}
CID_TAG_RX = re.compile('\\[?((?:C0[1-9]|P0[1-9]|CAND)[-_]\\d{1,2})\\]?')
MD_HIGHLIGHT_RX = re.compile('(?:==([^=]{2,220})==|【高亮[:：]?([^】]{2,220})】)')
DOI_FIND_RX = re.compile('\\b(10\\.\\d{4,9}/[-._;()/:A-Za-z0-9]+)\\b', re.I)
PROTECTIVE_SIGNALS: Tuple[Tuple[str, re.Pattern[str]], ...] = (('numeric_or_stat', re.compile('(?:\\b\\d+(?:\\.\\d+)?\\s*(?:%|m|km|mg|mM|h|d|yr|years|patients|samples|n\\s*=)|p\\s*[<=>]\\s*0?\\.\\d+|95%\\s*CI|HR\\s*=|OR\\s*=)', re.I)), ('negation_or_negative_result', re.compile('(?:未见显著|无统计学差异|并非|并不|不能推出|未达到|尚未|not\\s+significant|no\\s+significant|did\\s+not|cannot\\s+infer|negative\\s+result)', re.I)), ('limitation_or_scope_boundary', re.compile('(?:局限|边界|仅适用于|受限于|不适用于|外推|观察性研究|样本量有限|limitation|caveat|restricted\\s+to|observational|cannot\\s+generalize)', re.I)), ('method_sequence_or_protocol', re.compile('(?:首先|其次|随后|最后|第一步|第二步|其一|其二|第一，|第二，|步骤|流程|方案|firstly|secondly|subsequently|step\\s+\\d)', re.I)), ('definition_or_ethics_boundary', re.compile('(?:定义为|是指|界定为|伦理|知情同意|隐私|临床适用|defined\\s+as|refers\\s+to|ethics|informed\\s+consent|clinical\\s+applicability)', re.I)))

def norm_ws(s: str) -> str:
    return re.sub('\\s+', ' ', (s or '').replace('\xa0', ' ')).strip()

def read_json_safe(path: Path) -> Tuple[Optional[Any], str]:
    if not path.is_file():
        return (None, f'absent:{path.name}')
    try:
        raw = path.read_text(encoding='utf-8-sig')
    except OSError as exc:
        return (None, f'io_err:{exc}')
    if not raw.strip():
        return ({}, 'empty_json')
    try:
        return (json.loads(raw), '')
    except ValueError as exc:
        return (None, f'json_err:{exc}')

def write_json_utf8(path: Path, payload: Any) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    txt = json.dumps(payload, ensure_ascii=False, indent=None, separators=(',', ':')) + '\n'
    path.write_text(txt, encoding='utf-8')
    return len(txt.encode('utf-8'))

def detect_protective_tags(span: str, paragraph: str) -> List[str]:
    combo = f'{span} {paragraph}'
    return [name for (name, rx) in PROTECTIVE_SIGNALS if rx.search(combo)]

def _extract_docx_structure(docx_path: Path) -> Dict[str, Any]:
    """Pure stdlib zipfile + ElementTree DOCX parser for paragraphs, tables, yellow highlights, and native comments."""
    state = _aux_collectlib_c0_DocxState()
    try:
        with zipfile.ZipFile(docx_path, 'r') as zf:
            names = set(zf.namelist())
            state.load_comments(zf, names)
            if 'word/document.xml' not in names:
                return {'paragraphs': [], 'tables': [], 'comments': [], 'yellow_hits': [], 'error': 'missing_word_document_xml'}
            droot = ET.fromstring(zf.read('word/document.xml'))
            body = droot.find(f'{W_PREFIX}body')
            state.process_body(body if body is not None else droot)
    except Exception as exc:
        state.err_msg = f'docx_parse_error:{exc}'
    return state.as_result()

def _extract_plain_or_pdf(path: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """Parses .md/.txt/.pdf manuscripts and any explicit ==highlight== or [C0X-k] candidate tags."""
    state = _aux_collectlib_c0_PlainState(path)
    state.load()
    return state.build()

class DocxContextExtractor:
    """Turn-1 M1-Direct extractor for Wenyon/Harbor contextual editorial judgment cases."""

    def _locate_case_config(self, input_target: Path) -> Tuple[Path, Dict[str, Any], List[str]]:
        in_dir = input_target.parent if input_target.is_file() else input_target
        cand_jsons = self._aux_g0_candidate_json_paths(input_target, in_dir)
        (merged, warnings) = self._aux_g0_merge_configs(cand_jsons, in_dir)
        return (in_dir, merged, warnings)

    def _consolidate_candidates(self, case_id: str, raw_hits: List[Dict[str, Any]], paragraphs: List[Dict[str, Any]], config: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extracts ALL candidates cleanly, absorbing candidate_groups ordinal spans into ONE consolidated candidate!"""
        groups = config.get('candidate_groups') if isinstance(config.get('candidate_groups'), list) else []
        explicit_cands = config.get('candidates') if isinstance(config.get('candidates'), list) else []
        if explicit_cands and (not raw_hits):
            return self._aux_g0_explicit_candidates(case_id, explicit_cands, paragraphs)
        return self._aux_g0_consolidate_hits(case_id, raw_hits, paragraphs, groups)

    @staticmethod
    def _neighbor_window(paragraphs: List[Dict[str, Any]], idx: Optional[int]) -> str:
        if idx is None:
            return ''
        from itertools import chain
        prev = [f"[PREV {paragraphs[idx - 1]['paragraph_id']}] {paragraphs[idx - 1]['text'][:280]}"] if idx > 0 else []
        nxt = [f"[NEXT {paragraphs[idx + 1]['paragraph_id']}] {paragraphs[idx + 1]['text'][:280]}"] if idx + 1 < len(paragraphs) else []
        return ' | '.join(chain(prev, nxt))

    def prepare_editorial_case(self, input_target: Path, work_dir: Path, out_dir: Path) -> Dict[str, Any]:
        (in_dir, cfg, warnings) = self._locate_case_config(input_target)
        base_for_rel = Path(cfg.get('_config_base_dir') or in_dir)
        case_id = str(cfg.get('case_id') or cfg.get('id') or in_dir.name or 'unnamed_case')
        contract = cfg.get('output_contract') if isinstance(cfg.get('output_contract'), dict) else {}
        task_text = self._aux_g1_collect_task_text(in_dir, cfg, base_for_rel)
        mats = self._aux_g1_collect_materials(in_dir, cfg, base_for_rel)
        extracted = self._aux_g1_extract_sources(in_dir, mats['docx_files'], mats['other_docs'], mats['extra_comments'], warnings)
        paragraphs = extracted['paragraphs']
        tables = extracted['tables']
        all_comments = extracted['all_comments']
        raw_hits = extracted['raw_hits']
        source_files = extracted['source_files']
        candidates = self._consolidate_candidates(case_id, raw_hits, paragraphs, cfg)
        read_only_mode = self._aux_g1_detect_read_only(task_text, all_comments, paragraphs)
        allowed_dois = sorted({m.group(1).rstrip('.,;)').lower() for m in DOI_FIND_RX.finditer(' '.join((p['text'] for p in paragraphs)))})
        self._aux_g1_write_candidate_csv(out_dir, candidates, paragraphs, read_only_mode)
        work_dir.mkdir(parents=True, exist_ok=True)
        pool = {'case_id': case_id, 'input_dir': str(in_dir), 'output_contract': contract, 'source_files': source_files, 'read_only_mode': read_only_mode, 'paragraphs_total': len(paragraphs), 'tables_total': len(tables), 'comments_total': len(all_comments), 'candidates_total': len(candidates), 'candidate_groups': cfg.get('candidate_groups') or [], 'allowed_dois': allowed_dois, 'candidates': candidates, 'paragraphs': paragraphs[:500], 'tables': tables[:30], 'comments': all_comments[:100], 'warnings': warnings, 'task_text': task_text}
        write_json_utf8(work_dir / 'editorial_pool.json', pool)
        self._aux_g1_write_context_txt(work_dir, case_id, all_comments, tables, candidates, paragraphs)
        brief_txt = self._aux_g1_write_brief_md(work_dir, case_id, contract, paragraphs, tables, all_comments, candidates, read_only_mode, task_text)
        return {'ok': True, 'case_id': case_id, 'source_files': source_files, 'paragraphs_total': len(paragraphs), 'tables_total': len(tables), 'comments_total': len(all_comments), 'candidates_total': len(candidates), 'candidate_ids': [c['candidate_id'] for c in candidates], 'read_only_mode': read_only_mode, 'output_contract_keys': list(contract.keys()), 'brief_path': str(work_dir / 'editorial_brief.md'), 'brief_bytes': len(brief_txt.encode('utf-8')), 'context_path': str(work_dir / 'manuscript_context.txt'), 'next_step': 'Call read_file in parallel on /input/case.json (if present), /app/work/editorial_brief.md, and /app/work/manuscript_context.txt; then DIRECTLY write /app/output/judgment-report.md and /app/output/result.json, then run verify --autofix.'}

    def _aux_g0_candidate_json_paths(self, input_target: Path, in_dir: Path) -> List[Path]:
        from itertools import chain
        direct = [input_target] if input_target.is_file() and input_target.suffix.lower() == '.json' else []
        named = [in_dir / name for name in ('case.json', 'input.json')]
        existing = [p for p in named if p.is_file() and p not in direct]
        nested = [] if direct or existing or (not in_dir.is_dir()) else list(in_dir.rglob('input.json'))[:1]
        return list(chain(direct, existing, nested))

    def _aux_g0_merge_configs(self, cand_jsons: List[Path], in_dir: Path) -> Tuple[Dict[str, Any], List[str]]:
        from functools import reduce
        loaded = [(jf, *read_json_safe(jf)) for jf in cand_jsons]
        warnings = [f'{jf.name}:{err}' for (jf, _obj, err) in loaded if err]
        dicts = [(jf, obj) for (jf, obj, err) in loaded if not err and isinstance(obj, dict)]
        merged: Dict[str, Any] = reduce(lambda acc, pair: {**acc, **pair[1]}, dicts, {})
        base_dirs = [str(jf.parent) for (jf, obj) in dicts if jf.parent != in_dir and 'material' in obj]
        if base_dirs:
            merged['_config_base_dir'] = base_dirs[-1]
        return (merged, warnings)

    def _aux_g0_explicit_candidate(self, case_id: str, idx: int, item: Dict[str, Any], paragraphs: List[Dict[str, Any]], para_map: Dict[str, int]) -> Dict[str, Any]:
        cid = str(item.get('candidate_id') or item.get('id') or f'{case_id}-{idx}')
        span = norm_ws(str(item.get('span') or item.get('highlighted_span') or item.get('text') or item.get('excerpt') or ''))
        matched_p = next((p for p in paragraphs if span and span in p['text']), None)
        p_txt = matched_p['text'] if matched_p else norm_ws(str(item.get('context') or item.get('paragraph') or span))
        pid = matched_p['paragraph_id'] if matched_p else f'P{idx:03d}'
        return {'candidate_id': cid, 'paragraph_id': pid, 'section': matched_p['section'] if matched_p else '正文', 'highlighted_span': span or p_txt[:80], 'is_grouped_ordinal': False, 'grouped_members': [], 'paragraph_text': p_txt, 'neighbor_context': self._neighbor_window(paragraphs, para_map.get(pid)), 'comments': matched_p['comments'] if matched_p else [], 'protective_signals': detect_protective_tags(span, p_txt)}

    def _aux_g0_explicit_candidates(self, case_id: str, explicit_cands: List[Any], paragraphs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        para_map = {p['paragraph_id']: i for (i, p) in enumerate(paragraphs)}
        items = [(idx, item) for (idx, item) in enumerate(explicit_cands, start=1) if isinstance(item, dict)]
        return [self._aux_g0_explicit_candidate(case_id, idx, item, paragraphs, para_map) for (idx, item) in items]

    def _aux_g0_match_group(self, groups: List[Any], hit: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        ptxt = hit['paragraph_text']
        sp = hit['span']

        def _ok(grp: Dict[str, Any]) -> bool:
            anchor = str(grp.get('paragraph_anchor') or '').strip()
            members = [str(m).strip() for m in grp.get('members') or [] if str(m).strip()]
            anchor_ok = not anchor or anchor in ptxt
            member_ok = any((m in sp or sp in m for m in members)) if members else False
            return anchor_ok and member_ok
        return next((grp for grp in groups if isinstance(grp, dict) and _ok(grp)), None)

    def _aux_g0_alloc_id(self, hit: Dict[str, Any], used_ids: Set[str], seq_prefix: str, counter: List[int]) -> str:
        comment_ids = (CID_TAG_RX.search(cm.get('text', '')) for cm in hit.get('comments') or [])
        span_id = CID_TAG_RX.search(hit.get('span', ''))
        found = next((m.group(1) for m in comment_ids if m and m.group(1) not in used_ids), None)
        if found is None and span_id and (span_id.group(1) not in used_ids):
            found = span_id.group(1)
        if found is not None:
            used_ids.add(found)
            return found
        while True:
            cand_id = f'{seq_prefix}-{counter[0]}'
            counter[0] += 1
            if cand_id not in used_ids:
                used_ids.add(cand_id)
                return cand_id

    def _aux_g0_group_entry(self, gid: str, grp: Dict[str, Any], hit: Dict[str, Any], spans: List[str], paragraphs: List[Dict[str, Any]], para_map: Dict[str, int]) -> Dict[str, Any]:
        unique_spans = list(dict.fromkeys(spans))
        return {'candidate_id': gid, 'paragraph_id': hit['paragraph_id'], 'section': hit['section'], 'highlighted_span': ' / '.join(unique_spans), 'is_grouped_ordinal': True, 'grouped_members': unique_spans, 'group_scope_note': str(grp.get('scope') or grp.get('reference_boundary') or ''), 'paragraph_text': hit['paragraph_text'], 'neighbor_context': self._neighbor_window(paragraphs, para_map.get(hit['paragraph_id'])), 'comments': hit.get('comments') or [], 'protective_signals': detect_protective_tags(' '.join(unique_spans), hit['paragraph_text'])}

    def _aux_g0_plain_entry(self, cid: str, hit: Dict[str, Any], paragraphs: List[Dict[str, Any]], para_map: Dict[str, int]) -> Dict[str, Any]:
        return {'candidate_id': cid, 'paragraph_id': hit['paragraph_id'], 'section': hit['section'], 'highlighted_span': hit['span'], 'is_grouped_ordinal': False, 'grouped_members': [], 'group_scope_note': '', 'paragraph_text': hit['paragraph_text'], 'neighbor_context': self._neighbor_window(paragraphs, para_map.get(hit['paragraph_id'])), 'comments': hit.get('comments') or [], 'protective_signals': detect_protective_tags(hit['span'], hit['paragraph_text'])}

    def _aux_g0_consolidate_hits(self, case_id: str, raw_hits: List[Dict[str, Any]], paragraphs: List[Dict[str, Any]], groups: List[Any]) -> List[Dict[str, Any]]:
        para_map = {p['paragraph_id']: i for (i, p) in enumerate(paragraphs)}
        used_ids: Set[str] = {str(g.get('id') or '').strip() for g in groups if isinstance(g, dict) and g.get('id')}
        seq_prefix = case_id if re.match('^(?:C0\\d|P0\\d)$', case_id) else 'CAND'
        counter = [1]
        consumed: Set[int] = set()
        emitted: Dict[str, Dict[str, Any]] = {}
        consolidated: List[Dict[str, Any]] = []
        for (idx_h, hit) in enumerate(raw_hits):
            if idx_h in consumed:
                continue
            grp = self._aux_g0_match_group(groups, hit)
            if grp is None:
                cid = self._aux_g0_alloc_id(hit, used_ids, seq_prefix, counter)
                consolidated.append(self._aux_g0_plain_entry(cid, hit, paragraphs, para_map))
                continue
            gid = str(grp.get('id') or self._aux_g0_alloc_id(hit, used_ids, seq_prefix, counter)).strip()
            if gid in emitted:
                emitted[gid]['grouped_members'].append(hit['span'])
                continue
            tail = [(j, raw_hits[j]) for j in range(idx_h + 1, len(raw_hits)) if self._aux_g0_match_group(groups, raw_hits[j]) is grp]
            consumed.update((j for (j, _) in tail))
            spans = [hit['span'], *(h['span'] for (_, h) in tail)]
            entry = self._aux_g0_group_entry(gid, grp, hit, spans, paragraphs, para_map)
            emitted[gid] = entry
            consolidated.append(entry)
        return consolidated

    def _aux_g1_collect_task_text(self, in_dir: Path, cfg: Dict[str, Any], base_for_rel: Path) -> str:
        from itertools import chain

        def _read(p: Path) -> str:
            return p.read_text(encoding='utf-8-sig', errors='replace').strip()
        task_files = (in_dir / t for t in ('task.md', 'prompt.md', 'instructions.md'))
        file_parts = [_read(p) for p in task_files if p.is_file()]

        def _rel_part(key: str) -> List[str]:
            rv = cfg.get(key)
            if isinstance(rv, str) and rv.strip():
                rp = (base_for_rel / rv).resolve()
                if rp.is_file():
                    return [_read(rp)]
            return []
        rel_parts = list(chain.from_iterable((_rel_part(k) for k in ('common_task', 'common_output'))))
        instr = cfg.get('instruction')
        instr_parts = [instr.strip()] if isinstance(instr, str) and instr.strip() else []
        return '\n\n'.join((p for p in chain(file_parts, rel_parts, instr_parts) if p))

    def _aux_g1_collect_materials(self, in_dir: Path, cfg: Dict[str, Any], base_for_rel: Path) -> Dict[str, Any]:
        docx_files: List[Path] = []
        other_docs: List[Path] = []
        extra_comments: List[Dict[str, str]] = []
        mat = cfg.get('material')
        if isinstance(mat, dict) and mat.get('path'):
            mp = base_for_rel / str(mat['path'])
            if mp.is_file():
                (docx_files if mp.suffix.lower() == '.docx' else other_docs).append(mp)

        def _comment_rows(fp: Path) -> List[Dict[str, str]]:
            (cobj, cerr) = read_json_safe(fp)
            if cerr or not isinstance(cobj, dict) or (not isinstance(cobj.get('comments'), list)):
                return []
            return [{'comment_id': str(cm.get('id') or ''), 'author': str(cm.get('author') or 'author'), 'text': norm_ws(str(cm.get('text') or ''))} for cm in cobj['comments'] if isinstance(cm, dict)]
        if in_dir.is_dir():
            for (rdir, _, fns) in os.walk(in_dir):
                for fn in sorted(fns):
                    if fn.lower() in META_SKIP:
                        continue
                    fp = Path(rdir) / fn
                    ext = fp.suffix.lower()
                    if ext == '.docx' and fp not in docx_files:
                        docx_files.append(fp)
                    elif ext in {'.md', '.txt', '.pdf'} and fp not in other_docs and ('output-requirements' not in fn.lower()) and ('task-instruction' not in fn.lower()):
                        other_docs.append(fp)
                    elif ext == '.json' and 'comment' in fn.lower():
                        extra_comments.extend(_comment_rows(fp))
        return {'docx_files': docx_files, 'other_docs': other_docs, 'extra_comments': extra_comments}

    def _aux_g1_extract_sources(self, in_dir: Path, docx_files: List[Path], other_docs: List[Path], extra_comments: List[Dict[str, str]], warnings: List[str]) -> Dict[str, Any]:

        def _rel_name(fp: Path) -> str:
            return fp.relative_to(in_dir).as_posix() if fp.is_relative_to(in_dir) else fp.name
        paragraphs: List[Dict[str, Any]] = []
        tables: List[List[List[str]]] = []
        all_comments: List[Dict[str, str]] = list(extra_comments)
        raw_hits: List[Dict[str, Any]] = []
        source_files: List[str] = []
        if docx_files:
            for df in docx_files:
                source_files.append(_rel_name(df))
                parsed = _extract_docx_structure(df)
                if parsed['error']:
                    warnings.append(parsed['error'])
                paragraphs.extend(parsed['paragraphs'])
                tables.extend(parsed['tables'])
                all_comments.extend(parsed['comments'])
                raw_hits.extend(parsed['yellow_hits'])
        else:
            for mf in other_docs:
                source_files.append(_rel_name(mf))
                (ps, hs, err) = _extract_plain_or_pdf(mf)
                if err:
                    warnings.append(err)
                paragraphs.extend(ps)
                raw_hits.extend(hs)
        return {'paragraphs': paragraphs, 'tables': tables, 'all_comments': all_comments, 'raw_hits': raw_hits, 'source_files': source_files}

    def _aux_g1_detect_read_only(self, task_text: str, all_comments: List[Dict[str, str]], paragraphs: List[Dict[str, Any]]) -> bool:
        policy_blob = task_text + ' ' + ' '.join((c.get('text', '') for c in all_comments)) + ' ' + ' '.join((p['text'] for p in paragraphs[:6]))
        read_only_mode = bool(re.search('(?:只判断不改稿|不改写原文|不输出改写稿|不得改写|must\\s+not\\s+rewrite|do\\s+not\\s+rewrite|judgment[- ]only)', policy_blob, re.I))
        if not re.search('(?:允许输出改写稿|authorized\\s+to\\s+rewrite|provide\\s+full\\s+rewritten\\s+manuscript)', policy_blob, re.I):
            read_only_mode = True
        return read_only_mode

    def _aux_g1_write_candidate_csv(self, out_dir: Path, candidates: List[Dict[str, Any]], paragraphs: List[Dict[str, Any]], read_only_mode: bool) -> None:
        if not (candidates or paragraphs):
            return
        out_dir.mkdir(parents=True, exist_ok=True)
        cols = ['candidate_id', 'paragraph_id', 'section', 'highlighted_span', 'is_grouped_ordinal', 'grouped_members', 'protective_signals', 'read_only_mode']
        with (out_dir / 'candidate-inventory.csv').open('w', encoding='utf-8', newline='') as fh:
            wr = csv.DictWriter(fh, fieldnames=cols)
            wr.writeheader()
            for c in candidates:
                wr.writerow({'candidate_id': c['candidate_id'], 'paragraph_id': c['paragraph_id'], 'section': c['section'], 'highlighted_span': c['highlighted_span'], 'is_grouped_ordinal': c['is_grouped_ordinal'], 'grouped_members': ' | '.join(c['grouped_members']), 'protective_signals': ';'.join(c['protective_signals']), 'read_only_mode': read_only_mode})

    def _aux_g1_write_context_txt(self, work_dir: Path, case_id: str, all_comments: List[Dict[str, str]], tables: List[List[List[str]]], candidates: List[Dict[str, Any]], paragraphs: List[Dict[str, Any]]) -> None:
        ctx_lines = [f'=== MANUSCRIPT CONTEXT, TABLES & WORD COMMENTS — {case_id} ===']
        if all_comments:
            ctx_lines.append('\n=== AUTHOR COMMENTS & LOCKING RULES ===')
            for cm in all_comments:
                ctx_lines.append(f"[COMMENT #{cm.get('comment_id', '')} | {cm.get('author', '')}] {cm.get('text', '')}")
        if tables:
            ctx_lines.append('\n=== EXTRACTED TABLES ===')
            for (t_i, tbl) in enumerate(tables, start=1):
                for (r_i, row) in enumerate(tbl, start=1):
                    ctx_lines.append(f'[TBL{t_i}:R{r_i}] ' + ' | '.join(row))
        ctx_lines.append('\n=== CANDIDATE ANCHORS WITH CONTEXT ===')
        for c in candidates:
            ctx_lines.append(f'''[{c['candidate_id']} | {c['paragraph_id']} | sec={c['section']} | grouped={c['is_grouped_ordinal']} | signals={c['protective_signals']}] SPAN="{c['highlighted_span']}" || PARA="{c['paragraph_text']}"''')
            if c.get('group_scope_note'):
                ctx_lines.append(f"  GROUP_RULE: {c['group_scope_note']}")
            if c.get('neighbor_context'):
                ctx_lines.append(f"  NEIGHBORS: {c['neighbor_context']}")
        ctx_lines.append('\n=== FULL PARAGRAPH STREAM ===')
        for p in paragraphs:
            ctx_lines.append(f"[{p['paragraph_id']} | {p['section']}] {p['text']}")
        (work_dir / 'manuscript_context.txt').write_text('\n'.join(ctx_lines) + '\n', encoding='utf-8')

    def _aux_g1_write_brief_md(self, work_dir: Path, case_id: str, contract: Dict[str, Any], paragraphs: List[Dict[str, Any]], tables: List[List[List[str]]], all_comments: List[Dict[str, str]], candidates: List[Dict[str, Any]], read_only_mode: bool, task_text: str) -> str:
        cjson = json.dumps(contract, ensure_ascii=False, indent=None, separators=(',', ':')) if contract else '{}'
        if len(cjson) > 1300:
            cjson = cjson[:1300] + '\n... (see /input/case.json)'
        brief: List[str] = [f'# EditorialContextDirectJudge v3 (M1-Direct) Brief — `{case_id}`', '', f'- **Corpus**: `{len(paragraphs)}` paragraphs, `{len(tables)}` tables, `{len(all_comments)}` Word comments | **Extracted Candidates**: `{len(candidates)}` (exact 1-to-1 coverage required!)', f'- **Read-Only Judgment Mode**: `{read_only_mode}` (`只判断不改稿` — NEVER output rewritten manuscript text!)', '- **Unified Outer Fields**: `case_id`, `result`, `evidence`, `status`, `uncertainties` + ALL `output_contract` keys directly at root!', '', '## Exact Verbatim `/input/case.json -> output_contract` (Place EVERY key directly at ROOT of `/app/output/result.json`!)', '```json', cjson, '```']
        if all_comments:
            brief.append('- **Author Comments / Locks**:')
            for cm in all_comments[:5]:
                brief.append(f"  - `#{cm.get('comment_id', '')}` ({cm.get('author', '')}): {cm.get('text', '')[:160]}")
        if task_text.strip():
            tsnip = task_text.strip()[:1050]
            if len(task_text.strip()) > 1050:
                tsnip += '\n*(Task truncated; check `/input/task.md` if needed.)*'
            brief.extend(['', '## Task & Locking Rules', tsnip])
        brief.extend(['', '## Extracted Candidates (`candidate_id` | `para` | `grouped` | `protective_signals` | `span`)'])
        tail = '\n## Immediate Next Step (M1-Direct)\nRead `/app/work/manuscript_context.txt` for full surrounding paragraphs, then DIRECTLY write BOTH `/app/output/judgment-report.md` AND `/app/output/result.json` (exact `case_id`, `status="answered"`, unified 5 outer fields + EVERY `output_contract` key directly at root, EXACT 1-to-1 coverage of all candidates with strict binary `应修改` or `应保留`, contextual function, verbatim quotes, and handling/protection direction; NEVER rewrite manuscript!) and IMMEDIATELY run `verify --autofix`.\n'
        cap_b = 6400
        used_b = len(('\n'.join(brief) + '\n').encode('utf-8')) + len(tail.encode('utf-8'))
        for c in candidates:
            ln = f'''- `{c['candidate_id']}` | `{c['paragraph_id']}` | grp=`{c['is_grouped_ordinal']}` | sig=`{c['protective_signals']}` | "{c['highlighted_span'][:65]}"'''
            lb = len((ln + '\n').encode('utf-8'))
            if used_b + lb > cap_b - 100:
                brief.append('*(Truncated; see `/app/work/manuscript_context.txt`.)*')
                break
            brief.append(ln)
            used_b += lb
        brief_txt = '\n'.join(brief) + '\n' + tail
        if len(brief_txt.encode('utf-8')) > 6600:
            brief_txt = brief_txt.encode('utf-8')[:6550].decode('utf-8', errors='ignore').rstrip() + '\n'
        (work_dir / 'editorial_brief.md').write_text(brief_txt, encoding='utf-8')
        return brief_txt

class _aux_collectlib_c0_DocxState:

    def __init__(self) -> None:
        self.paragraphs: List[Dict[str, Any]] = []
        self.tables: List[List[List[str]]] = []
        self.comments_by_id: Dict[str, Dict[str, str]] = {}
        self.yellow_hits: List[Dict[str, Any]] = []
        self.err_msg = ''
        self.p_seq = 0
        self.cur_heading = '正文'

    def next_pid(self) -> str:
        self.p_seq += 1
        return f'P{self.p_seq:03d}'

    def load_comments(self, zf: zipfile.ZipFile, names: Set[str]) -> None:
        if 'word/comments.xml' not in names:
            return
        croot = ET.fromstring(zf.read('word/comments.xml'))
        for cnode in croot.findall(f'.//{W_PREFIX}comment'):
            cid = cnode.attrib.get(f'{W_PREFIX}id', '')
            if not cid:
                continue
            author = cnode.attrib.get(f'{W_PREFIX}author', '')
            ctext = norm_ws(''.join((t.text or '' for t in cnode.findall(f'.//{W_PREFIX}t'))))
            self.comments_by_id[cid] = {'comment_id': cid, 'author': author, 'text': ctext}

    @staticmethod
    def _linked_comment_ids(p_el: ET.Element) -> List[str]:
        found: List[str] = []
        for tag_name in ('commentRangeStart', 'commentReference'):
            for ce in p_el.findall(f'.//{W_PREFIX}{tag_name}'):
                cid_v = ce.attrib.get(f'{W_PREFIX}id', '')
                if cid_v and cid_v not in found:
                    found.append(cid_v)
        return found

    @staticmethod
    def _run_is_yellow(r_el: ET.Element) -> bool:
        rpr = r_el.find(f'{W_PREFIX}rPr')
        if rpr is None:
            return False
        hl = rpr.find(f'{W_PREFIX}highlight')
        if hl is not None and hl.attrib.get(f'{W_PREFIX}val', '').lower() in YELLOW_NAMES:
            return True
        shd = rpr.find(f'{W_PREFIX}shd')
        return shd is not None and shd.attrib.get(f'{W_PREFIX}fill', '').upper() in YELLOW_HEXES

    def _collect_runs(self, p_el: ET.Element) -> Tuple[str, List[str]]:
        full_pieces: List[str] = []
        active_hl: List[str] = []
        local_spans: List[str] = []

        def flush() -> None:
            if active_hl:
                sp = norm_ws(''.join(active_hl))
                if sp:
                    local_spans.append(sp)
                active_hl.clear()
        for r_el in p_el.findall(f'.//{W_PREFIX}r'):
            r_txt = ''.join((t.text or '' for t in r_el.findall(f'.//{W_PREFIX}t')))
            if r_txt:
                full_pieces.append(r_txt)
            if self._run_is_yellow(r_el) and r_txt:
                active_hl.append(r_txt)
            else:
                flush()
        flush()
        return (norm_ws(''.join(full_pieces)), local_spans)

    def _update_heading(self, p_el: ET.Element, full_p: str) -> None:
        pstyle_el = p_el.find(f'{W_PREFIX}pPr/{W_PREFIX}pStyle')
        pstyle = pstyle_el.attrib.get(f'{W_PREFIX}val', '') if pstyle_el is not None else ''
        is_heading = 'heading' in pstyle.lower() or '标题' in pstyle or bool(re.match('^(?:[一二三四五六七八九十]+、|\\d+\\.\\s)', full_p))
        if is_heading and len(full_p) <= 60:
            self.cur_heading = full_p

    def process_paragraph(self, p_el: ET.Element, in_table: bool=False) -> str:
        pid = self.next_pid()
        linked_cids = self._linked_comment_ids(p_el)
        (full_p, local_spans) = self._collect_runs(p_el)
        self._update_heading(p_el, full_p)
        p_comments = [self.comments_by_id[c] for c in linked_cids if c in self.comments_by_id]
        if not full_p:
            return full_p
        self.paragraphs.append({'paragraph_id': pid, 'section': self.cur_heading, 'in_table': in_table, 'text': full_p, 'comments': p_comments})
        self.yellow_hits.extend(({'paragraph_id': pid, 'section': self.cur_heading, 'span': sp, 'paragraph_text': full_p, 'comments': p_comments} for sp in local_spans))
        return full_p

    def process_table(self, tbl_el: ET.Element) -> None:
        tbl_rows: List[List[str]] = []
        for tr in tbl_el.findall(f'.//{W_PREFIX}tr'):
            row_cells = [norm_ws(' '.join((x for x in (self.process_paragraph(cp, in_table=True) for cp in tc.findall(f'{W_PREFIX}p')) if x))) for tc in tr.findall(f'.//{W_PREFIX}tc')]
            if any(row_cells):
                tbl_rows.append(row_cells)
        if tbl_rows:
            self.tables.append(tbl_rows)

    def process_body(self, body: ET.Element) -> None:
        for child in list(body):
            if child.tag == f'{W_PREFIX}p':
                self.process_paragraph(child, in_table=False)
            elif child.tag == f'{W_PREFIX}tbl':
                self.process_table(child)

    def as_result(self) -> Dict[str, Any]:
        return {'paragraphs': self.paragraphs, 'tables': self.tables, 'comments': list(self.comments_by_id.values()), 'yellow_hits': self.yellow_hits, 'error': self.err_msg}

class _aux_collectlib_c0_PlainState:

    def __init__(self, path: Path) -> None:
        self.path = path
        self.ext = path.suffix.lower()
        self.raw_paras: List[Tuple[str, str]] = []
        self.err = ''

    def _append_segments(self, label: str, text: str) -> None:
        for seg in re.split('\\n\\s*\\n', text or ''):
            cl = norm_ws(seg)
            if len(cl) >= 6:
                self.raw_paras.append((label, cl))

    def load_pdf(self) -> None:
        if fitz is not None:
            try:
                doc = fitz.open(str(self.path))
                for p_i in range(min(len(doc), 35)):
                    self._append_segments(f'p.{p_i + 1}', doc.load_page(p_i).get_text('text'))
                doc.close()
            except Exception as exc:
                self.err = f'pdf_err:{exc}'
        elif PdfReader is not None:
            try:
                rd = PdfReader(str(self.path))
                for (p_i, pg) in enumerate(rd.pages[:35]):
                    self._append_segments(f'p.{p_i + 1}', pg.extract_text())
            except Exception as exc:
                self.err = f'pdf_err:{exc}'

    def load_text(self) -> None:
        raw = self.path.read_text(encoding='utf-8-sig', errors='replace')
        sec = '正文'
        for blk in re.split('\\n\\s*\\n', raw):
            lines = blk.splitlines()
            head = lines[0].strip() if lines else ''
            if head.startswith('#'):
                sec = head.lstrip('#').strip()[:45]
            cl = norm_ws(blk)
            if len(cl) >= 6:
                self.raw_paras.append((sec, cl))

    def load(self) -> None:
        if self.ext == '.pdf':
            self.load_pdf()
        elif self.ext in {'.md', '.txt', '.tex'}:
            self.load_text()

    def build(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
        paragraphs: List[Dict[str, Any]] = []
        hits: List[Dict[str, Any]] = []
        for (idx, (sec, txt)) in enumerate(self.raw_paras, start=1):
            pid = f'P{idx:03d}'
            paragraphs.append({'paragraph_id': pid, 'section': sec, 'in_table': False, 'text': txt, 'comments': []})
            for m in MD_HIGHLIGHT_RX.finditer(txt):
                sp = norm_ws(m.group(1) or m.group(2) or '')
                if sp:
                    hits.append({'paragraph_id': pid, 'section': sec, 'span': sp, 'paragraph_text': txt, 'comments': []})
        return (paragraphs, hits, self.err)
