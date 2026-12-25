"""ManuscriptContextReader: Pure-stdlib OOXML/Markdown/text (+ guarded PDF) reader for highlighted editorial candidates."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

try:
    import fitz as _pymupdf  # type: ignore[import-not-found]
    try:
        _pymupdf.TOOLS.mupdf_display_errors(False)
    except Exception:
        pass
except ImportError:
    _pymupdf = None

try:
    from pypdf import PdfReader as _PypdfReader  # type: ignore[import-not-found]
except ImportError:
    _PypdfReader = None

OOXML_MAIN = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
TAG_P = f"{{{OOXML_MAIN}}}p"
TAG_TBL = f"{{{OOXML_MAIN}}}tbl"
TAG_TR = f"{{{OOXML_MAIN}}}tr"
TAG_TC = f"{{{OOXML_MAIN}}}tc"
TAG_R = f"{{{OOXML_MAIN}}}r"
TAG_RPR = f"{{{OOXML_MAIN}}}rPr"
TAG_PPR = f"{{{OOXML_MAIN}}}pPr"
TAG_PSTYLE = f"{{{OOXML_MAIN}}}pStyle"
TAG_HL = f"{{{OOXML_MAIN}}}highlight"
TAG_SHD = f"{{{OOXML_MAIN}}}shd"
TAG_T = f"{{{OOXML_MAIN}}}t"
TAG_COMMENT = f"{{{OOXML_MAIN}}}comment"
TAG_C_START = f"{{{OOXML_MAIN}}}commentRangeStart"
TAG_C_REF = f"{{{OOXML_MAIN}}}commentReference"
ATTR_ID = f"{{{OOXML_MAIN}}}id"
ATTR_AUTHOR = f"{{{OOXML_MAIN}}}author"
ATTR_VAL = f"{{{OOXML_MAIN}}}val"
ATTR_FILL = f"{{{OOXML_MAIN}}}fill"

HIGHLIGHT_COLOR_TOKENS: frozenset[str] = frozenset({"yellow", "lightyellow", "darkyellow"})
SHADING_HEX_TOKENS: frozenset[str] = frozenset({"FFFF00", "FFF2CC", "FFFF99", "FFEB9C", "FFE699", "FFF59D", "FEF2CB"})
CONFIG_FILENAMES: frozenset[str] = frozenset({"case.json", "input.json", "task.md", "prompt.md", "instructions.md", "desktop.ini"})

INLINE_HIGHLIGHT_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"==((?:(?!==)[^\n]){2,240})=="),
    re.compile(r"【高亮[:：]?([^】\n]{2,240})】"),
)
EXPLICIT_CID_PATTERN = re.compile(r"\b((?:C0\d|P0\d|CAND|MT|ITEM)[-_]\d{1,3})\b")
DOI_PATTERN = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b", re.IGNORECASE)
HEADING_NUMBER_PATTERN = re.compile(r"^(?:[一二三四五六七八九十]+、|\d+(?:\.\d+)?[\.、\s])")
READONLY_ALLOW_REWRITE_PATTERN = re.compile(
    r"(?:允许输出完整改写稿|authorized\s+to\s+rewrite\s+full\s+manuscript|produce\s+rewritten\s+draft)",
    re.IGNORECASE,
)


def collapse_spaces(raw: str) -> str:
    return " ".join((raw or "").replace("\u00a0", " ").split())


def load_json_tolerant(file_path: Path) -> Tuple[Optional[Any], Optional[str]]:
    if not file_path.is_file():
        return None, f"missing:{file_path.name}"
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return None, f"read_error:{exc}"
    stripped = text.strip()
    if not stripped:
        return {}, "empty_payload"
    try:
        return json.loads(stripped), None
    except json.JSONDecodeError as exc:
        return None, f"malformed_json:{exc.msg}"


@dataclass(frozen=True)
class AuthorNote:
    note_id: str
    author: str
    body: str


@dataclass(frozen=True)
class ManuscriptParagraph:
    para_id: str
    section_title: str
    text: str
    inside_table: bool = False
    linked_notes: Tuple[AuthorNote, ...] = ()


@dataclass(frozen=True)
class HighlightToken:
    para_id: str
    section_title: str
    span_text: str
    para_text: str
    linked_notes: Tuple[AuthorNote, ...] = ()


@dataclass(frozen=True)
class GroupedCandidate:
    candidate_id: str
    para_id: str
    section_title: str
    highlighted_span: str
    para_text: str
    prev_excerpt: str
    next_excerpt: str
    is_ordinal_group: bool = False
    member_spans: Tuple[str, ...] = ()
    group_rule: str = ""
    linked_notes: Tuple[AuthorNote, ...] = ()


@dataclass
class EditorialPacket:
    case_id: str
    input_root: str
    source_files: List[str] = field(default_factory=list)
    output_contract: Dict[str, Any] = field(default_factory=dict)
    read_only_enforced: bool = True
    task_instructions: str = ""
    paragraphs: List[ManuscriptParagraph] = field(default_factory=list)
    tables: List[List[List[str]]] = field(default_factory=list)
    notes: List[AuthorNote] = field(default_factory=list)
    candidates: List[GroupedCandidate] = field(default_factory=list)
    candidate_groups_raw: List[Dict[str, Any]] = field(default_factory=list)
    observed_dois: List[str] = field(default_factory=list)
    diagnostics: List[str] = field(default_factory=list)

    def to_serializable(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "input_root": self.input_root,
            "source_files": list(self.source_files),
            "output_contract": self.output_contract,
            "read_only_enforced": self.read_only_enforced,
            "task_instructions": self.task_instructions,
            "paragraphs_count": len(self.paragraphs),
            "tables_count": len(self.tables),
            "notes_count": len(self.notes),
            "candidates_count": len(self.candidates),
            "observed_dois": list(self.observed_dois),
            "candidate_groups_raw": list(self.candidate_groups_raw),
            "diagnostics": list(self.diagnostics),
            "paragraphs": [asdict(p) for p in self.paragraphs[:500]],
            "tables": self.tables[:30],
            "notes": [asdict(n) for n in self.notes[:100]],
            "candidates": [asdict(c) for c in self.candidates],
        }


class XmlHighlightScanner:
    """Stateful OOXML scanner extracting paragraphs, tables, yellow spans, and Word comments."""

    def __init__(self) -> None:
        self._seq: int = 0
        self._active_heading: str = "正文"
        self._notes_index: Dict[str, AuthorNote] = {}
        self.paragraphs: List[ManuscriptParagraph] = []
        self.tables: List[List[List[str]]] = []
        self.highlights: List[HighlightToken] = []

    def scan_archive(self, docx_path: Path) -> Optional[str]:
        try:
            with zipfile.ZipFile(docx_path, "r") as archive:
                members = frozenset(archive.namelist())
                if "word/comments.xml" in members:
                    self._parse_comments_xml(archive.read("word/comments.xml"))
                if "word/document.xml" not in members:
                    return "ooxml_missing_document_xml"
                doc_tree = ET.fromstring(archive.read("word/document.xml"))
                body = doc_tree.find(f"{{{OOXML_MAIN}}}body")
                self._walk_container(body if body is not None else doc_tree)
        except Exception as exc:
            return f"ooxml_read_failure:{exc}"
        return None

    @property
    def all_notes(self) -> List[AuthorNote]:
        return list(self._notes_index.values())

    def _parse_comments_xml(self, xml_bytes: bytes) -> None:
        root = ET.fromstring(xml_bytes)
        for node in root.findall(f".//{TAG_COMMENT}"):
            cid = node.attrib.get(ATTR_ID, "").strip()
            author = node.attrib.get(ATTR_AUTHOR, "").strip() or "reviewer"
            body = collapse_spaces("".join(el.text or "" for el in node.findall(f".//{TAG_T}")))
            if cid and body:
                self._notes_index[cid] = AuthorNote(note_id=cid, author=author, body=body)

    def _walk_container(self, container: ET.Element) -> None:
        for child in container:
            if child.tag == TAG_P:
                self._consume_paragraph(child, inside_table=False)
            elif child.tag == TAG_TBL:
                self._consume_table(child)

    def _consume_table(self, tbl_el: ET.Element) -> None:
        matrix: List[List[str]] = []
        for tr in tbl_el.findall(TAG_TR):
            row_vals: List[str] = []
            for tc in tr.findall(TAG_TC):
                cell_texts = [
                    self._consume_paragraph(p_el, inside_table=True)
                    for p_el in tc.findall(TAG_P)
                ]
                row_vals.append(collapse_spaces(" ".join(t for t in cell_texts if t)))
            if any(row_vals):
                matrix.append(row_vals)
        if matrix:
            self.tables.append(matrix)

    def _is_yellow_run(self, run_el: ET.Element) -> bool:
        rpr = run_el.find(TAG_RPR)
        if rpr is None:
            return False
        hl_el = rpr.find(TAG_HL)
        if hl_el is not None and hl_el.attrib.get(ATTR_VAL, "").lower() in HIGHLIGHT_COLOR_TOKENS:
            return True
        shd_el = rpr.find(TAG_SHD)
        if shd_el is not None and shd_el.attrib.get(ATTR_FILL, "").upper() in SHADING_HEX_TOKENS:
            return True
        return False

    def _collect_note_ids(self, p_el: ET.Element) -> Tuple[AuthorNote, ...]:
        seen: List[str] = []
        for marker in (*p_el.findall(f".//{TAG_C_START}"), *p_el.findall(f".//{TAG_C_REF}")):
            nid = marker.attrib.get(ATTR_ID, "").strip()
            if nid and nid not in seen:
                seen.append(nid)
        return tuple(self._notes_index[k] for k in seen if k in self._notes_index)

    def _detect_heading_update(self, p_el: ET.Element, full_text: str) -> None:
        if not full_text or len(full_text) > 64:
            return
        ppr = p_el.find(TAG_PPR)
        style_el = ppr.find(TAG_PSTYLE) if ppr is not None else None
        style_name = style_el.attrib.get(ATTR_VAL, "") if style_el is not None else ""
        if "heading" in style_name.lower() or "标题" in style_name or HEADING_NUMBER_PATTERN.match(full_text):
            self._active_heading = full_text

    def _consume_paragraph(self, p_el: ET.Element, inside_table: bool) -> str:
        self._seq += 1
        pid = f"P{self._seq:03d}"
        chunks: List[str] = []
        spans: List[str] = []
        buffer: List[str] = []

        for run_el in p_el.findall(f".//{TAG_R}"):
            piece = "".join(t.text or "" for t in run_el.findall(f".//{TAG_T}"))
            if piece:
                chunks.append(piece)
            if piece and self._is_yellow_run(run_el):
                buffer.append(piece)
            elif buffer:
                merged = collapse_spaces("".join(buffer))
                if merged:
                    spans.append(merged)
                buffer.clear()

        if buffer:
            merged = collapse_spaces("".join(buffer))
            if merged:
                spans.append(merged)

        full_text = collapse_spaces("".join(chunks))
        self._detect_heading_update(p_el, full_text)
        linked = self._collect_note_ids(p_el)

        if full_text:
            self.paragraphs.append(
                ManuscriptParagraph(
                    para_id=pid,
                    section_title=self._active_heading,
                    text=full_text,
                    inside_table=inside_table,
                    linked_notes=linked,
                )
            )
            for span in spans:
                self.highlights.append(
                    HighlightToken(
                        para_id=pid,
                        section_title=self._active_heading,
                        span_text=span,
                        para_text=full_text,
                        linked_notes=linked,
                    )
                )
        return full_text


class ManuscriptContextReader:
    """Reads Harbor/Wenyon case configurations, extracts manuscript structure, and consolidates grouped candidates."""

    def read_case(self, source_target: Path) -> EditorialPacket:
        input_dir, cfg, config_base, diags = self._discover_config(source_target)
        case_id = str(cfg.get("case_id") or cfg.get("id") or (input_dir.name if input_dir.name else "unnamed_case")).strip()
        contract = cfg.get("output_contract") if isinstance(cfg.get("output_contract"), dict) else {}
        instructions = self._assemble_instructions(input_dir, config_base, cfg)

        docx_paths, text_paths, note_paths = self._discover_materials(input_dir, config_base, cfg)
        notes = self._load_external_notes(note_paths)

        paragraphs: List[ManuscriptParagraph] = []
        tables: List[List[List[str]]] = []
        highlights: List[HighlightToken] = []
        source_files: List[str] = []

        if docx_paths:
            for dpath in docx_paths:
                source_files.append(self._rel_label(dpath, input_dir))
                scanner = XmlHighlightScanner()
                err = scanner.scan_archive(dpath)
                if err:
                    diags.append(f"{dpath.name}:{err}")
                paragraphs.extend(scanner.paragraphs)
                tables.extend(scanner.tables)
                notes.extend(scanner.all_notes)
                highlights.extend(scanner.highlights)
        else:
            for tpath in text_paths:
                source_files.append(self._rel_label(tpath, input_dir))
                ps, hs, err = self._parse_text_or_pdf(tpath, start_index=len(paragraphs) + 1)
                if err:
                    diags.append(f"{tpath.name}:{err}")
                paragraphs.extend(ps)
                highlights.extend(hs)

        groups_raw = [g for g in (cfg.get("candidate_groups") or []) if isinstance(g, dict)]
        candidates = self._build_candidates(
            case_id=case_id,
            highlights=highlights,
            paragraphs=paragraphs,
            groups=groups_raw,
            explicit_items=cfg.get("candidates") if isinstance(cfg.get("candidates"), list) else [],
        )

        policy_corpus = " ".join([instructions, *(n.body for n in notes), *(p.text for p in paragraphs[:5])])
        read_only = not bool(READONLY_ALLOW_REWRITE_PATTERN.search(policy_corpus))
        full_blob = " ".join(p.text for p in paragraphs)
        dois = sorted({m.group(1).rstrip(".,;)").lower() for m in DOI_PATTERN.finditer(full_blob)})

        return EditorialPacket(
            case_id=case_id,
            input_root=str(input_dir),
            source_files=source_files,
            output_contract=contract,
            read_only_enforced=read_only,
            task_instructions=instructions,
            paragraphs=paragraphs,
            tables=tables,
            notes=notes,
            candidates=candidates,
            candidate_groups_raw=groups_raw,
            observed_dois=dois,
            diagnostics=diags,
        )

    @staticmethod
    def _rel_label(path: Path, root: Path) -> str:
        try:
            return path.resolve().relative_to(root.resolve()).as_posix()
        except ValueError:
            return path.name

    def _discover_config(self, target: Path) -> Tuple[Path, Dict[str, Any], Path, List[str]]:
        diags: List[str] = []
        merged: Dict[str, Any] = {}
        root_dir = target.parent if target.is_file() else target
        config_base = root_dir

        candidates: List[Path] = []
        if target.is_file() and target.suffix.lower() == ".json":
            candidates.append(target)
        for fname in ("case.json", "input.json"):
            fp = root_dir / fname
            if fp.is_file() and fp not in candidates:
                candidates.append(fp)
        if not candidates and root_dir.is_dir():
            nested = sorted(root_dir.rglob("input.json"))
            if nested:
                candidates.append(nested[0])

        if not root_dir.exists():
            diags.append(f"missing_input_root:{root_dir.name}")
        elif not candidates:
            diags.append("no_case_or_input_json")

        for jf in candidates:
            obj, err = load_json_tolerant(jf)
            if err:
                diags.append(f"{jf.name}:{err}")
            if isinstance(obj, dict):
                merged.update(obj)
                if "material" in obj:
                    config_base = jf.parent
        return root_dir, merged, config_base, diags

    def _assemble_instructions(self, root_dir: Path, config_base: Path, cfg: Dict[str, Any]) -> str:
        segments: List[str] = []
        if root_dir.is_dir():
            for name in ("task.md", "prompt.md", "instructions.md"):
                fp = root_dir / name
                if fp.is_file():
                    content = fp.read_text(encoding="utf-8-sig", errors="replace").strip()
                    if content:
                        segments.append(content)
        for key in ("common_task", "common_output"):
            rel = cfg.get(key)
            if isinstance(rel, str) and rel.strip():
                fp = (config_base / rel).resolve()
                if fp.is_file():
                    segments.append(fp.read_text(encoding="utf-8-sig", errors="replace").strip())
        inline_inst = cfg.get("instruction") or cfg.get("task_instruction")
        if isinstance(inline_inst, str) and inline_inst.strip():
            segments.append(inline_inst.strip())
        return "\n\n".join(s for s in segments if s)

    def _discover_materials(
        self, root_dir: Path, config_base: Path, cfg: Dict[str, Any]
    ) -> Tuple[List[Path], List[Path], List[Path]]:
        docx_list: List[Path] = []
        text_list: List[Path] = []
        note_list: List[Path] = []

        mat_cfg = cfg.get("material")
        if isinstance(mat_cfg, dict) and isinstance(mat_cfg.get("path"), str):
            resolved = (config_base / mat_cfg["path"]).resolve()
            if resolved.is_file():
                (docx_list if resolved.suffix.lower() == ".docx" else text_list).append(resolved)

        if not root_dir.is_dir():
            return docx_list, text_list, note_list

        for fp in sorted(root_dir.rglob("*")):
            if not fp.is_file():
                continue
            low_name = fp.name.lower()
            if low_name in CONFIG_FILENAMES:
                continue
            ext = fp.suffix.lower()
            if ext == ".docx":
                if fp.resolve() not in {p.resolve() for p in docx_list}:
                    docx_list.append(fp)
            elif ext in {".md", ".txt", ".tex", ".pdf"}:
                if "task-instruction" in low_name or "output-requirements" in low_name or "expected_schema" in low_name:
                    continue
                if fp.resolve() not in {p.resolve() for p in text_list}:
                    text_list.append(fp)
            elif ext == ".json" and ("comment" in low_name or "note" in low_name):
                note_list.append(fp)
        return docx_list, text_list, note_list

    def _load_external_notes(self, note_paths: Sequence[Path]) -> List[AuthorNote]:
        collected: List[AuthorNote] = []
        for np in note_paths:
            payload, err = load_json_tolerant(np)
            if err or not isinstance(payload, dict):
                continue
            raw_list = payload.get("comments") or payload.get("notes") or []
            if not isinstance(raw_list, list):
                continue
            for idx, item in enumerate(raw_list, start=1):
                if isinstance(item, dict):
                    body = collapse_spaces(str(item.get("text") or item.get("body") or ""))
                    if body:
                        collected.append(
                            AuthorNote(
                                note_id=str(item.get("id") or idx),
                                author=str(item.get("author") or item.get("role") or "editor"),
                                body=body,
                            )
                        )
        return collected

    def _parse_text_or_pdf(
        self, file_path: Path, start_index: int
    ) -> Tuple[List[ManuscriptParagraph], List[HighlightToken], Optional[str]]:
        ext = file_path.suffix.lower()
        chunks: List[Tuple[str, str]] = []
        err_note: Optional[str] = None

        if ext == ".pdf":
            chunks, err_note = self._extract_pdf_blocks(file_path)
        else:
            raw = file_path.read_text(encoding="utf-8-sig", errors="replace")
            section = "正文"
            for block in re.split(r"\r?\n\s*\r?\n", raw):
                lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
                if not lines:
                    continue
                if lines[0].startswith("#"):
                    section = lines[0].lstrip("#").strip()[:48] or section
                cleaned = collapse_spaces(block)
                if len(cleaned) >= 4:
                    chunks.append((section, cleaned))

        paras: List[ManuscriptParagraph] = []
        tokens: List[HighlightToken] = []
        for offset, (sec, txt) in enumerate(chunks):
            pid = f"P{start_index + offset:03d}"
            found_spans: List[str] = []
            for rx in INLINE_HIGHLIGHT_PATTERNS:
                for match in rx.finditer(txt):
                    span = collapse_spaces(match.group(1))
                    if span:
                        found_spans.append(span)
            plain_txt = txt
            for rx in INLINE_HIGHLIGHT_PATTERNS:
                plain_txt = rx.sub(r"\1", plain_txt)
            plain_txt = collapse_spaces(plain_txt)
            paras.append(ManuscriptParagraph(para_id=pid, section_title=sec, text=plain_txt))
            for span in found_spans:
                tokens.append(
                    HighlightToken(
                        para_id=pid,
                        section_title=sec,
                        span_text=span,
                        para_text=plain_txt,
                    )
                )
        return paras, tokens, err_note

    @staticmethod
    def _extract_pdf_blocks(pdf_path: Path) -> Tuple[List[Tuple[str, str]], Optional[str]]:
        blocks: List[Tuple[str, str]] = []
        if _pymupdf is not None:
            try:
                doc = _pymupdf.open(str(pdf_path))
                for page_idx in range(min(len(doc), 30)):
                    text = doc.load_page(page_idx).get_text("text") or ""
                    for seg in re.split(r"\n\s*\n", text):
                        cleaned = collapse_spaces(seg)
                        if len(cleaned) >= 6:
                            blocks.append((f"p.{page_idx + 1}", cleaned))
                doc.close()
                return blocks, None
            except Exception as exc:
                return [], f"pymupdf_error:{exc}"
        if _PypdfReader is not None:
            try:
                reader = _PypdfReader(str(pdf_path))
                for page_idx, page in enumerate(reader.pages[:30]):
                    text = page.extract_text() or ""
                    for seg in re.split(r"\n\s*\n", text):
                        cleaned = collapse_spaces(seg)
                        if len(cleaned) >= 6:
                            blocks.append((f"p.{page_idx + 1}", cleaned))
                return blocks, None
            except Exception as exc:
                return [], f"pypdf_error:{exc}"
        return [], "pdf_backend_unavailable"

    def _derive_id_prefix(self, case_id: str, groups: Sequence[Dict[str, Any]]) -> str:
        if re.match(r"^(?:C0\d|P0\d)$", case_id):
            return case_id
        for grp in groups:
            gid = str(grp.get("id") or "").strip()
            m = re.match(r"^([A-Za-z0-9]+)-\d+$", gid)
            if m:
                return m.group(1)
        return "CAND"

    @staticmethod
    def _neighbor_pair(paragraphs: Sequence[ManuscriptParagraph], index: Optional[int]) -> Tuple[str, str]:
        if index is None:
            return "", ""
        prev_txt = f"[{paragraphs[index - 1].para_id}] {paragraphs[index - 1].text[:260]}" if index > 0 else ""
        next_txt = f"[{paragraphs[index + 1].para_id}] {paragraphs[index + 1].text[:260]}" if index + 1 < len(paragraphs) else ""
        return prev_txt, next_txt

    def _build_candidates(
        self,
        case_id: str,
        highlights: Sequence[HighlightToken],
        paragraphs: Sequence[ManuscriptParagraph],
        groups: Sequence[Dict[str, Any]],
        explicit_items: Sequence[Any],
    ) -> List[GroupedCandidate]:
        para_idx = {p.para_id: idx for idx, p in enumerate(paragraphs)}

        if explicit_items and not highlights:
            return self._from_explicit_list(case_id, explicit_items, paragraphs, para_idx)

        prefix = self._derive_id_prefix(case_id, groups)
        reserved_ids: Set[str] = {str(g.get("id") or "").strip() for g in groups if str(g.get("id") or "").strip()}
        assigned_ids: Set[str] = set(reserved_ids)
        counter = 1

        def next_cid(tok: HighlightToken) -> str:
            nonlocal counter
            for source_txt in (*(n.body for n in tok.linked_notes), tok.span_text):
                found = EXPLICIT_CID_PATTERN.search(source_txt)
                if found and found.group(1) not in assigned_ids:
                    assigned_ids.add(found.group(1))
                    return found.group(1)
            while True:
                proposal = f"{prefix}-{counter}"
                counter += 1
                if proposal not in assigned_ids:
                    assigned_ids.add(proposal)
                    return proposal

        def match_group(tok: HighlightToken) -> Optional[Dict[str, Any]]:
            for grp in groups:
                anchor = str(grp.get("paragraph_anchor") or "").strip()
                members = [str(m).strip() for m in (grp.get("members") or []) if str(m).strip()]
                if anchor and anchor not in tok.para_text:
                    continue
                if members and any((m in tok.span_text or tok.span_text in m) for m in members):
                    return grp
            return None

        consumed: Set[int] = set()
        results: List[GroupedCandidate] = []

        for idx, tok in enumerate(highlights):
            if idx in consumed:
                continue
            matched_grp = match_group(tok)
            prev_ex, next_ex = self._neighbor_pair(paragraphs, para_idx.get(tok.para_id))
            if matched_grp is not None:
                gid = str(matched_grp.get("id") or "").strip() or next_cid(tok)
                spans: List[str] = [tok.span_text]
                for later in range(idx + 1, len(highlights)):
                    if later not in consumed and match_group(highlights[later]) is matched_grp:
                        spans.append(highlights[later].span_text)
                        consumed.add(later)
                unique_spans = tuple(dict.fromkeys(spans))
                rule_note = collapse_spaces(
                    str(matched_grp.get("reference_boundary") or matched_grp.get("scope") or "")
                )
                results.append(
                    GroupedCandidate(
                        candidate_id=gid,
                        para_id=tok.para_id,
                        section_title=tok.section_title,
                        highlighted_span=" / ".join(unique_spans),
                        para_text=tok.para_text,
                        prev_excerpt=prev_ex,
                        next_excerpt=next_ex,
                        is_ordinal_group=True,
                        member_spans=unique_spans,
                        group_rule=rule_note,
                        linked_notes=tok.linked_notes,
                    )
                )
            else:
                cid = next_cid(tok)
                results.append(
                    GroupedCandidate(
                        candidate_id=cid,
                        para_id=tok.para_id,
                        section_title=tok.section_title,
                        highlighted_span=tok.span_text,
                        para_text=tok.para_text,
                        prev_excerpt=prev_ex,
                        next_excerpt=next_ex,
                        is_ordinal_group=False,
                        member_spans=(),
                        group_rule="",
                        linked_notes=tok.linked_notes,
                    )
                )
        return results

    def _from_explicit_list(
        self,
        case_id: str,
        items: Sequence[Any],
        paragraphs: Sequence[ManuscriptParagraph],
        para_idx: Dict[str, int],
    ) -> List[GroupedCandidate]:
        out: List[GroupedCandidate] = []
        for idx, raw in enumerate(items, start=1):
            if not isinstance(raw, dict):
                continue
            cid = str(raw.get("candidate_id") or raw.get("id") or f"{case_id}-{idx}").strip()
            span = collapse_spaces(str(raw.get("span") or raw.get("highlighted_span") or raw.get("text") or ""))
            host = next((p for p in paragraphs if span and span in p.text), None)
            pid = host.para_id if host else f"P{idx:03d}"
            ptxt = host.text if host else collapse_spaces(str(raw.get("paragraph") or raw.get("context") or span))
            prev_ex, next_ex = self._neighbor_pair(paragraphs, para_idx.get(pid))
            out.append(
                GroupedCandidate(
                    candidate_id=cid,
                    para_id=pid,
                    section_title=host.section_title if host else "正文",
                    highlighted_span=span or ptxt[:80],
                    para_text=ptxt,
                    prev_excerpt=prev_ex,
                    next_excerpt=next_ex,
                    linked_notes=host.linked_notes if host else (),
                )
            )
        return out
