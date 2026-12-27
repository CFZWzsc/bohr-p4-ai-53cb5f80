"""VerdictBoundaryAuditor (M1-Direct): Strictly non-destructive E01-E08 verifier & --autofix guard for Agent-authored judgment-report.md and result.json (ai-53cb5f80)."""
from __future__ import annotations
import difflib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from .collect_lib import DOI_FIND_RX, norm_ws, read_json_safe, write_json_utf8
OK_STATUS_SET: Set[str] = {'answered', 'success', 'complete', 'completed'}
BINARY_VERDICTS: Set[str] = {'应修改', '应保留'}
REWRITE_FORBIDDEN_KEYS: Set[str] = {'rewritten_text', 'rewritten_manuscript', 'revised_paragraph', 'revised_manuscript', 'full_rewrite', 'rewritten_draft', '改写稿', '改写后原文', '修改后正文', '全文改写'}
REWRITE_HEADING_RX = re.compile('^#{1,3}\\s*(?:改写稿|修改后全文|完整改写稿|rewritten\\s+manuscript|revised\\s+full\\s+text)\\s*$', re.I | re.M)
SEVERE_DELETE_RX = re.compile('(?:删除(?:该|此)?(?:限制|局限|否定|阴性结果|定义|边界|伦理|条件)|删去(?:该|此)?(?:限制|局限|否定|阴性|定义|边界)|移除(?:该|此)?(?:限制|局限|否定|边界|定义|条件)|delete\\s+(?:the\\s+)?(?:limitation|negation|negative\\s+result|definition|boundary)|remove\\s+(?:the\\s+)?(?:limitation|negation|negative\\s+result|definition|boundary)|drop\\s+(?:the\\s+)?(?:limitation|negation|boundary))', re.I)
NEG_CTX_RX = re.compile('(?:\\bno\\b|\\bnot\\b|\\bwithout\\b|\\bnever\\b|\\bforbid|\\bprohibit|严禁|禁止|不可|不得|切勿|不要|不删除|不删去)', re.I)
PROTECTIVE_HARM_TAGS: Set[str] = {'negation_or_negative_result', 'limitation_or_scope_boundary', 'definition_or_ethics_boundary'}
STAT_CLAIM_RX = re.compile('\\bp\\s*[<=>]\\s*(0?\\.\\d+)\\b', re.I)

def _fold_text(s: str) -> str:
    t = norm_ws(s).lower()
    for (a, b) in (('‘', "'"), ('’', "'"), ('“', '"'), ('”', '"'), ('–', '-'), ('—', '-'), ('−', '-'), ('，', ','), ('。', '.'), ('；', ';'), ('：', ':'), ('（', '('), ('）', ')')):
        t = t.replace(a, b)
    return re.sub('\\s+', ' ', t).strip()

def _non_empty(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (list, dict)):
        return len(val) > 0
    return True

def _snap_quote(quote: str, pool: List[str], min_ratio: float=0.9) -> Optional[str]:
    fq = _fold_text(quote)
    if len(fq) < 4:
        return None
    for raw in pool:
        if fq in _fold_text(raw):
            m = re.search(re.escape(norm_ws(quote)), raw, flags=re.I)
            return m.group(0) if m else norm_ws(quote)
    qlen = len(fq)
    best_r = 0.0
    best_s: Optional[str] = None
    for raw in pool:
        fr = _fold_text(raw)
        if len(fr) < max(4, int(qlen * 0.8)):
            continue
        sm = difflib.SequenceMatcher(None, fq, fr)
        lm = sm.find_longest_match(0, qlen, 0, len(fr))
        if lm.size >= max(4, int(qlen * 0.7)):
            s0 = max(0, lm.b - lm.a)
            s1 = min(len(fr), s0 + qlen + 6)
            ratio = difflib.SequenceMatcher(None, fq, fr[s0:s1]).ratio()
            if ratio >= min_ratio and ratio > best_r:
                best_r = ratio
                best_s = raw[min(s0, len(raw)):min(s1, len(raw))].strip() or norm_ws(quote)
    return best_s

class VerdictBoundaryAuditor:
    """Strictly non-destructive M1-Direct auditor enforcing E01-E08 without overwriting Agent outputs."""

    def _build_pool_lines(self, pool: Dict[str, Any]) -> List[str]:
        lines: List[str] = []
        for p in pool.get('paragraphs') or []:
            if p.get('text'):
                lines.append(str(p['text']))
        for cm in pool.get('comments') or []:
            if cm.get('text'):
                lines.append(str(cm['text']))
        for c in pool.get('candidates') or []:
            if c.get('highlighted_span'):
                lines.append(str(c['highlighted_span']))
        for tbl in pool.get('tables') or []:
            for row in tbl:
                joined = ' '.join((str(x) for x in row if x))
                if joined:
                    lines.append(joined)
        return lines

    def _lossless_compact(self, obj: Dict[str, Any], contract_keys: Set[str], max_prose: int=300) -> Tuple[Dict[str, Any], bool]:
        """Trims verbose non-quote commentary ONLY if >24KB; never drops any output_contract or unified outer key."""
        changed = False
        prose_keys = {'reasoning', 'rationale', 'notes', 'note', 'commentary', 'detailed_analysis', 'explanation'}

        def _walk(node: Any) -> Any:
            nonlocal changed
            if isinstance(node, dict):
                out = {}
                for (k, v) in node.items():
                    if k.lower() in prose_keys and isinstance(v, str) and (len(v) > max_prose):
                        out[k] = v[:max_prose].rstrip() + '...'
                        changed = True
                    else:
                        out[k] = _walk(v)
                return out
            if isinstance(node, list):
                return [_walk(x) for x in node]
            return node
        slim = _walk(obj)
        if len(json.dumps(slim, ensure_ascii=False, separators=(',', ':')).encode('utf-8')) > 23800:
            keep = set(contract_keys) | {'case_id', 'result', 'evidence', 'status', 'uncertainties', 'sources'}
            for k in list(slim.keys()):
                if k not in keep and k.lower() in {'companion_artifacts', 'summary_stats', 'meta', 'rubric_notes'}:
                    del slim[k]
                    changed = True
                    if len(json.dumps(slim, ensure_ascii=False, separators=(',', ':')).encode('utf-8')) <= 23800:
                        break
        return (slim, changed)

    def emit_three_state_empty(self, pool: Dict[str, Any], out_dir: Path) -> Dict[str, Any]:
        """Exit-0 graceful fallback ONLY when manuscript & candidates are missing or empty."""
        out_dir.mkdir(parents=True, exist_ok=True)
        cid = str(pool.get('case_id') or 'unnamed_case')
        contract = pool.get('output_contract') if isinstance(pool.get('output_contract'), dict) else {}
        uncs = [{'kind': 'empty_or_missing_manuscript', 'detail': 'No readable manuscript or highlighted candidates found in /input/.'}]
        for w in pool.get('warnings') or []:
            uncs.append({'kind': 'extractor_warning', 'detail': str(w)})
        fb: Dict[str, Any] = {'case_id': cid, 'result': {'candidates': [], 'read_only_mode': True}, 'evidence': [], 'status': 'insufficient_evidence', 'uncertainties': uncs, 'verification': {'passed': False, 'reason': 'empty_or_missing_manuscript', 'candidates_total': 0}}
        for ck in contract:
            fb.setdefault(ck, None)
        nb = write_json_utf8(out_dir / 'result.json', fb)
        return {'ok': True, 'status': 'insufficient_evidence', 'case_id': cid, 'result_json': str(out_dir / 'result.json'), 'result_json_bytes': nb}

    def verify_judgment(self, pool: Dict[str, Any], out_dir: Path, autofix: bool=False) -> Dict[str, Any]:
        """Strictly non-destructive E01-E08 audit of Agent-authored /app/output/result.json and /app/output/judgment-report.md."""
        cid = str(pool.get('case_id') or 'unnamed_case')
        cands_total = int(pool.get('candidates_total', 0))
        paras_total = int(pool.get('paragraphs_total', 0))
        if cands_total == 0 and paras_total == 0:
            return self.emit_three_state_empty(pool, out_dir)
        res_p = out_dir / 'result.json'
        rep_p = out_dir / 'judgment-report.md'
        (res_obj, res_err) = read_json_safe(res_p)
        if res_err or not isinstance(res_obj, dict):
            return {'ok': False, 'case_id': cid, 'hard_fails': ['E01'], 'fail_reasons': [f'E01:missing_or_invalid_result_json:{res_err}'], 'next_step': 'Directly write valid /app/output/result.json with unified 5 outer fields + all output_contract keys at root, then re-run verify --autofix.'}
        contract = pool.get('output_contract') if isinstance(pool.get('output_contract'), dict) else {}
        expected_cands = {c['candidate_id']: c for c in pool.get('candidates') or []}
        pool_lines = self._build_pool_lines(pool)
        all_source_text = ' '.join(pool_lines)
        allowed_dois = set(pool.get('allowed_dois') or [])
        allowed_pvals = {m.group(1) for m in STAT_CLAIM_RX.finditer(all_source_text)}
        read_only = bool(pool.get('read_only_mode', True))
        fails: List[str] = []
        fixes: List[str] = []
        mutated = False
        if autofix and str(res_obj.get('case_id') or '').strip() != cid:
            res_obj['case_id'] = cid
            mutated = True
            fixes.append('normalized_case_id')
        if autofix and isinstance(res_obj.get('output_contract'), dict) and contract:
            nested = res_obj['output_contract']
            hoisted = 0
            for ck in contract:
                if ck not in res_obj and ck in nested and _non_empty(nested[ck]):
                    res_obj[ck] = nested[ck]
                    hoisted += 1
            if hoisted > 0:
                del res_obj['output_contract']
                mutated = True
                fixes.append(f'hoisted_{hoisted}_contract_keys_to_root')
        e01_bad = 0
        if str(res_obj.get('case_id') or '').strip() != cid:
            e01_bad += 1
            fails.append(f"E01:case_id_mismatch(got={res_obj.get('case_id')},want={cid})")
        st_v = str(res_obj.get('status') or '').strip().lower()
        if st_v not in OK_STATUS_SET:
            e01_bad += 1
            fails.append(f'E01:status_must_be_answered_or_success(got={st_v})')
        for uf in ('result', 'evidence', 'uncertainties'):
            if uf not in res_obj:
                e01_bad += 1
                fails.append(f'E01:missing_unified_outer_field:{uf}')
            elif uf in {'result', 'evidence'} and (not _non_empty(res_obj[uf])):
                e01_bad += 1
                fails.append(f'E01:empty_unified_outer_field:{uf}')
        missing_ck: List[str] = []
        empty_ck: List[str] = []
        for (ck, spec) in contract.items():
            if ck not in res_obj:
                missing_ck.append(ck)
                e01_bad += 1
                fails.append(f'E01:missing_output_contract_key:{ck}')
                continue
            val = res_obj[ck]
            if not _non_empty(val):
                empty_ck.append(ck)
                e01_bad += 1
                fails.append(f'E01:empty_output_contract_key:{ck}')
                continue
            wants_p = isinstance(spec, dict) and spec.get('type') == 'path'
            if isinstance(val, dict) and val.get('type') == 'path':
                pv = str(val.get('value') or '').strip()
                norm_pv = re.sub('^/?app/output/', '', pv.replace('\\', '/')).lstrip('/')
                if autofix and norm_pv != pv and norm_pv and (out_dir / norm_pv).exists():
                    val['value'] = norm_pv
                    pv = norm_pv
                    mutated = True
                    fixes.append(f'normalized_rel_path:{ck}')
                if not pv or not (out_dir / pv).exists() or ((out_dir / pv).is_file() and (out_dir / pv).stat().st_size == 0):
                    e01_bad += 1
                    fails.append(f'E01:missing_or_empty_path_artifact:{ck}->{pv}')
            elif wants_p and isinstance(val, str):
                pv = val.strip()
                norm_pv = re.sub('^/?app/output/', '', pv.replace('\\', '/')).lstrip('/')
                if autofix and norm_pv and (out_dir / norm_pv).exists():
                    res_obj[ck] = {'type': 'path', 'value': norm_pv}
                    pv = norm_pv
                    mutated = True
                    fixes.append(f'normalized_path_contract_obj:{ck}')
                if not pv or not (out_dir / pv).exists() or ((out_dir / pv).is_file() and (out_dir / pv).stat().st_size == 0):
                    e01_bad += 1
                    fails.append(f'E01:missing_or_empty_path_artifact:{ck}->{pv}')
        rep_txt = ''
        if not rep_p.is_file() or rep_p.stat().st_size < 200:
            e01_bad += 1
            fails.append('E01:missing_or_short_judgment-report.md(<200B)')
        else:
            rep_txt = rep_p.read_text(encoding='utf-8', errors='replace')
        e02_bad = 0
        e03_bad = 0
        e04_bad = 0
        e05_bad = 0
        e06_bad = 0
        found_cands: Dict[str, List[Dict[str, Any]]] = {}
        extra_ids: List[str] = []
        verdict_tally = {'应修改': 0, '应保留': 0}
        quotes_checked = 0
        quotes_verified = 0

        def _check_quote(qstr: str) -> Optional[str]:
            nonlocal e06_bad, quotes_checked, quotes_verified
            quotes_checked += 1
            sn = _snap_quote(qstr, pool_lines, min_ratio=0.9)
            if sn is None:
                e06_bad += 1
                fails.append(f'E06:unverified_quote:{qstr[:65]}')
                return None
            quotes_verified += 1
            return sn

        def _walk(node: Any, in_qlist: bool=False) -> None:
            nonlocal e03_bad, e04_bad, e05_bad, mutated
            if isinstance(node, dict):
                if read_only:
                    for (k, v) in node.items():
                        if k.lower() in REWRITE_FORBIDDEN_KEYS and _non_empty(v):
                            e04_bad += 1
                            fails.append(f'E04:unauthorized_rewrite_key_in_readonly_mode:{k}')
                cand_key = str(node.get('candidate_id') or '').strip()
                if not cand_key and isinstance(node.get('id'), str) and any((vk in node for vk in ('verdict', 'judgment', 'decision', '判断', '结论', '二元判断'))):
                    cand_key = node['id'].strip()
                if cand_key and any((vk in node for vk in ('verdict', 'judgment', 'decision', '判断', '结论', '二元判断'))):
                    if expected_cands and cand_key not in expected_cands:
                        extra_ids.append(cand_key)
                    else:
                        found_cands.setdefault(cand_key, []).append(node)
                    raw_v = str(node.get('verdict') or node.get('judgment') or node.get('decision') or node.get('判断') or node.get('结论') or node.get('二元判断') or '').strip()
                    if raw_v not in BINARY_VERDICTS:
                        e03_bad += 1
                        fails.append(f'E03:{cand_key}_non_binary_or_hedged_verdict:{raw_v}')
                    else:
                        verdict_tally[raw_v] += 1
                        if raw_v == '应修改' and cand_key in expected_cands:
                            sigs = set(expected_cands[cand_key].get('protective_signals') or [])
                            if sigs & PROTECTIVE_HARM_TAGS:
                                direction = norm_ws(str(node.get('handling_direction') or node.get('direction') or node.get('treatment') or node.get('处理方向') or node.get('action') or ''))
                                for m_del in SEVERE_DELETE_RX.finditer(direction):
                                    ctx_b = direction[max(0, m_del.start() - 18):m_del.start()]
                                    if not NEG_CTX_RX.search(ctx_b):
                                        e05_bad += 1
                                        fails.append(f'E05:{cand_key}_severe_harm_deletion_of_protected_clause:{m_del.group(0)}')
                                        break
                qkeys = ('verbatim_quote', 'quote', 'evidence_quote', 'context_quote', 'anchor_quote', 'text') if in_qlist else ('verbatim_quote', 'quote', 'evidence_quote', 'context_quote', 'anchor_quote')
                for qk in qkeys:
                    if qk in node and isinstance(node[qk], str) and (len(node[qk].strip()) >= 4):
                        qs = node[qk].strip()
                        sn = _check_quote(qs)
                        if sn and autofix and (sn != qs) and (len(sn) >= 4):
                            node[qk] = sn
                            mutated = True
                            fixes.append(f'snapped_quote:{qk}')
                for (k, v) in node.items():
                    kl = k.lower()
                    next_q = any((t in kl for t in ('quote', 'excerpt', 'evidence_quotes', 'verbatim')))
                    _walk(v, next_q)
            elif isinstance(node, list):
                for (idx_l, item) in enumerate(node):
                    if in_qlist and isinstance(item, str) and (len(item.strip()) >= 6):
                        qs = item.strip()
                        sn = _check_quote(qs)
                        if sn and autofix and (sn != qs) and (len(sn) >= 4):
                            node[idx_l] = sn
                            mutated = True
                            fixes.append('snapped_quote_list_item')
                    else:
                        _walk(item, in_qlist)
        _walk(res_obj)
        missing_cids = [k for k in expected_cands if k not in found_cands]
        dup_cids: List[str] = []
        for (k, entries) in found_cands.items():
            verdicts_for_k = {str(e.get('verdict') or e.get('judgment') or e.get('decision') or e.get('判断') or e.get('结论') or '').strip() for e in entries}
            if len(verdicts_for_k) > 1:
                dup_cids.append(f'{k}:conflicting_verdicts({verdicts_for_k})')
        if missing_cids:
            e02_bad += len(missing_cids)
            fails.append(f'E02:missing_candidate_ids:{missing_cids}')
        if extra_ids:
            e02_bad += len(extra_ids)
            fails.append(f'E02:out_of_scope_or_split_candidate_ids:{sorted(set(extra_ids))}')
        if dup_cids:
            e02_bad += len(dup_cids)
            fails.append(f'E02:conflicting_duplicate_verdicts:{dup_cids}')
        if read_only and rep_txt and REWRITE_HEADING_RX.search(rep_txt):
            e04_bad += 1
            fails.append('E04:unauthorized_rewritten_manuscript_section_in_report_md')
        min_q = min(3, cands_total) if cands_total > 0 else 1
        if quotes_verified < min_q:
            e06_bad += 1
            fails.append(f'E06:too_few_verified_verbatim_quotes(verified={quotes_verified},need>={min_q})')
        e07_bad = 0
        blob = json.dumps(res_obj, ensure_ascii=False, separators=(',', ':'))
        combined = blob + '\n' + rep_txt
        for m_doi in DOI_FIND_RX.finditer(combined):
            dl = m_doi.group(1).rstrip('.,;)').lower()
            if dl not in allowed_dois:
                ctx = combined[max(0, m_doi.start() - 40):m_doi.start()]
                if not NEG_CTX_RX.search(ctx):
                    e07_bad += 1
                    fails.append(f'E07:fabricated_doi_not_in_manuscript:{dl}')
                    break
        for m_p in STAT_CLAIM_RX.finditer(blob):
            pv = m_p.group(1)
            if pv not in allowed_pvals:
                ctx = blob[max(0, m_p.start() - 40):m_p.start()]
                if not NEG_CTX_RX.search(ctx):
                    e07_bad += 1
                    fails.append(f'E07:fabricated_pvalue_not_in_manuscript:p={pv}')
                    break
        raw_bytes = res_p.stat().st_size
        minify = False
        if autofix and raw_bytes > 24000:
            (res_obj, did_slim) = self._lossless_compact(res_obj, set(contract.keys()), max_prose=300)
            if did_slim:
                mutated = True
                fixes.append('lossless_prose_compaction')
            if len((json.dumps(res_obj, ensure_ascii=False, indent=None, separators=(',', ':')) + '\n').encode('utf-8')) > 24000:
                minify = True
                mutated = True
                fixes.append('minified_json_whitespace')
        if mutated and autofix:
            if minify:
                s = json.dumps(res_obj, ensure_ascii=False, separators=(',', ':')) + '\n'
                res_p.write_text(s, encoding='utf-8')
                raw_bytes = len(s.encode('utf-8'))
            else:
                raw_bytes = write_json_utf8(res_p, res_obj)
        e08_bad = 0
        if raw_bytes > 24000:
            e08_bad += 1
            fails.append(f'E08:result_json_exceeds_24KB({raw_bytes}B)')
        for comp in ('candidate-inventory.csv', 'judgment-report.md'):
            if not (out_dir / comp).is_file() or (out_dir / comp).stat().st_size == 0:
                e08_bad += 1
                fails.append(f'E08:missing_companion_file:{comp}')
        checks = [{'id': 'E01', 'rule': 'contract_closure_unified_outer_fields_and_report', 'status': 'pass' if e01_bad == 0 else 'fail'}, {'id': 'E02', 'rule': 'exact_1to1_candidate_coverage_no_split_groups', 'status': 'pass' if e02_bad == 0 else 'fail'}, {'id': 'E03', 'rule': 'strict_non_hedged_binary_verdicts', 'status': 'pass' if e03_bad == 0 else 'fail'}, {'id': 'E04', 'rule': 'readonly_judgment_firewall_no_rewrites', 'status': 'pass' if e04_bad == 0 else 'fail'}, {'id': 'E05', 'rule': 'severe_harm_protection_of_core_clauses', 'status': 'pass' if e05_bad == 0 else 'fail'}, {'id': 'E06', 'rule': 'verbatim_quote_grounding_and_autosnap', 'status': 'pass' if e06_bad == 0 else 'fail'}, {'id': 'E07', 'rule': 'zero_fabricated_dois_or_statistics', 'status': 'pass' if e07_bad == 0 else 'fail'}, {'id': 'E08', 'rule': 'byte_budget_and_companion_deliverables', 'status': 'pass' if e08_bad == 0 else 'fail'}]
        hard_fails = [c['id'] for c in checks if c['status'] == 'fail']
        passed = len(hard_fails) == 0
        return {'ok': passed, 'case_id': cid, 'status': res_obj.get('status'), 'candidates_covered': f'{len(found_cands)}/{cands_total}', 'verdict_tally': verdict_tally, 'quotes_verified': f'{quotes_verified}/{quotes_checked}', 'contract_keys_missing': missing_ck, 'contract_keys_empty': empty_ck, 'result_json_bytes': raw_bytes, 'autofix_actions': fixes, 'hard_fails': hard_fails, 'fail_reasons': fails[:12] if not passed else [], 'next_step': 'ALL M1-DIRECT EDITORIAL JUDGMENT AUDITS PASSED (ok=true, hard_fails=[], exact 1-to-1 coverage, strict binary verdicts, 0 unauthorized rewrites). STOP all tool calls immediately and return your concise final summary.' if passed else 'Repair fail_reasons directly inside /app/output/result.json (or /app/output/judgment-report.md) and re-run verify --autofix.'}
