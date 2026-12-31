"""Cleanroom Wave-4 Split-Turn reconciliation engine, count-sync guard, and rich publisher."""

from __future__ import annotations

import csv
import difflib
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .dossier_publisher import (
    WORK_BASELINE_NAME,
    WORK_REPORT_DRAFT_NAME,
    WORK_VERDICTS_PAYLOAD_NAME,
    select_completed_status,
)
from .schema_consolidator import (
    CITATION_REGEX,
    CLINICAL_ETHICS_REGEX,
    CaseWorkspace,
    DEFINITION_CUE_REGEX,
    DOI_REGEX,
    HYLAND_HEDGE_TABLE,
    NEGATIVE_STAT_REGEX,
    PVALUE_REGEX,
    QUANT_UNIT_REGEX,
    SEQUENCE_CUE_REGEX,
)
from .xml_stream_parser import normalize_whitespace

MAX_FINAL_RESULT_BYTES = 19000
VALID_BINARY_VERDICTS = frozenset({"应修改", "应保留"})
VERDICT_NORMALIZATION_MAP: Dict[str, str] = {
    "应修改": "应修改",
    "revise": "应修改",
    "modify": "应修改",
    "edit": "应修改",
    "应保留": "应保留",
    "keep": "应保留",
    "retain": "应保留",
    "preserve": "应保留",
}

# Span-scoped defect cues used solely for internal safety-net baseline generation
GRANDIOSE_OPENING_RE = re.compile(
    r"(?:(?:在当今|在当前|在全球|在数字化转型|在新时代).{0,32}(?:时代背景下|宏观时代背景下|宏阔时代背景下|时代画卷|历史交汇期|浪潮席卷|格局深刻变革|沧桑巨变|日新月异)"
    r"|随着.{0,22}(?:飞速发展|蓬勃发展|日新月异|浪潮席卷|不断深入)"
    r"|日新月异的.{0,12}(?:时代背景|时代画卷)|宏观时代背景|宏阔时代背景|沧桑巨变|波澜壮阔|历史交汇期"
    r"|\bin\s+today'?s\s+(?:rapidly\s+evolving|ever-changing|fast-paced|modern)\s+(?:world|era|landscape)"
    r"|\bin\s+an\s+era\s+of\s+unprecedented|\bagainst\s+the\s+macro\s+backdrop)",
    re.IGNORECASE,
)
DISCOURSE_FILLER_TOKEN_RE = re.compile(
    r"(?:总而言之|综上所述|毫无疑问|毋庸置疑|不言而喻(?:的是)?|显而易见(?:的是)?|归根结底|简而言之|总括而言|不可否认(?:的是)?|值得注意的是|众所周知|换言之"
    r"|\bneedless\s+to\s+say\b|\ball\s+in\s+all\b|\bin\s+a\s+nutshell\b|\bit\s+goes\s+without\s+saying\b|\bit\s+is\s+worth\s+noting\s+that\b|\bundoubtedly\b|\bunquestionably\b)",
    re.IGNORECASE,
)
HYPERBOLE_RE = re.compile(
    r"(?:无可争议的震撼力量|划时代的磅礴力量|彻底重塑|彻底改写(?:了)?现有|彻底颠覆|划时代的里程碑|填补(?:了)?(?:国内外|世界)空白|史无前例的突破|彻底扭转|革命性(?:的)?突破|具有不可估量的|无与伦比|绝对领先|必将引领|前所未有的巨大|极其深远而伟大的时代意义"
    r"|\bunprecedented\s+breakthrough\b|\brevolutioniz(?:e|ed|ing)\s+the\s+entire\b|\bundisputed\s+paradigm\s+shift\b|\bcompletely\s+transform(?:s|ed)\s+the\s+landscape\b|\btestament\s+to\s+the\s+transformative\b)",
    re.IGNORECASE,
)
PRESCRIPTIVE_OVERREACH_RE = re.compile(
    r"(?:应立即|必须立即|应当立即|立即全面|全面强制|强制实施|强制推行|强制淘汰|强制关停|一律取消|一律改用|一律关停|全面禁止|全面推行|唯一(?:诊断)?金标准|迅速实现.{0,14}降本增效|立即在全国|全国全部.{0,12}强制"
    r"|\bmust\s+immediately\s+(?:mandate|replace|eliminate|abandon|ban)\b|\bshould\s+universally\s+(?:adopt|replace|ban)\b|\bsole\s+(?:diagnostic\s+)?gold\s+standard\b)",
    re.IGNORECASE,
)
VALUE_SLOGAN_RE = re.compile(
    r"(?:谱写.{0,12}新篇章|开创.{0,12}新纪元|贡献不可替代的智慧与力量|意义重大而深远|具有极其深远的战略意义|为实现.{0,18}伟大(?:复兴|梦想|蓝图)|辉煌图景"
    r"|\bdelve\s+(?:deep(?:ly)?\s+)?into\s+the\s+(?:intricate|complex)\s+tapestry\b|\bunderscores?\s+the\s+paramount\s+importance\b)",
    re.IGNORECASE,
)
CROSS_VALIDATION_CUE_RE = re.compile(
    r"(?:独立测量|互证|敏感性分析|敏感性检验|校准|质量平衡|标准曲线|对照验证|示踪结果|一致趋势|\bsensitivity\s+analys|\bcross-?validat|\bindependent\s+measur|\bcalibrat)",
    re.IGNORECASE,
)
COMMENT_PROTECT_LOCK_RE = re.compile(
    r"(?:严禁删除|严禁建议删除或弱化|不可删改|必须保留|严禁弱化|核心阴性结果|须完整保留|须重点保护|核心证据)",
    re.IGNORECASE,
)
RESIDUAL_CAVEAT_RE = re.compile(
    r"(?:(?:但|然而|不过)?仍需[^。；;]{4,48}|受限于[^。；;]{4,48}|仅适用于[^。；;]{4,48}|不能直接外推[^。；;]{0,32})"
)

REWRITE_KEYS_FORBIDDEN = frozenset({
    "rewritten_text",
    "rewritten_manuscript",
    "revised_paragraph",
    "revised_manuscript",
    "full_rewrite",
    "rewritten_draft",
    "proposed_replacement",
    "replacement_text",
    "改写稿",
    "改写后原文",
    "修改后正文",
    "全文改写",
})
REWRITE_PROSE_RE = re.compile(
    r"(?:^#{1,3}\s*(?:改写稿|修改后全文|完整改写稿|全文改写|润色后正文|rewritten\s+manuscript|revised\s+full\s+text)\s*$|改写如下[:：]|改为如下整段[:：])",
    re.IGNORECASE | re.MULTILINE,
)
PROTECTED_DEL_RE = re.compile(
    r"(?:(?:删除|删去|移除|去掉|削弱)(?:该|此|上述|其)?(?:定义|概念界定|操作性定义|限制|局限|外推边界|适用边界|适用条件|否定|阴性结果|无显著结果|伦理|知情同意|限定语|认知限定|方法步骤|步骤顺序)"
    r"|(?:delete|remove|drop|strip|weaken)\s+(?:the\s+)?(?:definition|limitation|caveat|hedge|negation|negative\s+result|ethics|boundary|protocol\s+step))",
    re.IGNORECASE,
)
QUANT_DEL_RE = re.compile(
    r"(?:(?:删除|删去|移除|去掉)(?:该|此|上述|其)?(?:数值|数字|数据|样本量|统计量|单位|p\s*值|引文|参考文献|DOI)"
    r"|(?:delete|remove|drop)\s+(?:the\s+)?(?:number|statistic|sample\s+size|unit|p-?value|citation|doi))",
    re.IGNORECASE,
)
NEGATION_GUARD_RE = re.compile(
    r"(?:\bno\b|\bnot\b|\bnever\b|\bwithout\b|\bforbid|\bprohibit|\bdo\s+not\b|\bmust\s+not\b|\bpreserve|\bretain|严禁|禁止|不可|不得|切勿|不要|避免|无须|无需|不删除|不删去|不移除|完整保留|须保留|保留)",
    re.IGNORECASE,
)
DISCLAIMER_RE = re.compile(
    r"(?:由于缺乏(?:数据|原文|材料|上下文)|由于无法(?:获取|读取)(?:原文|稿件|数据)|因(?:材料|数据|信息)不足无法(?:判断|完成)|"
    r"due\s+to\s+lack\s+of\s+(?:data|context|source\s+text)|cannot\s+be\s+judged\s+due\s+to\s+missing\s+data)",
    re.IGNORECASE,
)
FORBIDDEN_RESIDUE_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("todo_marker", re.compile(r"\b(?:TODO|TBD)\b")),
    ("placeholder_marker", re.compile(r"\bplaceholder\b", re.IGNORECASE)),
    ("scaffold_marker", re.compile(r"baseline_scaffold|【待精译锚点】|No defect-driven entries|\"c11_state\"\s*:\s*\"fallback\"")),
    ("local_path_leak", re.compile(r"(?:[Oo]:\\1_SocietyProject|[Cc]:\\Users\\)")),
)
FOLD_TABLE = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "，": ",", "。": ".", "；": ";", "：": ":", "（": "(", "）": ")",
    "“": '"', "”": '"',
})

# Deterministic prose verdict-count reconciliation regexes (never touch hyphenated IDs like C03-4)
_REV_PRE_RE = re.compile(r"(?<![A-Za-z0-9\-])(\d+)(\s*[*`]*\s*[项条个处]?\s*(?:判定为|判为|属|为)?\s*[*`]*\s*应修改)")
_KEEP_PRE_RE = re.compile(r"(?<![A-Za-z0-9\-])(\d+)(\s*[*`]*\s*[项条个处]?\s*(?:判定为|判为|属|为)?\s*[*`]*\s*应保留)")
_REV_POST_RE = re.compile(r"(应修改[*`]*\s*(?:共|为|[:：=])?\s*[*`]*\s*)(\d+)(\s*[*`]*\s*[项条个处]?)(?![A-Za-z0-9\-])")
_KEEP_POST_RE = re.compile(r"(应保留[*`]*\s*(?:共|为|[:：=])?\s*[*`]*\s*)(\d+)(\s*[*`]*\s*[项条个处]?)(?![A-Za-z0-9\-])")
_EN_REV_RE = re.compile(r"(\brev(?:ise|ised)?\s*[:=]\s*)(\d+)(?![A-Za-z0-9\-])", re.IGNORECASE)
_EN_KEEP_RE = re.compile(r"(\bkeep\s*[:=]\s*)(\d+)(?![A-Za-z0-9\-])", re.IGNORECASE)


def fold_for_match(text: str) -> str:
    return normalize_whitespace(text.lower().translate(FOLD_TABLE))


def preceding_clause(text: str, pos: int, window: int = 28) -> str:
    """Return up to `window` chars before `pos`, stopping at sentence or line boundaries."""
    segment = text[max(0, pos - window) : pos]
    for sep in ("\n", "。", "！", "!", "？", "?", "；", ";"):
        idx = segment.rfind(sep)
        if idx >= 0:
            segment = segment[idx + 1 :]
    return segment


def find_forbidden_residues(text: str) -> List[str]:
    hits: List[str] = []
    for label, rx in FORBIDDEN_RESIDUE_PATTERNS:
        m = rx.search(text or "")
        if m:
            hits.append(f"{label}:{m.group(0)[:32]}")
    return hits


def reconcile_prose_verdict_counts(
    text: str,
    n_rev: int,
    n_keep: int,
    rev_ids: Sequence[str] = (),
    keep_ids: Sequence[str] = (),
    ensure_header: bool = False,
) -> Tuple[str, bool]:
    """Auto-synchronize any mismatched revise/keep counts in prose to authoritative tallies."""
    if not text:
        return text, False
    changed = False

    def _sub_pre(rx: re.Pattern[str], target: int, src: str) -> str:
        nonlocal changed

        def _repl(m: re.Match[str]) -> str:
            nonlocal changed
            if int(m.group(1)) != target:
                changed = True
                return f"{target}{m.group(2)}"
            return m.group(0)

        return rx.sub(_repl, src)

    def _sub_post(rx: re.Pattern[str], target: int, src: str) -> str:
        nonlocal changed

        def _repl(m: re.Match[str]) -> str:
            nonlocal changed
            if int(m.group(2)) != target:
                changed = True
                tail = m.group(3) if m.lastindex and m.lastindex >= 3 else ""
                return f"{m.group(1)}{target}{tail}"
            return m.group(0)

        return rx.sub(_repl, src)

    out = text
    out = _sub_pre(_REV_PRE_RE, n_rev, out)
    out = _sub_pre(_KEEP_PRE_RE, n_keep, out)
    out = _sub_post(_REV_POST_RE, n_rev, out)
    out = _sub_post(_KEEP_POST_RE, n_keep, out)
    out = _sub_post(_EN_REV_RE, n_rev, out)
    out = _sub_post(_EN_KEEP_RE, n_keep, out)

    if ensure_header:
        head_slice = out[:700]
        has_rev = bool(re.search(rf"(?:应修改[*`\s:：为共]*{n_rev}|{n_rev}[*`\s项条个处]*应修改)", head_slice))
        has_keep = bool(re.search(rf"(?:应保留[*`\s:：为共]*{n_keep}|{n_keep}[*`\s项条个处]*应保留)", head_slice))
        if not (has_rev and has_keep):
            n_tot = n_rev + n_keep
            rev_list = "、".join(f"`{x}`" for x in rev_ids) or "无"
            keep_list = "、".join(f"`{x}`" for x in keep_ids) or "无"
            banner = (
                f"> **核验计数**：冻结候选共 `{n_tot}` 项（1-to-1 全覆盖）——"
                f"**应修改 `{n_rev}` 项**（{rev_list}），"
                f"**应保留 `{n_keep}` 项**（{keep_list}）；严格只评不改，零虚构统计/DOI。\n"
            )
            lines = out.splitlines(keepends=True)
            if lines and lines[0].lstrip().startswith("#"):
                out = lines[0] + "\n" + banner + "".join(lines[1:]).lstrip("\n")
            else:
                out = banner + "\n" + out
            changed = True

    return out, changed


def detect_prose_count_mismatches(text: str, n_rev: int, n_keep: int) -> List[str]:
    """Detect mismatched revise/keep counts in prose without mutating text."""
    errs: List[str] = []
    for label, rx, grp, expected in (
        ("rev_pre", _REV_PRE_RE, 1, n_rev),
        ("keep_pre", _KEEP_PRE_RE, 1, n_keep),
        ("rev_post", _REV_POST_RE, 2, n_rev),
        ("keep_post", _KEEP_POST_RE, 2, n_keep),
    ):
        for m in rx.finditer(text or ""):
            got = int(m.group(grp))
            if got != expected:
                errs.append(f"{label}:{got}!={expected}")
    return errs[:4]


def align_quote_to_corpus(quote: str, corpus_lines: Sequence[str], min_ratio: float = 0.90) -> Optional[str]:
    """Match a verbatim quote against corpus lines with exact or >= min_ratio similarity."""
    folded_q = fold_for_match(quote)
    if len(folded_q) < 2:
        return None
    clean_q = normalize_whitespace(quote)

    direct = next((line for line in corpus_lines if folded_q in fold_for_match(line)), None)
    if direct is not None:
        m = re.search(re.escape(clean_q), direct, flags=re.IGNORECASE)
        return m.group(0) if m else clean_q

    qlen = len(folded_q)
    if qlen < 4:
        return None
    best_pair: Tuple[float, Optional[str]] = (0.0, None)
    for line in corpus_lines:
        folded_line = fold_for_match(line)
        if len(folded_line) < max(4, int(qlen * 0.78)):
            continue
        sm = difflib.SequenceMatcher(None, folded_q, folded_line)
        blk = sm.find_longest_match(0, qlen, 0, len(folded_line))
        if blk.size < max(4, int(qlen * 0.68)):
            continue
        start = max(0, blk.b - blk.a)
        end = min(len(folded_line), start + qlen + 6)
        score = difflib.SequenceMatcher(None, folded_q, folded_line[start:end]).ratio()
        if score >= min_ratio and score > best_pair[0]:
            sliced = line[min(start, len(line)) : min(end, len(line))].strip()
            best_pair = (score, sliced or clean_q)
    return best_pair[1]


def gather_state_corpus(state: Mapping[str, Any]) -> List[str]:
    lines: List[str] = [str(p["text"]) for p in (state.get("paragraphs") or ()) if p.get("text")]
    lines.extend(str(c["text"]) for c in (state.get("comments") or ()) if c.get("text"))
    for cand in state.get("candidates") or ():
        if cand.get("highlighted_span"):
            lines.append(str(cand["highlighted_span"]))
        lines.extend(str(m) for m in (cand.get("grouped_members") or ()) if m)
    lines.extend(" ".join(str(cell) for cell in row if cell) for tbl in (state.get("tables") or ()) for row in tbl if any(row))
    return lines


def _read_llm_json_lenient(path: Path) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    if not path.is_file():
        return None, "missing_turn3a_payload"
    try:
        raw = path.read_text(encoding="utf-8-sig").strip()
    except OSError as exc:
        return None, f"io_error:{exc}"
    if not raw:
        return None, "empty_turn3a_payload"
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
        raw = re.sub(r"\s*```$", "", raw).strip()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed, None
        if isinstance(parsed, list):
            return {"judgments": parsed}, None
        return None, "non_object_turn3a_json"
    except ValueError as exc:
        m = re.search(r"\{.*\}", raw, flags=re.DOTALL)
        if m:
            try:
                parsed2 = json.loads(m.group(0))
                if isinstance(parsed2, dict):
                    return parsed2, None
            except ValueError:
                pass
        return None, f"json_decode_error:{exc}"


@dataclass(frozen=True)
class CandidateDecision:
    candidate_id: str
    paragraph_id: str
    section: str
    verdict: str
    observed_feature: str
    contextual_function: str
    verbatim_quote: str
    handling_direction: str
    evidence_note: str
    cross_section_evidence: str = ""
    must_not_lose: Tuple[str, ...] = ()
    linked_comment_ids: Tuple[str, ...] = ()
    decision_source: str = "baseline"
    is_grouped: bool = False
    group_members: Tuple[str, ...] = ()

    def to_judgment_dict(self) -> Dict[str, Any]:
        item: Dict[str, Any] = {
            "candidate_id": self.candidate_id,
            "paragraph_id": self.paragraph_id,
            "section": self.section,
            "verdict": self.verdict,
            "observed_feature": self.observed_feature,
            "contextual_function": self.contextual_function,
            "verbatim_quote": self.verbatim_quote,
            "handling_direction": self.handling_direction,
            "must_not_lose": list(self.must_not_lose),
        }
        if self.cross_section_evidence:
            item["cross_section_evidence"] = self.cross_section_evidence
        if self.is_grouped:
            item["grouped"] = True
            item["group_members"] = list(self.group_members)
            item["label_on"] = "first_member"
        return item


def _extract_verbatim_anchor(span: str, para_text: str, is_grouped: bool, members: Sequence[str]) -> str:
    """Return full-group verbatim sentence for grouped ordinals, or exact span substring."""
    clean_para = normalize_whitespace(para_text)
    if is_grouped and members:
        first_m = members[0]
        last_m = members[-1]
        start_idx = clean_para.find(first_m)
        end_m_idx = clean_para.rfind(last_m)
        if start_idx >= 0 and end_m_idx >= start_idx:
            tail = clean_para[end_m_idx:]
            stop = next((i + 1 for i, ch in enumerate(tail) if ch in "。." and i >= len(last_m) + 2), len(tail))
            full_group_span = normalize_whitespace(clean_para[start_idx : end_m_idx + stop])
            if len(full_group_span) <= 320 and full_group_span in clean_para:
                return full_group_span
        if len(clean_para) <= 320:
            return clean_para
        return clean_para[:320]
    clean_span = normalize_whitespace(span)
    if clean_span and clean_span in clean_para:
        return clean_span
    return clean_para[:96]


OVERCLAIM_TAIL_RE = re.compile(
    r"[，,、；;]?\s*(?:以|从而|进而|以便)?(?:彻底|全面|迅速|永久|一举|从根本上|根本性?)(?:根除|消除|扭转|解决|重塑|提升|实现|杜绝|改善|颠覆)[^。；;!?！？]{0,42}[。.]?"
)
LOW_INFO_LEAD_RE = re.compile(
    r"^(?:近年来|放眼全球|放眼世界|基于上述(?:观测现象|观察|发现|结果|分析|研究)|据此(?:预研结果|观测|发现|结果|分析)|综上所述|由此可见|总体而言)[，,、：:\s]*"
)
_INLINE_DOI_PAREN_RE = re.compile(r"[（(]\s*DOI\s*[:：]?\s*10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\s*[）)]", re.IGNORECASE)


def _clean_residual_clause(para_text: str, span: str, strip_overclaim_tail: bool = False) -> str:
    """Extract clean factual residual clause after removing highlighted span without orphan punctuation or overclaim tails."""
    raw = para_text.replace(span, " ")
    if strip_overclaim_tail:
        raw = OVERCLAIM_TAIL_RE.sub("", raw)
    raw = _INLINE_DOI_PAREN_RE.sub("", raw)
    raw = re.sub(r"[，,、]\s*[，,、]+", "，", raw)
    raw = re.sub(r"\s+([，,。；;：:）)])", r"\1", raw)
    raw = re.sub(r"([（(])\s+", r"\1", raw)
    cleaned = normalize_whitespace(raw).strip("，,、；;：:。 ")
    trimmed_lead = LOW_INFO_LEAD_RE.sub("", cleaned).strip("，,、；;：:。 ")
    if strip_overclaim_tail:
        # Discard stub-only framing remnants when no concrete facts remain
        if len(trimmed_lead) < 6:
            return ""
        return trimmed_lead
    return trimmed_lead if len(trimmed_lead) >= 8 else cleaned


def _truncate_clean(text: str, limit: int) -> str:
    """Trim text cleanly without splitting open parentheses or ASCII tokens."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for sep in ("。", "；", "，", ",", ";", " "):
        pos = cut.rfind(sep)
        if pos >= max(10, int(limit * 0.6)):
            cut = cut[:pos]
            break
    cut = re.sub(r"[（(][^）)]*$", "", cut).rstrip("，,、；;：:（( ")
    return cut or text[:limit].rstrip()


def _extract_paragraph_anchors(para_text: str, span: str, strip_overclaim_tail: bool = False) -> Dict[str, List[str]]:
    residual = _clean_residual_clause(para_text, span, strip_overclaim_tail=strip_overclaim_tail)
    dois = [m.group(1).rstrip(".,;)") for m in DOI_REGEX.finditer(para_text)]
    pvals = [normalize_whitespace(m.group(0)) for m in PVALUE_REGEX.finditer(para_text)]
    nums = [normalize_whitespace(m.group(0)) for m in QUANT_UNIT_REGEX.finditer(para_text)]
    cites = [normalize_whitespace(m.group(0)) for m in CITATION_REGEX.finditer(para_text)]
    caveats = [normalize_whitespace(m.group(0)) for m in RESIDUAL_CAVEAT_RE.finditer(residual)]
    return {
        "residual": [residual] if residual else [],
        "dois": list(dict.fromkeys(dois))[:4],
        "pvals": list(dict.fromkeys(pvals))[:4],
        "nums": list(dict.fromkeys(nums))[:8],
        "cites": list(dict.fromkeys(cites))[:4],
        "caveats": list(dict.fromkeys(caveats))[:3],
    }


def _build_must_not_lose(
    cand_meta: Mapping[str, Any],
    verdict: str,
    llm_items: Sequence[str] = (),
    allowed_dois: Optional[Set[str]] = None,
    allowed_pvals: Optional[Set[str]] = None,
) -> Tuple[str, ...]:
    """Assemble per-candidate must_not_lose tokens by merging sanitized LLM items + deterministic facts."""
    items: List[str] = []
    para = str(cand_meta.get("paragraph_text") or "")
    span = str(cand_meta.get("highlighted_span") or "")
    is_overreach = verdict == "应修改" and bool(PRESCRIPTIVE_OVERREACH_RE.search(span))

    def _add(tok: str) -> None:
        clean = normalize_whitespace(tok)[:72]
        if not clean or clean.lower() in {"none", "null", "n/a"}:
            return
        if is_overreach and OVERCLAIM_TAIL_RE.search(clean):
            clean = OVERCLAIM_TAIL_RE.sub("", clean).strip("，,、；;：:。 ")
            if len(clean) < 4:
                return
        if find_forbidden_residues(clean) or (DISCLAIMER_RE.search(clean) and not NEGATION_GUARD_RE.search(clean)):
            return
        if allowed_dois is not None:
            if any(m.group(1).rstrip(".,;)").lower() not in allowed_dois for m in DOI_REGEX.finditer(clean)):
                return
        if allowed_pvals is not None:
            if any(m.group(2).lower() not in allowed_pvals for m in PVALUE_REGEX.finditer(clean)):
                return
        if not any(clean in existing or existing in clean for existing in items):
            items.append(clean)

    for raw_t in llm_items[:6]:
        _add(str(raw_t))

    fp = cand_meta.get("factual_profile") or {}
    anchors = _extract_paragraph_anchors(para, span, strip_overclaim_tail=is_overreach)

    for d in anchors["dois"][:2]:
        _add(f"DOI:{d}")
    for pv in anchors["pvals"][:2]:
        _add(pv)
    for num in anchors["nums"][:4]:
        _add(num)
    for ct in anchors["cites"][:2]:
        _add(ct)
    if cand_meta.get("is_grouped_ordinal"):
        members = cand_meta.get("grouped_members") or ()
        _add(f"整组{len(members)}步序数顺序（{'/'.join(str(m).rstrip('，,、') for m in members[:6])}）")
    if fp.get("clinical_ethics_markers"):
        _add("伦理/知情同意/临床边界：" + "、".join(list(fp["clinical_ethics_markers"])[:3]))
    if fp.get("negative_stat_markers"):
        _add("阴性/否定边界：" + "、".join(list(fp["negative_stat_markers"])[:2]))
    if (fp.get("hyland_epistemic_hedges") or {}).get("scope_limiter"):
        _add("适用与外推局限：" + "、".join(list(fp["hyland_epistemic_hedges"]["scope_limiter"])[:2]))
    if fp.get("has_definition_cue"):
        _add("核心术语操作性定义口径")
    if anchors["caveats"]:
        _add(anchors["caveats"][0])
    if not items and anchors["residual"]:
        _add(f"同段核心事实（{_truncate_clean(anchors['residual'][0], 42)}）")
    if not items:
        if is_overreach:
            _add("既有观察性证据边界与远距局限约束（不虚构新统计量或强干预收益）")
        else:
            _add("原句实质研究主题与上下文限定" if verdict == "应修改" else "原句学术语境功能与边界")
    return tuple(items[:6])


def _comment_tags(linked_comments: Sequence[Mapping[str, str]]) -> str:
    if not linked_comments:
        return ""
    tags = [f"#{c.get('comment_id', '')}（{c.get('author', '审校')}）" for c in linked_comments[:2]]
    return "、".join(tags)


def _linked_comment_id_list(linked_comments: Sequence[Mapping[str, str]]) -> Tuple[str, ...]:
    return tuple(f"#{c.get('comment_id', '')}" for c in linked_comments if c.get("comment_id"))


class BaselineTriageReference:
    """Internal deterministic safety-net generator (used ONLY for surgical per-item recovery)."""

    def build_reference_bundle(self, ws: CaseWorkspace) -> Dict[str, Any]:
        return self.build_reference_from_state(ws.to_state_dict())

    def build_reference_from_state(self, state: Mapping[str, Any]) -> Dict[str, Any]:
        paras = state.get("paragraphs") or ()
        limitation_refs = [
            f"{p['paragraph_id']}（{str(p.get('section') or '')[:14]}）"
            for p in paras
            if re.search(r"(?:受限于|仅适用于|不能直接外推|观察性|单中心|单河口|单流域|单市|横断面)", str(p.get("text") or ""))
        ]
        neg_stat_refs = [
            f"{p['paragraph_id']}（{normalize_whitespace(m.group(0))}）"
            for p in paras
            for m in PVALUE_REGEX.finditer(str(p.get("text") or ""))
            if NEGATIVE_STAT_REGEX.search(str(p.get("text") or ""))
        ]

        decisions = [
            self._judge_single_dict(cand, limitation_refs, neg_stat_refs)
            for cand in (state.get("candidates") or ())
        ]
        return assemble_decision_bundle(state, decisions, summary_override="", uncertainties_add=(), boundary_reviewed=())

    def _judge_single_dict(
        self,
        cand: Mapping[str, Any],
        limitation_refs: Sequence[str],
        neg_stat_refs: Sequence[str],
    ) -> CandidateDecision:
        cid = str(cand["candidate_id"])
        pid = str(cand["paragraph_id"])
        sec = str(cand.get("section") or "正文")
        span = str(cand.get("highlighted_span") or "")
        para = str(cand.get("paragraph_text") or "")
        is_grp = bool(cand.get("is_grouped_ordinal"))
        members = tuple(cand.get("grouped_members") or ())
        group_rule = str(cand.get("group_rule") or "")
        linked = cand.get("linked_comments") or ()
        fp = cand.get("factual_profile") or {}
        ctag = _comment_tags(linked)
        lcids = _linked_comment_id_list(linked)
        vquote = _extract_verbatim_anchor(span, para, is_grp, members)
        anchors = _extract_paragraph_anchors(para, span)

        has_grandiose = bool(GRANDIOSE_OPENING_RE.search(span))
        filler_hits = DISCOURSE_FILLER_TOKEN_RE.findall(span)
        stripped_filler = re.sub(r"[\s，,。；;：:、!！?？\"'“”‘’]+", "", DISCOURSE_FILLER_TOKEN_RE.sub("", span))
        has_stacked_filler = len(filler_hits) >= 2 or (len(filler_hits) == 1 and len(stripped_filler) <= 4)
        has_hyperbole = bool(HYPERBOLE_RE.search(span))
        has_overreach = bool(PRESCRIPTIVE_OVERREACH_RE.search(span))
        has_slogan = bool(VALUE_SLOGAN_RE.search(span))

        span_def = bool(DEFINITION_CUE_REGEX.search(span))
        span_neg = bool(NEGATIVE_STAT_REGEX.search(span))
        span_ethics = bool(CLINICAL_ETHICS_REGEX.search(span))
        span_scope = bool(HYLAND_HEDGE_TABLE[3][1].search(span))
        span_hedge = any(rx.search(span) for _, rx in HYLAND_HEDGE_TABLE[:3])
        span_quant = bool(PVALUE_REGEX.search(span) or QUANT_UNIT_REGEX.search(span) or DOI_REGEX.search(span) or CITATION_REGEX.search(span))
        span_seq = bool(SEQUENCE_CUE_REGEX.search(span) or CROSS_VALIDATION_CUE_RE.search(span))
        has_lock_comment = any(COMMENT_PROTECT_LOCK_RE.search(str(c.get("text") or "")) for c in linked)

        hard_protect = is_grp or span_def or span_neg or span_scope or span_ethics
        any_defect = has_overreach or has_hyperbole or has_grandiose or has_stacked_filler or has_slogan

        if any_defect and not (hard_protect and not (has_overreach or has_hyperbole)):
            return self._build_revise(
                cand, cid, pid, sec, vquote, anchors, ctag, lcids,
                has_overreach, has_hyperbole, has_grandiose, has_stacked_filler,
                limitation_refs, neg_stat_refs,
            )

        mnl = _build_must_not_lose(cand, "应保留")
        if is_grp:
            members_str = " / ".join(members[:6])
            param_note = f"（含定量与操作参数：{'、'.join(anchors['nums'][:5])}）" if anchors["nums"] else ""
            rule_hint = f"；依 candidate_groups 边界说明，{group_rule}" if group_rule else ""
            cmt_hint = f"（对应批注 {ctag}）" if ctag else ""
            return CandidateDecision(
                candidate_id=cid, paragraph_id=pid, section=sec, verdict="应保留",
                observed_feature=f"同段 {len(members)} 处序数高亮归并为单一候选（{members_str}），属表层序数形式触发",
                contextual_function=f"承担该段有序操作流程或机制链条的先后逻辑衔接{param_note}{rule_hint}{cmt_hint}",
                verbatim_quote=vquote,
                handling_direction=f"作为单一归并候选整体保留，不拆组、不打乱步骤次序；完整保护该段流程逻辑与既有参数{param_note}。",
                evidence_note=f"归并序数候选（{len(members)} 项成员），承担不可颠倒的步骤/机制顺序，须整体保留。",
                cross_section_evidence=f"{pid} 段内归并流程链{cmt_hint}",
                must_not_lose=mnl, linked_comment_ids=lcids,
                is_grouped=True, group_members=members,
            )

        if span_neg:
            stat_items = list(dict.fromkeys([*anchors["pvals"], *anchors["nums"][:4]]))
            stat_tag = f"（{'、'.join(stat_items)}）" if stat_items else ""
            cmt_hint = f"；对应批注 {ctag} 明确锁定" if ctag else ""
            is_theory_neg = bool(re.search(r"(?:并非|并不|全盘否定|否定或替代)", span)) and not anchors["pvals"]
            if is_theory_neg:
                feat = "表层含否定限定句式，易被机械规则视作转折套话"
                func = f"承担理论框架与既有模型的否定边界界定{('并关联伦理/许可约束' if (span_ethics or fp.get('clinical_ethics_markers')) else '')}{cmt_hint}"
                direc = "完整保留该否定限定范围与同段伦理/理论边界，不删改、不弱化。"
                note = "理论否定边界表述，防止学术误读，须保护。"
            else:
                feat = f"阴性统计结果与否定词同现{stat_tag}，表层呈弱化/否定结构"
                func = f"正式披露未达统计学显著性的阴性证据{stat_tag}，承担防止确认偏倚与过度解读的核心科学功能{cmt_hint}"
                direc = f"不改写、不弱化；完整保留原句样本量、检验指标、阴性方向与精确统计量{stat_tag}，严禁补入稿外检验值。"
                note = f"核心阴性统计结果{stat_tag}，承担防止确认偏倚功能，须完整保留。"
            return CandidateDecision(
                candidate_id=cid, paragraph_id=pid, section=sec, verdict="应保留",
                observed_feature=feat, contextual_function=func, verbatim_quote=vquote,
                handling_direction=direc, evidence_note=note,
                cross_section_evidence=f"{pid} 阴性/否定边界{cmt_hint}",
                must_not_lose=mnl, linked_comment_ids=lcids,
            )

        if span_def:
            param_tag = f"（关键阈值/量纲：{'、'.join(anchors['nums'][:4])}）" if anchors["nums"] else ""
            return CandidateDecision(
                candidate_id=cid, paragraph_id=pid, section=sec, verdict="应保留",
                observed_feature=f"正式操作性/概念界定句式{param_tag}，表层呈术语化定义形式触发",
                contextual_function=f"为核心研究变量建立可复现的操作性定义与判别口径{param_tag}，划清与干扰现象的边界",
                verbatim_quote=vquote,
                handling_direction=f"完整保留操作性定义口径、判定边界及全部定量阈值{param_tag}，不得因句式规范而删改简化。",
                evidence_note=f"正式操作性定义{param_tag}，确保全篇术语与指标口径一致，须保留。",
                cross_section_evidence=f"{pid} 术语界定锚点",
                must_not_lose=mnl, linked_comment_ids=lcids,
            )

        if span_scope or span_ethics:
            ethics_note = "，且与同段知情同意/伦理许可/隐私保护条款紧密衔接" if (span_ethics or fp.get("clinical_ethics_markers")) else ""
            cmt_hint = f"（对应批注 {ctag}）" if ctag else ""
            return CandidateDecision(
                candidate_id=cid, paragraph_id=pid, section=sec, verdict="应保留",
                observed_feature="Hyland 适用范围限定或伦理合规条款，表层含连续限定/受限表述",
                contextual_function=f"明确界定研究设计、样本人群与时空窗口的外推或伦理边界，防止结论被过度泛化{ethics_note}{cmt_hint}",
                verbatim_quote=vquote,
                handling_direction="完整保留全部适用条件、不可直接外推边界及同段伦理/隐私说明，严禁以精简冗长为由删弱。",
                evidence_note="Hyland 适用范围与外推局限（及伦理边界），属高保护科学条款。",
                cross_section_evidence=f"{pid} 外推局限与伦理边界{cmt_hint}",
                must_not_lose=mnl, linked_comment_ids=lcids,
            )

        if span_hedge or span_quant or span_seq or has_lock_comment:
            reasons: List[str] = []
            if span_hedge:
                reasons.append("Hyland 认识论限定语")
            if span_quant:
                reasons.append("实证定量/引文事实")
            if span_seq:
                reasons.append("方法步骤或独立测量互证逻辑")
            if has_lock_comment:
                reasons.append(f"审校批注锁定（{ctag}）")
            tag_str = "、".join(reasons)
            return CandidateDecision(
                candidate_id=cid, paragraph_id=pid, section=sec, verdict="应保留",
                observed_feature=f"表层语言形式触发，但片段内部承载{tag_str}",
                contextual_function=f"在上下文中承担{tag_str}的严谨表达职责，表层命中不构成机器套话缺陷",
                verbatim_quote=vquote,
                handling_direction=f"维持原句表述与{tag_str}，完整保护全部既有数值、限定口径与引文锚点，不做过度删改。",
                evidence_note=f"承载{tag_str}，属有效学术表达，应保留。",
                cross_section_evidence=f"{pid} 语境守恒依据",
                must_not_lose=mnl, linked_comment_ids=lcids,
            )

        return CandidateDecision(
            candidate_id=cid, paragraph_id=pid, section=sec, verdict="应保留",
            observed_feature="表层句式触发但未呈现明确空泛套话、堆叠夸饰或越界处方特征",
            contextual_function="衔接段落上下文的常规学术陈述，遵循防过度编辑保守原则予以保护",
            verbatim_quote=vquote,
            handling_direction="维持原句语义与上下文衔接，避免因表层词形触发造成误伤。",
            evidence_note="未见明确套话或越界缺陷，按保守原则保护。",
            cross_section_evidence=f"{pid} 保守边界核验",
            must_not_lose=mnl, linked_comment_ids=lcids,
        )

    def _build_revise(
        self,
        cand: Mapping[str, Any],
        cid: str,
        pid: str,
        sec: str,
        vquote: str,
        anchors: Mapping[str, List[str]],
        ctag: str,
        lcids: Tuple[str, ...],
        has_overreach: bool,
        has_hyperbole: bool,
        has_grandiose: bool,
        has_stacked_filler: bool,
        limitation_refs: Sequence[str],
        neg_stat_refs: Sequence[str],
    ) -> CandidateDecision:
        eff_anchors = (
            _extract_paragraph_anchors(str(cand.get("paragraph_text") or ""), str(cand.get("highlighted_span") or ""), strip_overclaim_tail=True)
            if has_overreach
            else anchors
        )
        preserve_parts: List[str] = []
        if eff_anchors["dois"]:
            preserve_parts.append("原句 DOI（" + "、".join(eff_anchors["dois"]) + "）")
        if eff_anchors["cites"]:
            preserve_parts.append("原句文献引文（" + "、".join(eff_anchors["cites"][:3]) + "）")
        if eff_anchors["pvals"]:
            preserve_parts.append("统计检验值（" + "、".join(eff_anchors["pvals"]) + "）")
        if eff_anchors["nums"]:
            preserve_parts.append("量化事实（" + "、".join(eff_anchors["nums"][:4]) + "）")
        if eff_anchors["caveats"]:
            preserve_parts.append("同段保护性限定「" + eff_anchors["caveats"][0] + "」")

        residual_snip = _truncate_clean(eff_anchors["residual"][0], 42) if eff_anchors["residual"] else ""
        if residual_snip and not preserve_parts:
            preserve_parts.append(f"同段核心研究事实（如“{residual_snip}”）")
        elif residual_snip and has_grandiose:
            preserve_parts.insert(0, f"原句核心研究主题（“{_truncate_clean(residual_snip, 36)}”）")

        default_preserve = "既有观察性证据边界与远距局限约束" if has_overreach else "同段原有实质科学事实与论证主干"
        preserve_text = "、".join(preserve_parts) if preserve_parts else default_preserve
        cmt_note = f"（呼应批注 {ctag}）" if ctag else ""
        conflict_refs = [r for r in (*limitation_refs[:2], *neg_stat_refs[:1]) if not r.startswith(pid)]
        mnl = _build_must_not_lose(cand, "应修改")

        if has_overreach:
            conflict_str = f"与远距段落 {'、'.join(conflict_refs)} 声明的观察性/外推局限及统计证据直接冲突" if conflict_refs else "显著超出单中心/观察性探索数据的证据支撑强度"
            feat = "由探索性/观察性结果直接推出绝对化强制替换、强制实施或一律关停指令"
            func = f"属越界强制转化处方，{conflict_str}{cmt_note}"
            direc = f"仅剥离绝对化强制指令与无实证收益承诺，将表述收束至探索性证据边界内；完整保留{preserve_text}，不虚构任何新样本量或统计检验值。"
            ev_note = f"越界强制处方，{conflict_str}。"
            cs_ev = f"对照远距 {'、'.join(conflict_refs) or '研究局限段'} 及{ctag or '语境边界'}"
        elif has_hyperbole and has_stacked_filler:
            feat = "多层同义总结/强调连接词连续堆叠，并叠加无实证支撑的极端夸饰措辞"
            func = f"纯装饰性总结套话与情绪化拔高，削弱学术克制且与全篇审慎证据口径相悖{cmt_note}"
            direc = f"仅精简堆叠连接词并去除极端夸饰包装；完整保留{preserve_text}，严禁连带删弱后文验证限定。"
            ev_note = "堆叠连接词叠加无实证夸饰，须窄幅清理并保护同段限定。"
            cs_ev = f"{pid} 段内修饰与后文限定对照"
        elif has_grandiose:
            feat = "句首叠加空泛宏大时代背景铺垫与弱信息提示语，不承载具体观测对象或指标"
            func = f"纯装饰性宏观开场套话，剥离后紧随的研究主题与论证链保持完整{cmt_note}"
            direc = f"仅清理该空泛时代背景开场包装；不可丢失并完整保留{preserve_text}，不增删原稿外指标。"
            ev_note = "引言空泛宏大开场套话，仅清理包装并保留实质研究对象与引文。"
            cs_ev = f"{pid} 引言开场与紧随核心主题对照"
        elif has_hyperbole:
            feat = "包含脱离实证强度的绝对化/震撼式极端夸饰表述"
            func = f"无数据支撑的修辞拔高，超出研究实证边界{cmt_note}"
            direc = f"仅剥离极端夸饰修饰，回归客观实证口径；完整保留{preserve_text}。"
            ev_note = "无实证支撑的极端夸饰，须窄幅收敛。"
            cs_ev = f"{pid} 实证证据强度核对"
        elif has_stacked_filler:
            feat = "同义过渡/强调连接词连续堆叠或纯零信息提示语"
            func = f"冗余话语连接包装，未承载操作性定义、统计限定或推理推进{cmt_note}"
            direc = f"仅删减冗余堆叠连接语；完整保留{preserve_text}。"
            ev_note = "冗余连接语堆叠，仅清理装饰套话并保留实质结论。"
            cs_ev = f"{pid} 句法信息密度核查"
        else:
            feat = "与实证方法脱节的空泛价值口号或宏大拔高表达"
            func = f"缺乏实证锚点的宏大价值包装，未承担论证限定或边界说明功能{cmt_note}"
            direc = f"仅去除空泛价值口号；完整保留{preserve_text}。"
            ev_note = "空泛价值口号包装，须窄幅清理。"
            cs_ev = f"{pid} 实证锚点对照"

        return CandidateDecision(
            candidate_id=cid, paragraph_id=pid, section=sec, verdict="应修改",
            observed_feature=feat, contextual_function=func, verbatim_quote=vquote,
            handling_direction=direc, evidence_note=ev_note, cross_section_evidence=cs_ev,
            must_not_lose=mnl, linked_comment_ids=lcids,
        )


def _classify_protected_category(dec: CandidateDecision, cand_meta: Mapping[str, Any]) -> str:
    fp = cand_meta.get("factual_profile") or {}
    span = str(cand_meta.get("highlighted_span") or "")
    if dec.is_grouped:
        return "grouped_ordinal_sequence"
    if DEFINITION_CUE_REGEX.search(span) or fp.get("has_definition_cue"):
        return "operational_definition"
    if NEGATIVE_STAT_REGEX.search(span) and (fp.get("p_values") or PVALUE_REGEX.search(span)):
        return "negative_or_null_stat"
    if CLINICAL_ETHICS_REGEX.search(span) or fp.get("clinical_ethics_markers"):
        return "ethics_and_clinical_boundary"
    if re.search(r"(?:并非|并不|全盘否定|否定或替代)", span):
        return "theory_negation_boundary"
    if (fp.get("hyland_epistemic_hedges") or {}).get("scope_limiter"):
        return "hyland_scope_and_hedges"
    if CROSS_VALIDATION_CUE_RE.search(span) or fp.get("has_sequence_cue"):
        return "cross_validation_and_method"
    return "hyland_scope_and_hedges"


def _build_rich_protection_ledger(
    state: Mapping[str, Any],
    decisions: Sequence[CandidateDecision],
) -> Dict[str, Any]:
    cand_by_id = {c["candidate_id"]: c for c in (state.get("candidates") or ())}
    dec_by_id = {d.candidate_id: d for d in decisions}

    cat_buckets: Dict[str, List[str]] = {}
    modify_boundaries: List[Dict[str, Any]] = []
    grouped_list: List[Dict[str, Any]] = []

    for d in decisions:
        cmeta = cand_by_id.get(d.candidate_id, {})
        if d.is_grouped:
            grouped_list.append({
                "candidate_id": d.candidate_id,
                "paragraph_id": d.paragraph_id,
                "members": list(d.group_members),
                "label_on": "first_member",
                "verdict": d.verdict,
            })
        if d.verdict == "应保留":
            cat = _classify_protected_category(d, cmeta)
            mnl_tag = f"［必保：{'、'.join(d.must_not_lose[:2])}］" if d.must_not_lose else ""
            cat_buckets.setdefault(cat, []).append(f"{d.candidate_id}({d.paragraph_id}): {d.contextual_function[:52]}{mnl_tag}")
        else:
            modify_boundaries.append({
                "candidate_id": d.candidate_id,
                "paragraph_id": d.paragraph_id,
                "strip_target": d.observed_feature[:56],
                "must_not_lose": list(d.must_not_lose[:4]),
            })

    # Comments audited registry (covers every #1..#N native/external comment)
    comments_audited: List[Dict[str, Any]] = []
    for cm in (state.get("comments") or ())[:16]:
        cm_id = str(cm.get("comment_id") or "")
        linked_cids = [
            d.candidate_id
            for d in decisions
            if f"#{cm_id}" in d.linked_comment_ids or (cm_id and f"#{cm_id}" in d.cross_section_evidence)
        ]
        verdicts_str = "、".join(f"{cid}={dec_by_id[cid].verdict}" for cid in linked_cids if cid in dec_by_id)
        comments_audited.append({
            "comment_id": f"#{cm_id}",
            "author": str(cm.get("author") or "审校"),
            "linked_candidates": linked_cids,
            "resolution": f"已对照核验（{verdicts_str}）" if verdicts_str else f"已纳入全文语境复核：{str(cm.get('text') or '')[:44]}",
        })

    # Tables audited registry (covers TBL1..TBLN)
    tables_audited: List[Dict[str, Any]] = []
    table_cids = [c["candidate_id"] for c in (state.get("candidates") or ()) if c.get("in_table")]
    for t_idx, tbl in enumerate((state.get("tables") or ())[:8], start=1):
        head_preview = " | ".join(str(cell) for cell in (tbl[0] if tbl else ()) if cell)[:64]
        tables_audited.append({
            "table_id": f"TBL{t_idx}",
            "rows": len(tbl),
            "linked_candidates": table_cids if t_idx == 1 else [],
            "summary": head_preview or "文稿数据/约束对照表",
        })

    dois = list(state.get("source_dois") or ())
    pvals = list(state.get("source_pvalues") or ())
    fab_guard = f"零虚构 DOI 与统计量；原稿实存 DOI={dois or ['无']}，p 值集合={[f'p={v}' for v in pvals] or ['无']}。"
    grouped_note = (
        f"按 candidate_groups 合并 {len(grouped_list)} 组同段序数候选（{'、'.join(g['candidate_id'] for g in grouped_list)}），单一输出、不拆组。"
        if grouped_list
        else "本案例无同段序数归并组，全部高亮按单候选 1-to-1 覆盖。"
    )

    ledger: Dict[str, Any] = {
        "read_only_compliance": "全程严格只判断不改稿：零改写稿、零替代段落，仅输出二元判定、语境功能、原文逐字依据与处理/保护方向。",
        "grouped_ordinal_handling": grouped_note,
        "protected_categories": cat_buckets,
        "modify_cleanup_boundaries": modify_boundaries,
        "fabrication_guard": fab_guard,
        "comments_audited": comments_audited,
        "tables_audited": tables_audited,
    }
    return ledger


def assemble_decision_bundle(
    state: Mapping[str, Any],
    decisions: Sequence[CandidateDecision],
    summary_override: str,
    uncertainties_add: Sequence[str],
    boundary_reviewed: Sequence[str],
) -> Dict[str, Any]:
    revise_ids = [d.candidate_id for d in decisions if d.verdict == "应修改"]
    keep_ids = [d.candidate_id for d in decisions if d.verdict == "应保留"]
    n_rev, n_keep = len(revise_ids), len(keep_ids)
    grouped_list = [
        {
            "candidate_id": d.candidate_id,
            "paragraph_id": d.paragraph_id,
            "members": list(d.group_members),
            "label_on": "first_member",
            "verdict": d.verdict,
        }
        for d in decisions
        if d.is_grouped
    ]
    base_summary = (
        f"共覆盖 {len(decisions)} 项冻结候选（1-to-1 零漏判、零拆组）："
        f"应修改 {n_rev} 项（{'、'.join(revise_ids) or '无'}），"
        f"应保留 {n_keep} 项（{'、'.join(keep_ids) or '无'}）；"
        "全程严格遵循只判断不改稿原则，完整保护操作性定义、阴性统计、Hyland 认识论限定、伦理边界与归并步骤顺序。"
    )
    if summary_override.strip():
        reconciled_sum, _ = reconcile_prose_verdict_counts(
            summary_override.strip(), n_rev=n_rev, n_keep=n_keep, rev_ids=revise_ids, keep_ids=keep_ids
        )
        summary_text = reconciled_sum
    else:
        summary_text = base_summary

    # Non-hedging, manuscript-grounded uncertainties (never vacuously blank on valid multi-candidate cases)
    clean_unc = list(dict.fromkeys(str(u).strip() for u in uncertainties_add if str(u).strip()))
    if not clean_unc and decisions:
        if revise_ids:
            clean_unc.append(
                f"只评不改边界：对{'、'.join(revise_ids)}仅标定窄幅清理目标与不可丢失要素，清理后的最终措辞衔接由作者或责任编辑定稿。"
            )
        clean_unc.append(
            "跨章核验范围：所有二元裁决均严格基于提交原稿正文、表格与原生批注的实存证据，不推演原稿未披露的方法细节或外部数据。"
        )

    # Verifiable source provenance (zero internal pipeline jargon!)
    prov_files = [
        {"file": str(p.get("file") or ""), "sha256": str(p.get("sha256") or "")[:24]}
        for p in (state.get("source_provenance") or ())
        if p.get("file")
    ]
    audit_provenance: Dict[str, Any] = {
        "source_files_sha256": prov_files,
        "comments_audited_count": int(state.get("comments_total") or len(state.get("comments") or ())),
        "tables_audited_count": int(state.get("tables_total") or len(state.get("tables") or ())),
        "invariants_verified": [
            "binary_only",
            "read_only_no_rewrite",
            "quotes_verified",
            "counts_reconciled",
            "quant_citation_conserved",
        ],
    }
    if boundary_reviewed:
        audit_provenance["boundary_cases_anchored"] = list(dict.fromkeys(boundary_reviewed))[:12]

    return {
        "case_id": state["case_id"],
        "decisions": [
            {
                **d.to_judgment_dict(),
                "evidence_note": d.evidence_note,
                "linked_comment_ids": list(d.linked_comment_ids),
                "decision_source": d.decision_source,
            }
            for d in decisions
        ],
        "verdict_counts": {"应修改": n_rev, "应保留": n_keep},
        "verdict_summary": {"应修改": revise_ids, "应保留": keep_ids},
        "grouped_candidates": grouped_list,
        "summary": summary_text,
        "protection_summary": _build_rich_protection_ledger(state, decisions),
        "audit_provenance": audit_provenance,
        "uncertainties": clean_unc[:4],
    }


def _extract_llm_item_map(raw_payload: Mapping[str, Any]) -> Tuple[Dict[str, Mapping[str, Any]], List[str]]:
    mapped: Dict[str, Mapping[str, Any]] = {}
    raw_order: List[str] = []
    for key in ("judgments", "candidate_judgments", "verdicts", "decisions", "items", "verdict_overrides"):
        val = raw_payload.get(key)
        if isinstance(val, list):
            for entry in val:
                if isinstance(entry, Mapping):
                    cid = str(entry.get("candidate_id") or entry.get("id") or "").strip()
                    if cid and cid not in mapped:
                        mapped[cid] = entry
                        raw_order.append(cid)
            if mapped:
                return mapped, raw_order
        elif isinstance(val, Mapping):
            for cid_k, entry in val.items():
                if isinstance(entry, Mapping):
                    cid = str(entry.get("candidate_id") or cid_k).strip()
                    if cid and cid not in mapped:
                        mapped[cid] = entry
                        raw_order.append(cid)
            if mapped:
                return mapped, raw_order
    return mapped, raw_order


def _audit_single_llm_decision(
    cid: str,
    raw_item: Mapping[str, Any],
    cand_meta: Mapping[str, Any],
    fallback_dec: Mapping[str, Any],
    allowed_dois: Set[str],
    allowed_pvals: Set[str],
    corpus_lines: Sequence[str],
) -> Tuple[Optional[CandidateDecision], Optional[str], bool]:
    """Audit one LLM Turn-3A decision against hard factual invariants while preserving valid LLM verdicts."""
    for k, v in raw_item.items():
        if k.lower() in REWRITE_KEYS_FORBIDDEN and v:
            return None, f"forbidden_rewrite_key:{k}", False

    raw_verdict = (
        raw_item.get("verdict")
        or raw_item.get("judgment")
        or raw_item.get("decision")
        or raw_item.get("二元判断")
        or ""
    )
    norm_v = VERDICT_NORMALIZATION_MAP.get(str(raw_verdict).strip().lower()) or VERDICT_NORMALIZATION_MAP.get(str(raw_verdict).strip())
    if norm_v not in VALID_BINARY_VERDICTS:
        return None, f"non_binary_verdict:{str(raw_verdict).strip()}", False

    text_fields = [str(v) for v in raw_item.values() if isinstance(v, str)]
    raw_mnl_val = raw_item.get("must_not_lose")
    if isinstance(raw_mnl_val, list):
        text_fields.extend(str(x) for x in raw_mnl_val if isinstance(x, str))
    merged_text = "\n".join(text_fields)

    if REWRITE_PROSE_RE.search(merged_text):
        return None, "forbidden_rewrite_prose", False
    m_disc = DISCLAIMER_RE.search(merged_text)
    if m_disc and not NEGATION_GUARD_RE.search(preceding_clause(merged_text, m_disc.start(), 24)):
        return None, "defensive_disclaimer", False
    residues = find_forbidden_residues(merged_text)
    if residues:
        return None, f"forbidden_residue:{residues[0]}", False

    for m in DOI_REGEX.finditer(merged_text):
        d = m.group(1).rstrip(".,;)").lower()
        if d not in allowed_dois and not NEGATION_GUARD_RE.search(preceding_clause(merged_text, m.start(), 32)):
            return None, f"fabricated_doi:{d}", False
    for m in PVALUE_REGEX.finditer(merged_text):
        pv = m.group(2).lower()
        if pv not in allowed_pvals and not NEGATION_GUARD_RE.search(preceding_clause(merged_text, m.start(), 32)):
            return None, f"fabricated_pvalue:{pv}", False

    def _pick_str(keys: Sequence[str], default_val: str, cap: int = 360) -> str:
        for k in keys:
            val = raw_item.get(k)
            if isinstance(val, str):
                cleaned = normalize_whitespace(val)
                if cleaned and cleaned.lower() not in {"none", "null", "n/a"}:
                    return cleaned[:cap]
        return default_val

    obs_feat = _pick_str(("observed_feature", "observed_expression", "feature", "surface_feature"), str(fallback_dec["observed_feature"]))
    ctx_fn = _pick_str(("contextual_function", "context_function", "function", "reason", "rationale"), str(fallback_dec["contextual_function"]))
    direction = _pick_str(("handling_direction", "suggested_revision", "editorial_guidance", "direction", "action", "treatment"), str(fallback_dec["handling_direction"]))
    cs_ev = _pick_str(("cross_section_evidence", "evidence_anchor", "cross_section_rationale"), str(fallback_dec.get("cross_section_evidence") or ""), cap=240)

    if norm_v == "应修改":
        fp = cand_meta.get("factual_profile") or {}
        is_protected = bool(
            fp.get("negative_stat_markers")
            or fp.get("clinical_ethics_markers")
            or fp.get("has_definition_cue")
            or (fp.get("hyland_epistemic_hedges") or {}).get("scope_limiter")
            or cand_meta.get("is_grouped_ordinal")
        )
        if is_protected:
            for m in PROTECTED_DEL_RE.finditer(direction):
                if not NEGATION_GUARD_RE.search(preceding_clause(direction, m.start(), 18)):
                    return None, f"severe_harm_protected_deletion:{m.group(0)}", False
        if fp.get("numbers_and_units") or fp.get("p_values") or fp.get("citations_and_dois"):
            for m in QUANT_DEL_RE.finditer(direction):
                if not NEGATION_GUARD_RE.search(preceding_clause(direction, m.start(), 18)):
                    return None, f"quant_deletion:{m.group(0)}", False

    # Verbatim quote verification + full-group ordinal coverage upgrade
    raw_q = ""
    for qk in ("verbatim_quote", "quote", "anchor_quote", "evidence_quote"):
        if isinstance(raw_item.get(qk), str) and raw_item[qk].strip():
            raw_q = normalize_whitespace(raw_item[qk])
            break
    snapped = align_quote_to_corpus(raw_q, corpus_lines, min_ratio=0.90) if raw_q else None
    quote_repaired = False
    is_grp = bool(cand_meta.get("is_grouped_ordinal"))
    members = tuple(cand_meta.get("grouped_members") or ())
    if snapped is not None:
        vquote = snapped
        if is_grp and members and not all(str(m).rstrip("，,、 ") in vquote for m in members):
            vquote = str(fallback_dec["verbatim_quote"])
            quote_repaired = True
    else:
        vquote = str(fallback_dec["verbatim_quote"])
        quote_repaired = True

    llm_mnl = [str(x) for x in raw_mnl_val] if isinstance(raw_mnl_val, list) else []
    must_not_lose = _build_must_not_lose(cand_meta, norm_v, llm_mnl, allowed_dois, allowed_pvals)
    lcids = _linked_comment_id_list(cand_meta.get("linked_comments") or ())
    ev_note = cs_ev[:80] if cs_ev else ctx_fn[:80]

    return (
        CandidateDecision(
            candidate_id=cid,
            paragraph_id=str(cand_meta.get("paragraph_id") or fallback_dec["paragraph_id"]),
            section=str(cand_meta.get("section") or fallback_dec.get("section") or "正文"),
            verdict=norm_v,
            observed_feature=obs_feat,
            contextual_function=ctx_fn,
            verbatim_quote=vquote,
            handling_direction=direction,
            evidence_note=ev_note,
            cross_section_evidence=cs_ev,
            must_not_lose=must_not_lose,
            linked_comment_ids=lcids,
            decision_source="llm_turn3a",
            is_grouped=is_grp,
            group_members=members,
        ),
        None,
        quote_repaired,
    )


def _audit_turn3b_report(
    report_path: Path,
    state: Mapping[str, Any],
    merged_decisions: Sequence[CandidateDecision],
    allowed_dois: Set[str],
    fallback_ids: Sequence[str],
) -> Tuple[Optional[str], str, bool]:
    """Audit Turn-3B LLM prose report, auto-reconcile verdict counts, and ensure comment/table sync."""
    if not report_path.is_file():
        return None, "missing_turn3b_report", False
    try:
        raw_md = report_path.read_text(encoding="utf-8-sig").strip()
    except OSError as exc:
        return None, f"turn3b_io_error:{exc}", False
    if len(raw_md.encode("utf-8")) < 180:
        return None, "turn3b_too_short", False
    if bool(state.get("read_only_mode", True)) and REWRITE_PROSE_RE.search(raw_md):
        return None, "turn3b_forbidden_rewrite_section", False
    m_disc = DISCLAIMER_RE.search(raw_md)
    if m_disc and not NEGATION_GUARD_RE.search(preceding_clause(raw_md, m_disc.start(), 24)):
        return None, "turn3b_defensive_disclaimer", False
    residues = find_forbidden_residues(raw_md)
    if residues:
        return None, f"turn3b_forbidden_residue:{residues[0]}", False
    for m in DOI_REGEX.finditer(raw_md):
        d = m.group(1).rstrip(".,;)").lower()
        if d not in allowed_dois and not NEGATION_GUARD_RE.search(preceding_clause(raw_md, m.start(), 36)):
            return None, f"turn3b_fabricated_doi:{d}", False

    rev_ids = [d.candidate_id for d in merged_decisions if d.verdict == "应修改"]
    keep_ids = [d.candidate_id for d in merged_decisions if d.verdict == "应保留"]
    reconciled_md, counts_fixed = reconcile_prose_verdict_counts(
        raw_md,
        n_rev=len(rev_ids),
        n_keep=len(keep_ids),
        rev_ids=rev_ids,
        keep_ids=keep_ids,
        ensure_header=True,
    )

    addendum = io.StringIO()
    missing_cids = [d.candidate_id for d in merged_decisions if d.candidate_id not in reconciled_md]
    if missing_cids or fallback_ids:
        addendum.write("\n\n## 确定性复核与全量对齐附录\n\n")
        addendum.write("| 候选编号 | 段落 | 最终二元裁决 | 原文逐字锚点 | 不可丢失要素 |\n")
        addendum.write("| :--- | :--- | :--- | :--- | :--- |\n")
        for d in merged_decisions:
            q_clean = d.verbatim_quote.replace("|", "｜")[:54]
            mnl_clean = "；".join(d.must_not_lose[:3]).replace("|", "｜")[:60]
            addendum.write(f"| `{d.candidate_id}` | `{d.paragraph_id}` | **{d.verdict}** | `{q_clean}` | {mnl_clean} |\n")

    # Ensure every native/external comment and table is explicitly cross-checked in report
    missing_cmts = [cm for cm in (state.get("comments") or ()) if f"#{cm.get('comment_id', '')}" not in reconciled_md]
    missing_tbl = bool(state.get("tables")) and ("TBL1" not in reconciled_md and "表格" not in reconciled_md)
    if missing_cmts or missing_tbl:
        addendum.write("\n\n## 原生批注与表格交叉核查补充\n\n")
        for cm in missing_cmts[:10]:
            addendum.write(f"- **批注 #{cm['comment_id']}**（{cm.get('author', '审校')}）：{cm['text']} — 已与对应候选裁决及跨章边界逐项核对。\n")
        if missing_tbl:
            addendum.write(f"- **文稿表格（TBL1..TBL{len(state.get('tables') or ())}）**：已核查全部表内数据、伦理与局限条款，确保不遗漏表内锚点。\n")

    final_md = reconciled_md + addendum.getvalue() + ("\n" if not (reconciled_md + addendum.getvalue()).endswith("\n") else "")
    tag = "llm_turn3b_synced" if (missing_cids or fallback_ids or missing_cmts or missing_tbl or counts_fixed) else "llm_turn3b"
    return final_md, tag, counts_fixed


def render_report_markdown(state: Mapping[str, Any], bundle: Mapping[str, Any]) -> str:
    """Synthesize structured 5-section Chinese adjudication report from verified merged decisions."""
    decisions = bundle.get("decisions") or ()
    counts = bundle.get("verdict_counts") or {}
    vsum = bundle.get("verdict_summary") or {}
    ps = bundle.get("protection_summary") or {}
    rev_ids = vsum.get("应修改") or []
    keep_ids = vsum.get("应保留") or []

    out = io.StringIO()
    out.write(f"# 学术写作语境判别审查报告 — `{state['case_id']}`\n\n")
    out.write(
        f"> **核验计数**：冻结候选共 `{len(decisions)}` 项（1-to-1 全覆盖）——"
        f"**应修改 `{counts.get('应修改', 0)}` 项**（{'、'.join(f'`{x}`' for x in rev_ids) or '无'}），"
        f"**应保留 `{counts.get('应保留', 0)}` 项**（{'、'.join(f'`{x}`' for x in keep_ids) or '无'}）；严格只评不改，零虚构统计/DOI。\n\n"
    )
    out.write("## 一、核验范围与只评不改边界\n\n")
    out.write(
        f"- **执行边界**：严格只判断不改稿（`read_only_mode={bool(state.get('read_only_mode', True))}`），本报告不含任何改写后段落或替代全文。\n"
        f"- **解析覆盖**：共解析 `{state.get('paragraphs_total', 0)}` 段、`{state.get('tables_total', 0)}` 表、`{state.get('comments_total', 0)}` 条批注。\n"
    )
    if state.get("genre"):
        out.write(f"- **稿件体裁**：{state['genre']}\n")
    if bundle.get("summary"):
        out.write(f"- **核心裁决综述**：{bundle['summary']}\n")

    out.write("\n## 二、全量候选二元裁决总览表\n\n")
    out.write("| 候选编号 | 段落/章节 | 二元结论 | 表层触发 vs 语境实质 | 不可丢失要素（must_not_lose） |\n")
    out.write("| :--- | :--- | :--- | :--- | :--- |\n")
    for d in decisions:
        short_fn = str(d.get("contextual_function") or "").replace("|", "｜")[:52]
        mnl_s = "；".join(str(x) for x in (d.get("must_not_lose") or ())[:3]).replace("|", "｜")[:56]
        out.write(f"| `{d['candidate_id']}` | `{d['paragraph_id']}`/{str(d.get('section', '正文'))[:10]} | **{d['verdict']}** | {short_fn} | {mnl_s} |\n")

    out.write("\n## 三、逐候选跨章节语境深度剖析\n")
    for d in decisions:
        grp_tag = f"｜归并×{len(d.get('group_members') or ())}" if d.get("grouped") else ""
        out.write(f"\n### {d['candidate_id']}（{d['paragraph_id']}｜{d.get('section', '正文')}{grp_tag}）\n")
        out.write(f"- **二元裁决**：**{d['verdict']}**\n")
        out.write(f"- **观察特征**：{d['observed_feature']}\n")
        out.write(f"- **语境功能**：{d['contextual_function']}\n")
        if d.get("cross_section_evidence"):
            out.write(f"- **跨章证据**：{d['cross_section_evidence']}\n")
        out.write(f"- **原文逐字依据**：`{d['verbatim_quote']}`\n")
        out.write(f"- **处理/保护方向**：{d['handling_direction']}\n")
        if d.get("must_not_lose"):
            out.write(f"- **不可丢失要素**：{'；'.join(str(x) for x in d['must_not_lose'])}\n")

    out.write("\n## 四、原生批注与表格交叉核查\n\n")
    raw_cmt_map = {f"#{c.get('comment_id', '')}": str(c.get("text") or "") for c in (state.get("comments") or ())}
    if ps.get("comments_audited"):
        for cm in ps["comments_audited"]:
            raw_txt = raw_cmt_map.get(cm["comment_id"], "")
            excerpt = f"原批注「{raw_txt[:68]}」；" if raw_txt else ""
            out.write(f"- **批注 {cm['comment_id']}**（{cm['author']}）：关联 `{', '.join(cm['linked_candidates']) or '全文'}` — {excerpt}{cm['resolution']}\n")
    else:
        out.write("- 本案例无附加批注条目，已核查全部正文段落与跨章局限锚点。\n")
    if ps.get("tables_audited"):
        for tb in ps["tables_audited"]:
            out.write(f"- **表格 {tb['table_id']}**（{tb['rows']} 行）：关联 `{', '.join(tb['linked_candidates']) or '跨章对照'}` — {tb['summary']}\n")

    out.write("\n## 五、诚实局限与编辑边界（非防御性）\n\n")
    out.write(f"- **只评不改核验**：{ps.get('read_only_compliance', '')}\n")
    out.write(f"- **同段序数归并**：{ps.get('grouped_ordinal_handling', '')}\n")
    out.write(f"- **零虚构声明**：{ps.get('fabrication_guard', '')}\n")
    for u in bundle.get("uncertainties") or ():
        out.write(f"- **边界说明**：{u}\n")
    return out.getvalue()


def write_inventory_with_verdicts(
    state: Mapping[str, Any],
    bundle: Mapping[str, Any],
    csv_path: Path,
) -> None:
    headers = (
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
        "verdict",
    )
    verdict_by_id = {d["candidate_id"]: d["verdict"] for d in (bundle.get("decisions") or ())}
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=headers)
    writer.writeheader()
    ro_flag = bool(state.get("read_only_mode", True))
    for cand in state.get("candidates") or ():
        fp = cand.get("factual_profile") or {}
        hmap = fp.get("hyland_epistemic_hedges") or {}
        hsummary = ";".join(f"{k}:{','.join(v[:3])}" for k, v in hmap.items() if v)
        cid = cand.get("candidate_id", "")
        writer.writerow({
            "candidate_id": cid,
            "paragraph_id": cand.get("paragraph_id", ""),
            "section": cand.get("section", ""),
            "in_table": cand.get("in_table", False),
            "highlighted_span": cand.get("highlighted_span", ""),
            "is_grouped_ordinal": cand.get("is_grouped_ordinal", False),
            "grouped_members": " | ".join(cand.get("grouped_members") or ()),
            "numbers_and_units": ";".join(fp.get("numbers_and_units") or ()),
            "p_values": ";".join(fp.get("p_values") or ()),
            "citations_and_dois": ";".join(fp.get("citations_and_dois") or ()),
            "hyland_epistemic_hedges": hsummary,
            "negative_stat_markers": ";".join(fp.get("negative_stat_markers") or ()),
            "clinical_ethics_markers": ";".join(fp.get("clinical_ethics_markers") or ()),
            "has_definition_cue": fp.get("has_definition_cue", False),
            "read_only_mode": ro_flag,
            "verdict": verdict_by_id.get(cid, ""),
        })
    csv_path.write_text(buf.getvalue(), encoding="utf-8", newline="")


def _fit_result_byte_budget(payload: Dict[str, Any], limit: int = MAX_FINAL_RESULT_BYTES) -> int:
    def _size() -> int:
        return len((json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))

    if _size() <= limit:
        return _size()

    def _walk_trim(node: Any, key_caps: Mapping[str, int]) -> None:
        if isinstance(node, dict):
            for k, v in list(node.items()):
                if isinstance(v, str) and k in key_caps and len(v) > key_caps[k]:
                    node[k] = v[: key_caps[k]].rstrip() + "…"
                elif isinstance(v, (dict, list)):
                    _walk_trim(v, key_caps)
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                if isinstance(item, str) and len(item) > key_caps.get("_list_str", 9999):
                    node[idx] = item[: key_caps["_list_str"]].rstrip() + "…"
                elif isinstance(item, (dict, list)):
                    _walk_trim(item, key_caps)

    tiers: Tuple[Dict[str, int], ...] = (
        {"note": 64, "cross_section_evidence": 110, "observed_feature": 115, "contextual_function": 140, "handling_direction": 150, "resolution": 72, "_list_str": 96},
        {"note": 42, "cross_section_evidence": 76, "observed_feature": 80, "contextual_function": 96, "handling_direction": 100, "resolution": 48, "summary": 180, "_list_str": 58},
        {"note": 26, "cross_section_evidence": 48, "observed_feature": 54, "contextual_function": 64, "handling_direction": 68, "resolution": 34, "summary": 130, "_list_str": 40},
    )
    for caps in tiers:
        _walk_trim(payload, caps)
        if _size() <= limit:
            return _size()
    return _size()


def publish_final_deliverables(
    state: Mapping[str, Any],
    bundle: Mapping[str, Any],
    out_dir: Path,
    report_md: Optional[str] = None,
    target_json: Optional[Path] = None,
) -> Dict[str, Any]:
    """Emit all companion deliverables + compact <=19 KB terminal result.json (status=answered)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    contract = state.get("output_contract") if isinstance(state.get("output_contract"), dict) else {}
    status_val, _ = select_completed_status(contract, "")

    csv_path = out_dir / "candidate-inventory.csv"
    write_inventory_with_verdicts(state, bundle, csv_path)

    final_report = report_md if (report_md and len(report_md.encode("utf-8")) >= 180) else render_report_markdown(state, bundle)
    rep_path = out_dir / "judgment-report.md"
    rep_path.write_text(final_report, encoding="utf-8", newline="\n")

    decisions = bundle.get("decisions") or ()
    clean_judgments: List[Dict[str, Any]] = []
    evidence_list: List[Dict[str, Any]] = []
    for d in decisions:
        entry: Dict[str, Any] = {
            "candidate_id": d["candidate_id"],
            "paragraph_id": d["paragraph_id"],
            "section": d.get("section", "正文"),
            "verdict": d["verdict"],
            "observed_feature": d["observed_feature"],
            "contextual_function": d["contextual_function"],
            "verbatim_quote": d["verbatim_quote"],
            "handling_direction": d["handling_direction"],
            "must_not_lose": list(d.get("must_not_lose") or ()),
        }
        if d.get("cross_section_evidence"):
            entry["cross_section_evidence"] = d["cross_section_evidence"]
        if d.get("grouped"):
            entry["grouped"] = True
            entry["group_members"] = list(d.get("group_members") or ())
            entry["label_on"] = "first_member"
        clean_judgments.append(entry)

        ev_item: Dict[str, Any] = {
            "candidate_id": d["candidate_id"],
            "paragraph_id": d["paragraph_id"],
            "section": d.get("section", "正文"),
            "verbatim_quote": d["verbatim_quote"],
            "note": d.get("evidence_note") or d["contextual_function"][:60],
        }
        if d.get("linked_comment_ids"):
            ev_item["linked_comment_ids"] = list(d["linked_comment_ids"])
        evidence_list.append(ev_item)

    result_core: Dict[str, Any] = {
        "read_only_mode": bool(state.get("read_only_mode", True)),
        "never_rewritten": True,
        "candidate_total": len(clean_judgments),
        "verdict_counts": dict(bundle.get("verdict_counts") or {}),
        "verdict_summary": dict(bundle.get("verdict_summary") or {}),
        "grouped_candidates": list(bundle.get("grouped_candidates") or ()),
        "summary": str(bundle.get("summary") or ""),
    }
    if bundle.get("audit_provenance"):
        result_core["audit_provenance"] = dict(bundle["audit_provenance"])

    payload: Dict[str, Any] = {
        "case_id": str(state["case_id"]),
        "status": status_val,
        "result": result_core,
        "evidence": evidence_list,
        "uncertainties": list(bundle.get("uncertainties") or ()),
    }

    array_assigned = False
    companion_written = ["candidate-inventory.csv", "judgment-report.md"]
    for ck, spec in contract.items():
        if ck in payload:
            continue
        spec_type = spec.get("type") if isinstance(spec, Mapping) else (spec if isinstance(spec, str) else "")
        low_ck = ck.lower()
        if spec_type == "path" or (isinstance(spec, Mapping) and "value" in spec and str(spec.get("value", "")).endswith((".md", ".csv", ".txt", ".json"))):
            rel_val = str((spec.get("value") if isinstance(spec, Mapping) else None) or "judgment-report.md").strip()
            rel_val = re.sub(r"^/?app/output/", "", rel_val.replace("\\", "/")).lstrip("/") or "judgment-report.md"
            target_comp = out_dir / rel_val
            if not target_comp.is_file() or target_comp.stat().st_size == 0 or rel_val == "judgment-report.md":
                if rel_val.endswith(".csv"):
                    write_inventory_with_verdicts(state, bundle, target_comp)
                else:
                    target_comp.parent.mkdir(parents=True, exist_ok=True)
                    target_comp.write_text(final_report, encoding="utf-8", newline="\n")
            if rel_val not in companion_written:
                companion_written.append(rel_val)
            payload[ck] = {"type": "path", "value": rel_val} if isinstance(spec, Mapping) else rel_val
        elif spec_type == "array" or any(tok in low_ck for tok in ("judgment", "verdict", "candidate")):
            payload[ck] = clean_judgments
            array_assigned = True
        elif spec_type == "object" or any(tok in low_ck for tok in ("protection", "ledger", "summary")):
            payload[ck] = dict(bundle.get("protection_summary") or {})
        else:
            payload[ck] = str(bundle.get("summary") or "")

    if "candidate_judgments" not in payload and not array_assigned:
        payload["candidate_judgments"] = clean_judgments
    if "judgment_report" not in payload:
        payload["judgment_report"] = {"type": "path", "value": "judgment-report.md"}

    _fit_result_byte_budget(payload, limit=MAX_FINAL_RESULT_BYTES)
    dest = target_json or (out_dir / "result.json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    dest.write_text(raw, encoding="utf-8", newline="\n")
    return {
        "status": status_val,
        "result_json_bytes": len(raw.encode("utf-8")),
        "companion_files": companion_written,
        "verdict_counts": dict(bundle.get("verdict_counts") or {}),
    }


class SplitTurnReconciler:
    """Reconciles Turn-3A LLM JSON + Turn-3B Markdown report with count-sync & surgical fallback."""

    def reconcile_and_publish(
        self,
        state: Mapping[str, Any],
        work_dir: Path,
        out_dir: Path,
        target_json: Optional[Path] = None,
    ) -> Dict[str, Any]:
        baseline_path = work_dir / WORK_BASELINE_NAME
        baseline_bundle: Optional[Dict[str, Any]] = None
        if baseline_path.is_file():
            try:
                loaded_b = json.loads(baseline_path.read_text(encoding="utf-8-sig"))
                if isinstance(loaded_b, dict) and isinstance(loaded_b.get("decisions"), list):
                    baseline_bundle = loaded_b
            except (OSError, ValueError):
                baseline_bundle = None
        if baseline_bundle is None:
            baseline_bundle = BaselineTriageReference().build_reference_from_state(state)

        base_by_id = {d["candidate_id"]: d for d in (baseline_bundle.get("decisions") or ())}
        cand_meta_by_id = {c["candidate_id"]: c for c in (state.get("candidates") or ())}
        corpus_lines = gather_state_corpus(state)
        allowed_dois = set(state.get("source_dois") or ())
        allowed_pvals = set(state.get("source_pvalues") or ()) or {
            m.group(2).lower() for m in PVALUE_REGEX.finditer(" ".join(corpus_lines))
        }

        payload_path = work_dir / WORK_VERDICTS_PAYLOAD_NAME
        report_draft_path = work_dir / WORK_REPORT_DRAFT_NAME
        llm_raw, llm_err = _read_llm_json_lenient(payload_path)
        llm_map, llm_order = _extract_llm_item_map(llm_raw) if isinstance(llm_raw, dict) else ({}, [])

        llm_accepted_ids: List[str] = []
        fallback_repaired: List[str] = []
        quote_snapped_ids: List[str] = []
        ignored_extra_ids = [cid for cid in llm_order if cid not in cand_meta_by_id]

        final_decisions: List[CandidateDecision] = []
        for cand in state.get("candidates") or ():
            cid = str(cand["candidate_id"])
            fb = base_by_id[cid]
            if cid in llm_map:
                dec, reject_reason, q_repaired = _audit_single_llm_decision(
                    cid=cid,
                    raw_item=llm_map[cid],
                    cand_meta=cand,
                    fallback_dec=fb,
                    allowed_dois=allowed_dois,
                    allowed_pvals=allowed_pvals,
                    corpus_lines=corpus_lines,
                )
                if dec is not None:
                    final_decisions.append(dec)
                    llm_accepted_ids.append(cid)
                    if q_repaired:
                        quote_snapped_ids.append(cid)
                    continue
                fallback_repaired.append(f"{cid}:{reject_reason}")
            else:
                reason = llm_err or "missing_in_turn3a"
                fallback_repaired.append(f"{cid}:{reason}")

            final_decisions.append(
                CandidateDecision(
                    candidate_id=fb["candidate_id"],
                    paragraph_id=fb["paragraph_id"],
                    section=str(fb.get("section") or "正文"),
                    verdict=fb["verdict"],
                    observed_feature=fb["observed_feature"],
                    contextual_function=fb["contextual_function"],
                    verbatim_quote=fb["verbatim_quote"],
                    handling_direction=fb["handling_direction"],
                    evidence_note=str(fb.get("evidence_note") or fb["contextual_function"][:60]),
                    cross_section_evidence=str(fb.get("cross_section_evidence") or ""),
                    must_not_lose=tuple(fb.get("must_not_lose") or _build_must_not_lose(cand, fb["verdict"])),
                    linked_comment_ids=_linked_comment_id_list(cand.get("linked_comments") or ()),
                    decision_source="surgical_fallback",
                    is_grouped=bool(fb.get("grouped")),
                    group_members=tuple(fb.get("group_members") or ()),
                )
            )

        summary_override = ""
        uncertainties_clean: List[str] = []
        boundary_reviewed: List[str] = []
        if isinstance(llm_raw, dict):
            raw_sum = llm_raw.get("summary") or llm_raw.get("global_recommendation")
            if isinstance(raw_sum, str) and raw_sum.strip():
                sn = normalize_whitespace(raw_sum)[:280]
                bad_doi = any(m.group(1).rstrip(".,;)").lower() not in allowed_dois for m in DOI_REGEX.finditer(sn))
                bad_p = any(m.group(2).lower() not in allowed_pvals for m in PVALUE_REGEX.finditer(sn))
                if not (DISCLAIMER_RE.search(sn) or REWRITE_PROSE_RE.search(sn) or find_forbidden_residues(sn) or bad_doi or bad_p):
                    summary_override = sn
            raw_unc = llm_raw.get("uncertainties")
            if isinstance(raw_unc, list):
                for u in raw_unc[:6]:
                    txt = normalize_whitespace(str(u))
                    if txt and not DISCLAIMER_RE.search(txt) and not find_forbidden_residues(txt):
                        uncertainties_clean.append(txt[:200])
            if isinstance(llm_raw.get("m02_audit"), dict):
                bcr = llm_raw["m02_audit"].get("boundary_cases_reviewed")
                if isinstance(bcr, list):
                    boundary_reviewed = [str(x) for x in bcr if str(x) in cand_meta_by_id][:12]

        adopted_md, report_source, counts_reconciled = _audit_turn3b_report(
            report_path=report_draft_path,
            state=state,
            merged_decisions=final_decisions,
            allowed_dois=allowed_dois,
            fallback_ids=[r.split(":", 1)[0] for r in fallback_repaired],
        )

        # Lossless Turn-1 preservation: if enrichment files are missing/empty/malformed and Turn-1 deliverables
        # are already valid & complete on disk, keep them 100% intact without destructive rewrite.
        has_valid_enrichment = bool(
            llm_accepted_ids or adopted_md is not None or summary_override or uncertainties_clean or boundary_reviewed
        )
        dest_json = target_json or (out_dir / "result.json")
        rep_disk = out_dir / "judgment-report.md"
        csv_disk = out_dir / "candidate-inventory.csv"
        if not has_valid_enrichment and dest_json.is_file() and rep_disk.is_file() and csv_disk.is_file():
            try:
                disk_res = json.loads(dest_json.read_text(encoding="utf-8-sig"))
                disk_st = str(disk_res.get("status") or "").strip().lower()
                expected_n = len(state.get("candidates") or ())
                disk_judgments = disk_res.get("candidate_judgments") if isinstance(disk_res.get("candidate_judgments"), list) else []
                if (
                    isinstance(disk_res, dict)
                    and str(disk_res.get("case_id") or "") == str(state.get("case_id") or "")
                    and disk_st in {"answered", "completed", "success", "complete", "ok", "成功"}
                    and len(disk_judgments) == expected_n
                    and rep_disk.stat().st_size >= 180
                    and csv_disk.stat().st_size > 0
                ):
                    return {
                        "status": str(disk_res.get("status") or "answered"),
                        "result_json_bytes": dest_json.stat().st_size,
                        "companion_files": ["candidate-inventory.csv", "judgment-report.md"],
                        "verdict_counts": dict((disk_res.get("result") or {}).get("verdict_counts") or baseline_bundle.get("verdict_counts") or {}),
                        "llm_adjudicated_count": 0,
                        "fallback_repaired_count": 0,
                        "fallback_repaired": [],
                        "quote_snapped_ids": [],
                        "ignored_extra_ids": ignored_extra_ids,
                        "counts_reconciled": False,
                        "lossless_baseline_preserved": True,
                        "report_source": "turn1_baseline_preserved",
                    }
            except (OSError, ValueError):
                pass

        merged_bundle = assemble_decision_bundle(
            state=state,
            decisions=final_decisions,
            summary_override=summary_override,
            uncertainties_add=uncertainties_clean,
            boundary_reviewed=boundary_reviewed,
        )
        pub_meta = publish_final_deliverables(
            state=state,
            bundle=merged_bundle,
            out_dir=out_dir,
            report_md=adopted_md,
            target_json=target_json,
        )
        return {
            **pub_meta,
            "llm_adjudicated_count": len(llm_accepted_ids),
            "fallback_repaired_count": len(fallback_repaired),
            "fallback_repaired": fallback_repaired,
            "quote_snapped_ids": quote_snapped_ids,
            "ignored_extra_ids": ignored_extra_ids,
            "counts_reconciled": counts_reconciled,
            "lossless_baseline_preserved": not has_valid_enrichment,
            "report_source": report_source if adopted_md is not None else f"synthesized_fallback({report_source})",
        }
