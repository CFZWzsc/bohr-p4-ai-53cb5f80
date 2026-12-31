"""Schema normalization, candidate_groups consolidation, and neutral factual profiling."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from .xml_stream_parser import (
    CommentEntry,
    DocumentStreamResult,
    HighlightOccurrence,
    ParagraphRecord,
    compute_file_sha256,
    load_manuscript_document,
    normalize_whitespace,
)

IGNORED_DOC_FILENAMES = frozenset({
    "case.json",
    "input.json",
    "task.md",
    "prompt.md",
    "instructions.md",
    "desktop.ini",
})
COMMON_SPEC_SUBSTRINGS = ("task-instruction", "output-requirements", "expected_schema")

# Objective factual extraction regex tables (zero biased AI-penalty cues)
DOI_REGEX = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b", re.IGNORECASE)
PVALUE_REGEX = re.compile(r"\bp\s*([<=>≤≥])\s*(0?\.\d+(?:[eE][+-]?\d+)?|\d+\.?\d*[eE][+-]\d+)\b", re.IGNORECASE)
QUANT_UNIT_REGEX = re.compile(
    r"(?:"
    r"\bn\s*=\s*\d[\d,]*"
    r"|\d{2}%\s*CI\s*[:：]?\s*[\[\(（]?\s*-?\d+(?:\.\d+)?\s*(?:[-–—~～,，]|to)\s*-?\d+(?:\.\d+)?\s*[\]\)）]?"
    r"|\b(?:HR|OR|RR|R2|R²|r|F|t|z|χ2)\s*=\s*-?\d+(?:\.\d+)?"
    r"|-?\d+(?:\.\d+)?\s*(?:±\s*\d+(?:\.\d+)?)?\s*"
    r"(?:months|years|weeks|days|hours|mins|patients|samples|sites|participants|"
    r"mg/L|μg/L|ug/L|ng/mL|μmol/L|mmol/L|μmol|mmol|mM|kPa|MPa|Pa|kg|km|cm|mm|m²|m2|hr|"
    r"个月|小时|分钟|周年|站位|站点|测站|人次|%|‰|℃|°C|份|例|名|岁|周|年|月|日|天|人|户|组|次|h|d|yr|个)"
    r"|[<>≤≥]\s*-?\d+(?:\.\d+)?\s*%?"
    r")",
    re.IGNORECASE,
)
CITATION_REGEX = re.compile(
    r"(?:"
    r"\[\d+(?:\s*[-–,]\s*\d+)*\]"
    r"|[（(][A-Z][A-Za-z\-]+(?:\s+et\s+al\.)?,?\s*(?:19|20)\d{2}[a-z]?(?:;\s*[A-Z][A-Za-z\-]+(?:\s+et\s+al\.)?,?\s*(?:19|20)\d{2}[a-z]?)*[）)]"
    r")"
)

# Hyland (1998) epistemic hedge inventory — objective linguistic classification
HYLAND_HEDGE_TABLE: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("modal_hedge", re.compile(r"(?:可能|或许|未必|尚难|\bmay\b|\bmight\b|\bcould\b|\bwould\b)", re.IGNORECASE)),
    ("epistemic_verb", re.compile(r"(?:提示|倾向于|看似|暗示|\bsuggests?\b|\bindicates?\b|\bappears?\b|\bseems?\b)", re.IGNORECASE)),
    ("epistemic_adverb_adj", re.compile(r"(?:初步|相对|大致|潜在|部分地|\btentatively\b|\bpotentially\b|\bpartially\b|\blikely\b|\bapproximately\b)", re.IGNORECASE)),
    ("scope_limiter", re.compile(r"(?:仅适用于|受限于|仅限于|局限于|在.{0,12}条件下|不能直接外推|外推局限|样本量有限|观察性研究|横断面|单中心|\brestricted\s+to\b|\blimited\s+to\b|\bcannot\s+extrapolate\b|\bobservational\b|\bcross-sectional\b)", re.IGNORECASE)),
)

NEGATIVE_STAT_REGEX = re.compile(
    r"(?:未见显著|无统计学差异|未达到统计学显著|未观察到显著|无明显差异|并未|并非|并不|不能推出|不足以证明|尚无法证实|\bnot\s+(?:statistically\s+)?significant\b|\bno\s+significant\b|\bdid\s+not\s+reach\b|\bnull\s+(?:effect|association|result)\b|\bcannot\s+infer\b)",
    re.IGNORECASE,
)
CLINICAL_ETHICS_REGEX = re.compile(
    r"(?:伦理|知情同意|隐私|匿名化|临床适用|适应证|禁忌|受试者|审查委员会|\bIRB\b|\bethics\s+(?:review|approval|boundary)\b|\binformed\s+consent\b|\banonymiz\w*\b|\bclinical\s+eligibilit\w*\b)",
    re.IGNORECASE,
)
DEFINITION_CUE_REGEX = re.compile(
    r"(?:定义为|界定为|操作性定义|概念界定|是指|\bdefined\s+as\b|\boperationalized\s+as\b|\brefers\s+specifically\s+to\b)",
    re.IGNORECASE,
)
SEQUENCE_CUE_REGEX = re.compile(
    r"(?:其一|其二|其三|第一[，、]|第二[，、]|第三[，、]|第一步|第二步|首先|其次|随后|最后|步骤|流程|阶段|机制链|依次|先后|\bfirstly\b|\bsecondly\b|\bstep\s+\d)",
    re.IGNORECASE,
)
CROSS_SECTION_ANCHOR_REGEX = re.compile(
    r"(?:局限|外推|受限于|仅适用于|不能直接外推|观察性|横断面|单中心|单河口|伦理|知情同意|隐私|样本量|敏感性分析|敏感性检验|互证|研究命题|理论框架|操作性定义|界定为|未见显著|无统计学差异|临床适用|适应证|禁忌|\blimitation\b|\bobservational\b|\bcross-sectional\b|\bethics\b|\bsensitivity\b|\binformed\s+consent\b|\bnot\s+(?:statistically\s+)?significant\b)",
    re.IGNORECASE,
)

TARGET_CUE_PREFIX = r"(?:评估|审定|核查|针对|检查|审验|复核|判定|裁决|评判|assess|evaluate|check|review|for|target)"
ALLOW_REWRITE_REGEX = re.compile(
    r"(?:允许输出完整改写稿|请输出完整改写稿|authorized\s+to\s+rewrite\s+full\s+manuscript)",
    re.IGNORECASE,
)


def _build_scoped_cid_regex(prefix: str, sep: str) -> re.Pattern[str]:
    """Build strict case-scoped candidate ID regex that never hijacks IRB/COVID/IL-6/ICD-10 codes."""
    parts = [r"(?:C0[1-9]|C[1-9]\d|P0[1-9]|P[1-9]\d|CAND)[-_]\d{1,2}"]
    esc_pref = re.escape(prefix)
    if sep:
        parts.insert(0, rf"{esc_pref}{re.escape(sep)}\d{{1,2}}")
    else:
        parts.insert(0, rf"{esc_pref}\d{{1,2}}")
    joined = "|".join(dict.fromkeys(parts))
    return re.compile(rf"(?<![A-Za-z0-9\-])({joined})(?![A-Za-z0-9\-])")


def read_json_lenient(path: Path) -> Tuple[Optional[Any], Optional[str]]:
    if not path.is_file():
        return None, f"file_not_found:{path.name}"
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return None, f"io_error:{path.name}:{exc}"
    if not raw.strip():
        return {}, f"empty_json:{path.name}"
    try:
        return json.loads(raw), None
    except ValueError as exc:
        return None, f"json_decode_error:{path.name}:{exc}"


def _first_present(mapping: Mapping[str, Any], keys: Sequence[str], default: Any = None) -> Any:
    for key in keys:
        val = mapping.get(key)
        if val is not None and (not isinstance(val, str) or val.strip()):
            return val
    return default


def _unique_matches(rx: re.Pattern[str], text: str, limit: int = 8) -> Tuple[str, ...]:
    seen: List[str] = []
    for match in rx.finditer(text):
        tok = normalize_whitespace(match.group(0))
        if tok and tok not in seen:
            seen.append(tok)
            if len(seen) >= limit:
                break
    return tuple(seen)


@dataclass(frozen=True)
class FactualProfile:
    numbers_and_units: Tuple[str, ...] = ()
    p_values: Tuple[str, ...] = ()
    citations_and_dois: Tuple[str, ...] = ()
    hyland_epistemic_hedges: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    negative_stat_markers: Tuple[str, ...] = ()
    clinical_ethics_markers: Tuple[str, ...] = ()
    has_definition_cue: bool = False
    has_sequence_cue: bool = False
    cross_section_refs: Tuple[str, ...] = ()
    boundary_cues: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "numbers_and_units": list(self.numbers_and_units),
            "p_values": list(self.p_values),
            "citations_and_dois": list(self.citations_and_dois),
            "hyland_epistemic_hedges": {k: list(v) for k, v in self.hyland_epistemic_hedges.items()},
            "negative_stat_markers": list(self.negative_stat_markers),
            "clinical_ethics_markers": list(self.clinical_ethics_markers),
            "has_definition_cue": self.has_definition_cue,
            "has_sequence_cue": self.has_sequence_cue,
            "cross_section_refs": list(self.cross_section_refs),
            "boundary_cues": list(self.boundary_cues),
        }


@dataclass(frozen=True)
class FrozenCandidate:
    candidate_id: str
    paragraph_id: str
    section: str
    in_table: bool
    highlighted_span: str
    paragraph_text: str
    prev_paragraph: str
    next_paragraph: str
    is_grouped_ordinal: bool
    grouped_members: Tuple[str, ...]
    group_rule: str
    linked_comments: Tuple[Dict[str, str], ...]
    factual_profile: FactualProfile

    def to_dict(self) -> Dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "paragraph_id": self.paragraph_id,
            "section": self.section,
            "in_table": self.in_table,
            "highlighted_span": self.highlighted_span,
            "paragraph_text": self.paragraph_text,
            "prev_paragraph": self.prev_paragraph,
            "next_paragraph": self.next_paragraph,
            "is_grouped_ordinal": self.is_grouped_ordinal,
            "grouped_members": list(self.grouped_members),
            "group_rule": self.group_rule,
            "linked_comments": list(self.linked_comments),
            "factual_profile": self.factual_profile.to_dict(),
        }


@dataclass
class CaseWorkspace:
    case_id: str
    input_dir: str
    source_provenance: List[Dict[str, Any]] = field(default_factory=list)
    output_contract: Dict[str, Any] = field(default_factory=dict)
    read_only_mode: bool = True
    genre: str = ""
    author_scope: str = ""
    task_instruction: str = ""
    candidate_groups: List[Dict[str, Any]] = field(default_factory=list)
    paragraphs: List[ParagraphRecord] = field(default_factory=list)
    tables: List[List[List[str]]] = field(default_factory=list)
    comments: List[CommentEntry] = field(default_factory=list)
    candidates: List[FrozenCandidate] = field(default_factory=list)
    source_dois: List[str] = field(default_factory=list)
    source_pvalues: List[str] = field(default_factory=list)
    source_numbers: List[str] = field(default_factory=list)
    diagnostics: List[str] = field(default_factory=list)

    def to_state_dict(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "input_dir": self.input_dir,
            "source_provenance": list(self.source_provenance),
            "output_contract": self.output_contract,
            "read_only_mode": self.read_only_mode,
            "genre": self.genre,
            "author_scope": self.author_scope,
            "task_instruction": self.task_instruction,
            "candidate_groups": list(self.candidate_groups),
            "paragraphs_total": len(self.paragraphs),
            "tables_total": len(self.tables),
            "comments_total": len(self.comments),
            "candidates_total": len(self.candidates),
            "source_dois": list(self.source_dois),
            "source_pvalues": list(self.source_pvalues),
            "source_numbers": list(self.source_numbers),
            "diagnostics": list(self.diagnostics),
            "paragraphs": [p._asdict() for p in self.paragraphs[:500]],
            "tables": self.tables[:30],
            "comments": [c._asdict() for c in self.comments[:120]],
            "candidates": [c.to_dict() for c in self.candidates],
        }


def extract_neutral_factual_profile(
    span_text: str,
    para_text: str,
    para_id: str,
    distant_anchors: Sequence[Tuple[str, str]],
) -> FactualProfile:
    """Build strictly objective, non-judgmental linguistic & quantitative facts for a candidate."""
    combined = f"{span_text} {para_text}"
    nums = _unique_matches(QUANT_UNIT_REGEX, combined, limit=10)
    pvals = _unique_matches(PVALUE_REGEX, combined, limit=6)
    dois = [m.group(1).rstrip(".,;)") for m in DOI_REGEX.finditer(combined)]
    cites = list(_unique_matches(CITATION_REGEX, combined, limit=8))
    all_cites = tuple(dict.fromkeys([*dois, *cites]))

    hedges: Dict[str, Tuple[str, ...]] = {}
    for category, rx in HYLAND_HEDGE_TABLE:
        found = _unique_matches(rx, combined, limit=6)
        if found:
            hedges[category] = found

    neg_markers = _unique_matches(NEGATIVE_STAT_REGEX, combined, limit=6)
    clin_ethics = _unique_matches(CLINICAL_ETHICS_REGEX, combined, limit=6)
    has_def = bool(DEFINITION_CUE_REGEX.search(combined))
    has_seq = bool(SEQUENCE_CUE_REGEX.search(combined))

    distant_refs = tuple(
        label for anchor_pid, label in distant_anchors if anchor_pid != para_id
    )[:6]

    cues: List[str] = []
    if nums or pvals or all_cites:
        cues.append("quant_or_citation_anchor")
    if hedges:
        cues.append("hyland_epistemic_hedge")
    if neg_markers:
        cues.append("negative_or_null_marker")
    if clin_ethics:
        cues.append("clinical_or_ethics_scope")
    if has_def:
        cues.append("operational_definition_cue")
    if has_seq:
        cues.append("procedural_sequence_cue")
    if distant_refs:
        cues.append("cross_section_anchors_available")

    return FactualProfile(
        numbers_and_units=nums,
        p_values=pvals,
        citations_and_dois=all_cites,
        hyland_epistemic_hedges=hedges,
        negative_stat_markers=neg_markers,
        clinical_ethics_markers=clin_ethics,
        has_definition_cue=has_def,
        has_sequence_cue=has_seq,
        cross_section_refs=distant_refs,
        boundary_cues=tuple(cues),
    )


class SchemaConsolidator:
    """Loads Harbor/Wenyon case directories, merges candidate_groups, and profiles candidates."""

    def load_workspace(self, target: Path) -> CaseWorkspace:
        in_dir, cfg, cfg_base, diags = self._resolve_config(target)
        raw_cid = _first_present(cfg, ("case_id", "id", "caseId"))
        case_id = str(raw_cid).strip() if raw_cid else (cfg_base.name or in_dir.name or "unnamed_case")
        contract = cfg.get("output_contract") if isinstance(cfg.get("output_contract"), dict) else {}
        genre = str(_first_present(cfg, ("genre", "manuscript_type", "difficulty"), "") or "")
        author_scope = str(_first_present(cfg, ("author_scope", "locking_rules", "edit_scope"), "") or "")
        task_text = self._collect_instructions(in_dir, cfg_base, cfg)

        doc_specs, note_files = self._discover_inputs(in_dir, cfg_base, cfg)
        comments_by_id: Dict[str, CommentEntry] = {}
        anchor_notes: List[Tuple[str, str, CommentEntry]] = []
        self._load_inline_notes(cfg, comments_by_id, anchor_notes)
        self._load_external_notes(note_files, comments_by_id, anchor_notes, diags)

        all_paras: List[ParagraphRecord] = []
        all_tables: List[List[List[str]]] = []
        all_highlights: List[HighlightOccurrence] = []
        provenance: List[Dict[str, Any]] = []

        for doc_path, expected_sha in doc_specs:
            sha_actual = compute_file_sha256(doc_path)
            rel_name = self._relative_name(doc_path, in_dir)
            prov: Dict[str, Any] = {
                "file": rel_name,
                "sha256": sha_actual,
                "bytes": doc_path.stat().st_size,
            }
            if expected_sha:
                prov["expected_sha256"] = expected_sha.lower()
                prov["sha256_match"] = sha_actual.lower() == expected_sha.lower()
            provenance.append(prov)

            parsed: DocumentStreamResult = load_manuscript_document(doc_path, start_para_seq=len(all_paras) + 1)
            diags.extend(parsed.diagnostics)
            for k, entry in parsed.comments.items():
                comments_by_id.setdefault(k, entry)
            all_paras.extend(parsed.paragraphs)
            all_tables.extend(parsed.tables)
            all_highlights.extend(parsed.highlights)

        # Attach external notes that specify paragraph_anchor
        if anchor_notes and all_paras:
            all_paras, all_highlights = self._bind_anchored_notes(all_paras, all_highlights, anchor_notes)

        groups = [g for g in (cfg.get("candidate_groups") or []) if isinstance(g, dict)]
        explicit_cands = cfg.get("candidates") if isinstance(cfg.get("candidates"), list) else []

        frozen_candidates = self._consolidate_candidates(
            case_id=case_id,
            highlights=all_highlights,
            paragraphs=all_paras,
            comments_by_id=comments_by_id,
            groups=groups,
            explicit_cands=explicit_cands,
        )
        if comments_by_id and frozen_candidates:
            frozen_candidates = self._enrich_candidate_comment_links(
                frozen_candidates, comments_by_id, anchor_notes
            )

        # Global provenance pools for verification (paragraphs + tables + comments)
        full_corpus = " ".join(
            [
                *(p.text for p in all_paras),
                *(c.text for c in comments_by_id.values()),
                *(" ".join(row) for tbl in all_tables for row in tbl),
            ]
        )
        source_dois = sorted({m.group(1).rstrip(".,;)").lower() for m in DOI_REGEX.finditer(full_corpus)})
        source_pvals = sorted({m.group(2).lower() for m in PVALUE_REGEX.finditer(full_corpus)})
        source_nums = list(_unique_matches(QUANT_UNIT_REGEX, full_corpus, limit=60))

        policy_text = " ".join([task_text, author_scope, *(c.text for c in comments_by_id.values())])
        read_only = not bool(ALLOW_REWRITE_REGEX.search(policy_text))

        return CaseWorkspace(
            case_id=case_id,
            input_dir=str(in_dir),
            source_provenance=provenance,
            output_contract=contract,
            read_only_mode=read_only,
            genre=genre,
            author_scope=author_scope,
            task_instruction=task_text,
            candidate_groups=groups,
            paragraphs=all_paras,
            tables=all_tables,
            comments=list(comments_by_id.values()),
            candidates=frozen_candidates,
            source_dois=source_dois,
            source_pvalues=source_pvals,
            source_numbers=source_nums,
            diagnostics=diags,
        )

    @staticmethod
    def _relative_name(path: Path, root: Path) -> str:
        try:
            return path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return path.name

    def _resolve_config(self, target: Path) -> Tuple[Path, Dict[str, Any], Path, List[str]]:
        diags: List[str] = []
        cfg: Dict[str, Any] = {}
        root_dir = target.parent if target.is_file() else target
        cfg_base = root_dir

        if not target.exists():
            diags.append(f"input_path_missing:{target.name}")
            return root_dir, cfg, cfg_base, diags

        json_files: List[Path] = []
        if target.is_file() and target.suffix.lower() == ".json":
            json_files.append(target)
            cfg_base = target.parent
        for name in ("input.json", "case.json"):
            cand = cfg_base / name
            if cand.is_file() and cand not in json_files:
                json_files.append(cand)

        if not json_files and root_dir.is_dir():
            nested_probes = (
                sorted(root_dir.glob("environment/cases/*/input.json")),
                sorted(root_dir.glob("cases/*/input.json")),
                sorted(root_dir.rglob("input.json")),
                sorted(root_dir.rglob("case.json")),
            )
            chosen: Optional[Path] = next((hits[0] for hits in nested_probes if hits), None)
            if chosen is not None:
                cfg_base = chosen.parent
                json_files.append(chosen)
                sibling_name = "case.json" if chosen.name.lower() == "input.json" else "input.json"
                sibling = cfg_base / sibling_name
                if sibling.is_file():
                    json_files.append(sibling)

        for jf in json_files:
            loaded, err = read_json_lenient(jf)
            if err:
                diags.append(err)
            if isinstance(loaded, dict):
                cfg.update(loaded)
                if jf.parent != root_dir or "material" in loaded or "materials" in loaded:
                    cfg_base = jf.parent
        return root_dir, cfg, cfg_base, diags

    def _collect_instructions(self, root_dir: Path, cfg_base: Path, cfg: Mapping[str, Any]) -> str:
        chunks: List[str] = []
        seen_files: Set[Path] = set()
        search_dirs: List[Path] = []
        for d in (cfg_base, root_dir):
            if d.is_dir() and d.resolve() not in {x.resolve() for x in search_dirs}:
                search_dirs.append(d)

        for d in search_dirs:
            for fname in ("task.md", "prompt.md", "instructions.md"):
                fp = d / fname
                if fp.is_file():
                    rp = fp.resolve()
                    if rp not in seen_files:
                        seen_files.add(rp)
                        body = fp.read_text(encoding="utf-8-sig", errors="replace").strip()
                        if body:
                            chunks.append(body)
        for rel_key in ("common_task", "common_output"):
            rel_val = cfg.get(rel_key)
            if isinstance(rel_val, str) and rel_val.strip():
                for base_d in (cfg_base, root_dir):
                    fp = (base_d / rel_val).resolve()
                    if fp.is_file() and fp not in seen_files:
                        seen_files.add(fp)
                        body = fp.read_text(encoding="utf-8-sig", errors="replace").strip()
                        if body:
                            chunks.append(body)
                        break
        inline_inst = _first_present(cfg, ("instruction", "task_instruction", "prompt"))
        if isinstance(inline_inst, str) and inline_inst.strip():
            chunks.append(inline_inst.strip())
        return "\n\n".join(c for c in chunks if c)

    def _discover_inputs(
        self, root_dir: Path, cfg_base: Path, cfg: Mapping[str, Any]
    ) -> Tuple[List[Tuple[Path, str]], List[Path]]:
        docx_entries: List[Tuple[Path, str]] = []
        fallback_entries: List[Tuple[Path, str]] = []
        note_files: List[Path] = []
        seen_paths: Set[Path] = set()
        seen_notes: Set[Path] = set()

        def _register_doc(path: Path, expected_sha: str = "") -> bool:
            if not path.is_file():
                return False
            resolved = path.resolve()
            if resolved in seen_paths:
                return True
            seen_paths.add(resolved)
            ext = path.suffix.lower()
            if ext == ".docx":
                docx_entries.append((path, expected_sha))
                return True
            if ext in {".md", ".txt", ".tex", ".pdf"}:
                fallback_entries.append((path, expected_sha))
                return True
            return False

        def _resolve_material_ref(raw_path: str, expected_sha: str = "") -> None:
            for base_d in (cfg_base, root_dir):
                if _register_doc(base_d / raw_path, expected_sha):
                    return

        # Explicit material / materials fields (dict, string, or list)
        mat = cfg.get("material")
        if isinstance(mat, dict) and isinstance(mat.get("path"), str):
            _resolve_material_ref(mat["path"], str(mat.get("sha256") or ""))
        elif isinstance(mat, str) and mat.strip():
            _resolve_material_ref(mat.strip(), "")

        mats = cfg.get("materials")
        if isinstance(mats, list):
            for item in mats:
                if isinstance(item, dict) and isinstance(item.get("path"), str):
                    _resolve_material_ref(item["path"], str(item.get("sha256") or ""))
                elif isinstance(item, str) and item.strip():
                    _resolve_material_ref(item.strip(), "")

        def _scan_dir(scan_root: Path) -> None:
            if not scan_root.is_dir():
                return
            for fp in sorted(scan_root.rglob("*")):
                if not fp.is_file():
                    continue
                low = fp.name.lower()
                if low in IGNORED_DOC_FILENAMES or any(s in low for s in COMMON_SPEC_SUBSTRINGS):
                    continue
                ext = fp.suffix.lower()
                if ext in {".docx", ".md", ".txt", ".tex", ".pdf"}:
                    _register_doc(fp, "")
                elif ext == ".json" and ("note" in low or "comment" in low):
                    rp = fp.resolve()
                    if rp not in seen_notes:
                        seen_notes.add(rp)
                        note_files.append(fp)

        # Scan active case directory (cfg_base) first to isolate nested Wenyon cases
        _scan_dir(cfg_base)
        if not docx_entries and not fallback_entries and cfg_base.resolve() != root_dir.resolve():
            _scan_dir(root_dir)

        # Prefer .docx whenever present; fall back to text/md/pdf otherwise
        selected_docs = docx_entries if docx_entries else fallback_entries
        return selected_docs, note_files

    @staticmethod
    def _load_inline_notes(
        cfg: Mapping[str, Any],
        comments_by_id: Dict[str, CommentEntry],
        anchor_notes: List[Tuple[str, str, CommentEntry]],
    ) -> None:
        raw_items: List[Any] = []
        for key in ("comments", "notes", "review_notes"):
            val = cfg.get(key)
            if isinstance(val, list):
                raw_items.extend(val)
        auto_seq = 1
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            body = normalize_whitespace(str(_first_present(item, ("text", "body", "note", "comment"), "") or ""))
            if not body:
                continue
            nid = str(_first_present(item, ("id", "note_id", "comment_id"), f"IN{auto_seq}")).strip()
            auto_seq += 1
            author = str(_first_present(item, ("author", "role", "reviewer"), "reviewer")).strip()
            date = str(_first_present(item, ("date", "timestamp"), "") or "").strip()
            entry = CommentEntry(comment_id=nid, author=author, date=date, text=body)
            comments_by_id.setdefault(nid, entry)
            p_anchor = normalize_whitespace(str(item.get("paragraph_anchor") or ""))
            cid_hint = str(item.get("candidate_id") or "").strip()
            if p_anchor or cid_hint:
                anchor_notes.append((p_anchor, cid_hint, entry))

    def _load_external_notes(
        self,
        note_files: Sequence[Path],
        comments_by_id: Dict[str, CommentEntry],
        anchor_notes: List[Tuple[str, str, CommentEntry]],
        diags: List[str],
    ) -> None:
        auto_seq = 1
        for nf in note_files:
            data, err = read_json_lenient(nf)
            if err:
                diags.append(err)
                continue
            raw_items: List[Any] = []
            if isinstance(data, list):
                raw_items = data
            elif isinstance(data, dict):
                for key in ("comments", "notes", "review_notes"):
                    if isinstance(data.get(key), list):
                        raw_items = data[key]
                        break
            for item in raw_items:
                if not isinstance(item, dict):
                    continue
                body = normalize_whitespace(str(_first_present(item, ("text", "body", "note", "comment"), "") or ""))
                if not body:
                    continue
                nid = str(_first_present(item, ("id", "note_id", "comment_id"), f"N{auto_seq}")).strip()
                auto_seq += 1
                author = str(_first_present(item, ("author", "role", "reviewer"), "reviewer")).strip()
                date = str(_first_present(item, ("date", "timestamp"), "") or "").strip()
                entry = CommentEntry(comment_id=nid, author=author, date=date, text=body)
                comments_by_id[nid] = entry
                p_anchor = normalize_whitespace(str(item.get("paragraph_anchor") or ""))
                cid_hint = str(item.get("candidate_id") or "").strip()
                if p_anchor or cid_hint:
                    anchor_notes.append((p_anchor, cid_hint, entry))

    @staticmethod
    def _bind_anchored_notes(
        paragraphs: List[ParagraphRecord],
        highlights: List[HighlightOccurrence],
        anchor_notes: Sequence[Tuple[str, str, CommentEntry]],
    ) -> Tuple[List[ParagraphRecord], List[HighlightOccurrence]]:
        para_extra: Dict[str, List[str]] = {}
        for p_anchor, _cid_hint, entry in anchor_notes:
            if not p_anchor:
                continue
            for para in paragraphs:
                if p_anchor in para.text:
                    para_extra.setdefault(para.paragraph_id, []).append(entry.comment_id)

        if not para_extra:
            return paragraphs, highlights

        new_paras = [
            ParagraphRecord(
                p.paragraph_id,
                p.section,
                p.text,
                p.in_table,
                tuple(dict.fromkeys([*p.comment_ids, *para_extra.get(p.paragraph_id, [])])),
            )
            for p in paragraphs
        ]
        new_hls = [
            HighlightOccurrence(
                h.paragraph_id,
                h.section,
                h.span_text,
                h.paragraph_text,
                h.in_table,
                tuple(dict.fromkeys([*h.comment_ids, *para_extra.get(h.paragraph_id, [])])),
            )
            for h in highlights
        ]
        return new_paras, new_hls

    @staticmethod
    def _infer_prefix_style(case_id: str, groups: Sequence[Mapping[str, Any]]) -> Tuple[str, str]:
        if re.match(r"^(?:C\d{1,2}|P\d{1,2})$", case_id):
            return case_id, "-"
        for grp in groups:
            gid = str(grp.get("id") or "").strip()
            m_dash = re.match(r"^([A-Za-z][A-Za-z0-9]*)-(\d+)$", gid)
            if m_dash:
                return m_dash.group(1), "-"
            m_compact = re.match(r"^([A-Za-z]+)(\d+)$", gid)
            if m_compact:
                return m_compact.group(1), ""
        return "CAND", "-"

    @staticmethod
    def _enrich_candidate_comment_links(
        candidates: Sequence[FrozenCandidate],
        comments_by_id: Mapping[str, CommentEntry],
        anchor_notes: Sequence[Tuple[str, str, CommentEntry]],
    ) -> List[FrozenCandidate]:
        """Bind unanchored notes that cite an explicit candidate_id or exact unique p-value."""
        explicit_by_cid: Dict[str, List[CommentEntry]] = {}
        for _p_anchor, cid_hint, entry in anchor_notes:
            if cid_hint:
                explicit_by_cid.setdefault(cid_hint, []).append(entry)

        pval_to_cids: Dict[str, List[str]] = {}
        for cand in candidates:
            for pv in cand.factual_profile.p_values:
                norm_pv = re.sub(r"\s+", "", pv.lower())
                pval_to_cids.setdefault(norm_pv, []).append(cand.candidate_id)

        extra_links: Dict[str, List[CommentEntry]] = {}
        cand_ids = {c.candidate_id for c in candidates}
        for entry in comments_by_id.values():
            for cid in cand_ids:
                if re.search(rf"(?<![A-Za-z0-9]){re.escape(cid)}(?![A-Za-z0-9])", entry.text):
                    extra_links.setdefault(cid, []).append(entry)
            for m in PVALUE_REGEX.finditer(entry.text):
                norm_pv = re.sub(r"\s+", "", m.group(0).lower())
                matched_cids = pval_to_cids.get(norm_pv, [])
                if len(matched_cids) == 1:
                    extra_links.setdefault(matched_cids[0], []).append(entry)

        out: List[FrozenCandidate] = []
        for cand in candidates:
            existing_ids = {d["comment_id"] for d in cand.linked_comments}
            additions: List[Dict[str, str]] = []
            for e in (*explicit_by_cid.get(cand.candidate_id, ()), *extra_links.get(cand.candidate_id, ())):
                if e.comment_id not in existing_ids:
                    existing_ids.add(e.comment_id)
                    additions.append({
                        "comment_id": e.comment_id,
                        "author": e.author,
                        "date": e.date,
                        "text": e.text,
                    })
            if additions:
                out.append(
                    FrozenCandidate(
                        candidate_id=cand.candidate_id,
                        paragraph_id=cand.paragraph_id,
                        section=cand.section,
                        in_table=cand.in_table,
                        highlighted_span=cand.highlighted_span,
                        paragraph_text=cand.paragraph_text,
                        prev_paragraph=cand.prev_paragraph,
                        next_paragraph=cand.next_paragraph,
                        is_grouped_ordinal=cand.is_grouped_ordinal,
                        grouped_members=cand.grouped_members,
                        group_rule=cand.group_rule,
                        linked_comments=(*cand.linked_comments, *additions),
                        factual_profile=cand.factual_profile,
                    )
                )
            else:
                out.append(cand)
        return out

    @staticmethod
    def _build_distant_anchors(paragraphs: Sequence[ParagraphRecord]) -> List[Tuple[str, str]]:
        anchors: List[Tuple[str, str]] = []
        for p in paragraphs:
            if CROSS_SECTION_ANCHOR_REGEX.search(p.text):
                anchors.append((p.paragraph_id, f"{p.paragraph_id}({p.section[:24]}): {p.text[:140]}"))
        return anchors

    @staticmethod
    def _adjacent_texts(paragraphs: Sequence[ParagraphRecord], idx: Optional[int]) -> Tuple[str, str]:
        if idx is None:
            return "", ""
        prev_t = f"[{paragraphs[idx - 1].paragraph_id}|{paragraphs[idx - 1].section[:20]}] {paragraphs[idx - 1].text[:360]}" if idx > 0 else ""
        next_t = f"[{paragraphs[idx + 1].paragraph_id}|{paragraphs[idx + 1].section[:20]}] {paragraphs[idx + 1].text[:360]}" if idx + 1 < len(paragraphs) else ""
        return prev_t, next_t

    @staticmethod
    def _comments_to_dicts(cids: Iterable[str], comments_by_id: Mapping[str, CommentEntry]) -> Tuple[Dict[str, str], ...]:
        out: List[Dict[str, str]] = []
        for cid in cids:
            entry = comments_by_id.get(cid)
            if entry is not None:
                out.append({
                    "comment_id": entry.comment_id,
                    "author": entry.author,
                    "date": entry.date,
                    "text": entry.text,
                })
        return tuple(out)

    def _consolidate_candidates(
        self,
        case_id: str,
        highlights: Sequence[HighlightOccurrence],
        paragraphs: Sequence[ParagraphRecord],
        comments_by_id: Mapping[str, CommentEntry],
        groups: Sequence[Mapping[str, Any]],
        explicit_cands: Sequence[Any],
    ) -> List[FrozenCandidate]:
        para_pos = {p.paragraph_id: idx for idx, p in enumerate(paragraphs)}
        distant_anchors = self._build_distant_anchors(paragraphs)

        if explicit_cands and not highlights:
            return self._materialize_explicit(case_id, explicit_cands, paragraphs, para_pos, comments_by_id, distant_anchors)

        prefix, sep = self._infer_prefix_style(case_id, groups)
        scoped_cid_re = _build_scoped_cid_regex(prefix, sep)
        target_cue_re = re.compile(
            rf"{TARGET_CUE_PREFIX}\s*[:：]?\s*{scoped_cid_re.pattern}",
            re.IGNORECASE,
        )
        span_label_re = re.compile(
            rf"^(?:\[?{scoped_cid_re.pattern}\]?\s*[:：])",
        )
        reserved = {str(g.get("id") or "").strip() for g in groups if str(g.get("id") or "").strip()}
        taken: Set[str] = set(reserved)
        seq_num = 1

        def _next_sequential_id() -> str:
            nonlocal seq_num
            while True:
                proposal = f"{prefix}{sep}{seq_num}"
                seq_num += 1
                if proposal not in taken:
                    taken.add(proposal)
                    return proposal

        def allocate_id(hl: HighlightOccurrence, linked: Sequence[Dict[str, str]]) -> str:
            # 1. Explicit target candidate ID inside linked reviewer/author comments
            for cm in linked:
                ctext = cm["text"]
                all_hits = list(dict.fromkeys(m.group(1) for m in scoped_cid_re.finditer(ctext)))
                if not all_hits:
                    continue
                if len(all_hits) == 1:
                    sole = all_hits[0]
                    if sole not in taken:
                        taken.add(sole)
                        return sole
                    continue
                # Multi-ID cross-referencing comment (e.g. "对照 C03-2、C03-4 与 C03-7 评估 C03-8")
                cue_hits = [m.group(1) for m in target_cue_re.finditer(ctext) if m.group(1) not in taken]
                if cue_hits:
                    chosen = cue_hits[-1]
                    taken.add(chosen)
                    return chosen
                untaken_hits = [h for h in all_hits if h not in taken]
                if len(untaken_hits) == 1:
                    taken.add(untaken_hits[0])
                    return untaken_hits[0]
                expected_seq = f"{prefix}{sep}{seq_num}"
                if expected_seq in untaken_hits:
                    taken.add(expected_seq)
                    return expected_seq

            # 2. Explicit leading candidate tag inside span (never arbitrary IRB/COVID/IL-6 codes)
            m_sp = span_label_re.search(hl.span_text.strip())
            if m_sp and m_sp.group(1) not in taken:
                taken.add(m_sp.group(1))
                return m_sp.group(1)

            # 3. Clean sequential fallback
            return _next_sequential_id()

        def find_group(hl: HighlightOccurrence) -> Optional[Mapping[str, Any]]:
            norm_para = normalize_whitespace(hl.paragraph_text)
            norm_span = normalize_whitespace(hl.span_text)
            for grp in groups:
                anchor = normalize_whitespace(str(grp.get("paragraph_anchor") or ""))
                members = [normalize_whitespace(str(m)) for m in (grp.get("members") or []) if normalize_whitespace(str(m))]
                if anchor and anchor not in norm_para:
                    continue
                if members and any((m in norm_span or norm_span in m) for m in members):
                    return grp
            return None

        absorbed: Set[int] = set()
        frozen: List[FrozenCandidate] = []

        for idx, hl in enumerate(highlights):
            if idx in absorbed:
                continue
            grp = find_group(hl)
            prev_p, next_p = self._adjacent_texts(paragraphs, para_pos.get(hl.paragraph_id))

            if grp is not None:
                member_spans: List[str] = [hl.span_text]
                merged_cids: List[str] = list(hl.comment_ids)
                for later_idx in range(idx + 1, len(highlights)):
                    if later_idx not in absorbed and find_group(highlights[later_idx]) is grp:
                        absorbed.add(later_idx)
                        member_spans.append(highlights[later_idx].span_text)
                        merged_cids.extend(highlights[later_idx].comment_ids)

                unique_spans = tuple(dict.fromkeys(member_spans))
                linked = self._comments_to_dicts(dict.fromkeys(merged_cids), comments_by_id)
                gid = str(grp.get("id") or "").strip() or allocate_id(hl, linked)
                joined_span = " / ".join(unique_spans)
                rule_note = normalize_whitespace(
                    str(grp.get("reference_boundary") or grp.get("scope") or "")
                )
                profile = extract_neutral_factual_profile(joined_span, hl.paragraph_text, hl.paragraph_id, distant_anchors)
                frozen.append(
                    FrozenCandidate(
                        candidate_id=gid,
                        paragraph_id=hl.paragraph_id,
                        section=hl.section,
                        in_table=hl.in_table,
                        highlighted_span=joined_span,
                        paragraph_text=hl.paragraph_text,
                        prev_paragraph=prev_p,
                        next_paragraph=next_p,
                        is_grouped_ordinal=True,
                        grouped_members=unique_spans,
                        group_rule=rule_note,
                        linked_comments=linked,
                        factual_profile=profile,
                    )
                )
            else:
                linked = self._comments_to_dicts(hl.comment_ids, comments_by_id)
                cid = allocate_id(hl, linked)
                profile = extract_neutral_factual_profile(hl.span_text, hl.paragraph_text, hl.paragraph_id, distant_anchors)
                frozen.append(
                    FrozenCandidate(
                        candidate_id=cid,
                        paragraph_id=hl.paragraph_id,
                        section=hl.section,
                        in_table=hl.in_table,
                        highlighted_span=hl.span_text,
                        paragraph_text=hl.paragraph_text,
                        prev_paragraph=prev_p,
                        next_paragraph=next_p,
                        is_grouped_ordinal=False,
                        grouped_members=(),
                        group_rule="",
                        linked_comments=linked,
                        factual_profile=profile,
                    )
                )
        return frozen

    def _materialize_explicit(
        self,
        case_id: str,
        explicit_cands: Sequence[Any],
        paragraphs: Sequence[ParagraphRecord],
        para_pos: Mapping[str, int],
        comments_by_id: Mapping[str, CommentEntry],
        distant_anchors: Sequence[Tuple[str, str]],
    ) -> List[FrozenCandidate]:
        prefix, sep = self._infer_prefix_style(case_id, ())
        out: List[FrozenCandidate] = []
        for idx, raw in enumerate(explicit_cands, start=1):
            if not isinstance(raw, dict):
                continue
            cid = str(_first_present(raw, ("candidate_id", "id"), f"{prefix}{sep}{idx}")).strip()
            span = normalize_whitespace(str(_first_present(raw, ("span", "highlighted_span", "text", "excerpt"), "") or ""))
            host = next((p for p in paragraphs if span and span in p.text), None)
            pid = host.paragraph_id if host else f"P{idx:03d}"
            ptxt = host.text if host else normalize_whitespace(str(_first_present(raw, ("paragraph", "context"), span) or ""))
            prev_p, next_p = self._adjacent_texts(paragraphs, para_pos.get(pid))
            linked = self._comments_to_dicts(host.comment_ids, comments_by_id) if host else ()
            profile = extract_neutral_factual_profile(span or ptxt[:80], ptxt, pid, distant_anchors)
            out.append(
                FrozenCandidate(
                    candidate_id=cid,
                    paragraph_id=pid,
                    section=host.section if host else "正文",
                    in_table=host.in_table if host else False,
                    highlighted_span=span or ptxt[:80],
                    paragraph_text=ptxt,
                    prev_paragraph=prev_p,
                    next_paragraph=next_p,
                    is_grouped_ordinal=False,
                    grouped_members=(),
                    group_rule="",
                    linked_comments=linked,
                    factual_profile=profile,
                )
            )
        return out
