"""Event-driven OOXML streaming parser, Markdown/text reader, and guarded PDF loader."""

from __future__ import annotations

import hashlib
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Tuple

try:
    import fitz as _fitz_mod  # type: ignore[import-not-found]
    try:
        _fitz_mod.TOOLS.mupdf_display_errors(False)
    except Exception:
        pass
except ImportError:
    _fitz_mod = None

try:
    from pypdf import PdfReader as _pypdf_reader_cls  # type: ignore[import-not-found]
except ImportError:
    _pypdf_reader_cls = None


WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_LEN = len(WORD_NS) + 2  # len("{WORD_NS}")

YELLOW_HIGHLIGHT_VALUES = frozenset({
    "yellow",
    "lightyellow",
    "darkyellow",
})
YELLOW_SHADING_FILLS = frozenset({
    "FFFF00",
    "FFF2CC",
    "FFFF99",
    "FFEB9C",
    "FFE699",
    "FFF59D",
    "FEF2CB",
    "FFFACD",
})

SECTION_HEADING_RE = re.compile(
    r"^(?:[一二三四五六七八九十]+、|第[一二三四五六七八九十]+[章节部分]|\d+(?:\.\d+){0,2}[\.、\s])"
)
MARKDOWN_SPAN_RES: Tuple[re.Pattern[str], ...] = (
    re.compile(r"==((?:(?!==)[^\r\n]){1,260})=="),
    re.compile(r"【高亮[:：]?([^】\r\n]{1,260})】"),
)
MARKDOWN_HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.+)$")


class CommentEntry(NamedTuple):
    comment_id: str
    author: str
    date: str
    text: str


class ParagraphRecord(NamedTuple):
    paragraph_id: str
    section: str
    text: str
    in_table: bool
    comment_ids: Tuple[str, ...]


class HighlightOccurrence(NamedTuple):
    paragraph_id: str
    section: str
    span_text: str
    paragraph_text: str
    in_table: bool
    comment_ids: Tuple[str, ...]


@dataclass
class DocumentStreamResult:
    paragraphs: List[ParagraphRecord] = field(default_factory=list)
    tables: List[List[List[str]]] = field(default_factory=list)
    comments: Dict[str, CommentEntry] = field(default_factory=dict)
    highlights: List[HighlightOccurrence] = field(default_factory=list)
    diagnostics: List[str] = field(default_factory=list)


def normalize_whitespace(text: str) -> str:
    """Collapse Unicode spaces and tabs into single ASCII spaces."""
    cleaned = (text or "").replace("\u00a0", " ").replace("\u3000", " ")
    return " ".join(cleaned.split())


def compute_file_sha256(path: Path) -> str:
    """Return lowercase hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(65536)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def _local_name(tag: str) -> str:
    if tag.startswith("{") and len(tag) > NS_LEN and tag[1 : NS_LEN - 1] == WORD_NS:
        return tag[NS_LEN:]
    idx = tag.rfind("}")
    return tag[idx + 1 :] if idx >= 0 else tag


def _w_attr(elem: ET.Element, name: str) -> str:
    return elem.attrib.get(f"{{{WORD_NS}}}{name}", "").strip()


@dataclass
class _ParagraphFrame:
    in_table: bool
    style_val: str = ""
    text_pieces: List[str] = field(default_factory=list)
    active_hl_pieces: List[str] = field(default_factory=list)
    active_hl_cids: List[str] = field(default_factory=list)
    closed_highlights: List[Tuple[str, Tuple[str, ...]]] = field(default_factory=list)
    comment_ids: List[str] = field(default_factory=list)
    in_run: bool = False
    run_yellow: bool = False
    run_chars: List[str] = field(default_factory=list)
    run_cids: List[str] = field(default_factory=list)

    def link_comment(self, cid: str) -> None:
        if cid and cid not in self.comment_ids:
            self.comment_ids.append(cid)

    def flush_highlight(self) -> None:
        if not self.active_hl_pieces:
            return
        merged = normalize_whitespace("".join(self.active_hl_pieces))
        if merged:
            ordered_cids = tuple(dict.fromkeys(self.active_hl_cids))
            self.closed_highlights.append((merged, ordered_cids))
        self.active_hl_pieces.clear()
        self.active_hl_cids.clear()


class _OoxmlEventMachine:
    """Streaming state machine driven by xml.etree.ElementTree.iterparse.

    Handles exact document order across paragraphs, nested tables, <w:sdt> content
    controls, cross-paragraph <w:commentRangeStart>/<w:commentRangeEnd>, fractured
    yellow <w:highlight>/<w:shd> runs bridged by empty runs, and <w:del> exclusion.
    """

    def __init__(self, comments: Dict[str, CommentEntry], start_para_seq: int = 1) -> None:
        self.comments = comments
        self.para_seq = start_para_seq - 1
        self.current_section = "正文"
        self.del_depth = 0
        self.open_comment_ranges: List[str] = []
        self.para_stack: List[_ParagraphFrame] = []
        self.table_stack: List[List[List[str]]] = []
        self.row_stack: List[List[str]] = []
        self.cell_stack: List[List[str]] = []
        self.paragraphs: List[ParagraphRecord] = []
        self.tables: List[List[List[str]]] = []
        self.highlights: List[HighlightOccurrence] = []

        self._on_start: Dict[str, Callable[[ET.Element], None]] = {
            "del": self._start_del,
            "tbl": self._start_tbl,
            "tr": self._start_tr,
            "tc": self._start_tc,
            "p": self._start_p,
            "pStyle": self._start_pstyle,
            "r": self._start_r,
            "highlight": self._start_highlight,
            "shd": self._start_shd,
            "commentRangeStart": self._start_comment_range,
            "commentRangeEnd": self._end_comment_range,
            "commentReference": self._ref_comment,
        }
        self._on_end: Dict[str, Callable[[ET.Element], None]] = {
            "del": self._end_del,
            "t": self._end_t,
            "tab": self._end_tab,
            "br": self._end_break,
            "cr": self._end_break,
            "r": self._end_r,
            "p": self._end_p,
            "tc": self._end_tc,
            "tr": self._end_tr,
            "tbl": self._end_tbl,
        }

    def feed_xml_bytes(self, xml_bytes: bytes) -> None:
        stream = ET.iterparse(io.BytesIO(xml_bytes), events=("start", "end"))
        for event, elem in stream:
            lname = _local_name(elem.tag)
            if event == "start":
                fn = self._on_start.get(lname)
                if fn is not None:
                    fn(elem)
            else:
                fn = self._on_end.get(lname)
                if fn is not None:
                    fn(elem)
                if lname in {"p", "tbl", "comment"}:
                    elem.clear()

    def _start_del(self, _el: ET.Element) -> None:
        self.del_depth += 1

    def _end_del(self, _el: ET.Element) -> None:
        if self.del_depth > 0:
            self.del_depth -= 1

    def _start_tbl(self, _el: ET.Element) -> None:
        if self.del_depth == 0:
            self.table_stack.append([])

    def _end_tbl(self, _el: ET.Element) -> None:
        if self.del_depth == 0 and self.table_stack:
            rows = self.table_stack.pop()
            if rows:
                self.tables.append(rows)

    def _start_tr(self, _el: ET.Element) -> None:
        if self.del_depth == 0 and self.table_stack:
            self.row_stack.append([])

    def _end_tr(self, _el: ET.Element) -> None:
        if self.del_depth == 0 and self.row_stack:
            row = self.row_stack.pop()
            if self.table_stack and any(cell for cell in row):
                self.table_stack[-1].append(row)

    def _start_tc(self, _el: ET.Element) -> None:
        if self.del_depth == 0 and self.row_stack:
            self.cell_stack.append([])

    def _end_tc(self, _el: ET.Element) -> None:
        if self.del_depth == 0 and self.cell_stack:
            parts = self.cell_stack.pop()
            if self.row_stack:
                self.row_stack[-1].append(normalize_whitespace(" ".join(p for p in parts if p)))

    def _start_p(self, _el: ET.Element) -> None:
        if self.del_depth > 0:
            return
        frame = _ParagraphFrame(in_table=bool(self.cell_stack))
        for cid in self.open_comment_ranges:
            frame.link_comment(cid)
        self.para_stack.append(frame)

    def _start_pstyle(self, el: ET.Element) -> None:
        if self.del_depth == 0 and self.para_stack:
            self.para_stack[-1].style_val = _w_attr(el, "val")

    def _start_r(self, _el: ET.Element) -> None:
        if self.del_depth == 0 and self.para_stack:
            top = self.para_stack[-1]
            top.in_run = True
            top.run_yellow = False
            top.run_chars.clear()
            top.run_cids = list(self.open_comment_ranges)

    def _start_highlight(self, el: ET.Element) -> None:
        if self.del_depth == 0 and self.para_stack and self.para_stack[-1].in_run:
            if _w_attr(el, "val").lower() in YELLOW_HIGHLIGHT_VALUES:
                self.para_stack[-1].run_yellow = True

    def _start_shd(self, el: ET.Element) -> None:
        if self.del_depth == 0 and self.para_stack and self.para_stack[-1].in_run:
            if _w_attr(el, "fill").upper() in YELLOW_SHADING_FILLS:
                self.para_stack[-1].run_yellow = True

    def _start_comment_range(self, el: ET.Element) -> None:
        cid = _w_attr(el, "id")
        if not cid:
            return
        if cid not in self.open_comment_ranges:
            self.open_comment_ranges.append(cid)
        if self.para_stack:
            top = self.para_stack[-1]
            top.link_comment(cid)
            if top.active_hl_pieces:
                top.active_hl_cids.append(cid)

    def _end_comment_range(self, el: ET.Element) -> None:
        cid = _w_attr(el, "id")
        if not cid:
            return
        if self.para_stack:
            self.para_stack[-1].link_comment(cid)
        if cid in self.open_comment_ranges:
            self.open_comment_ranges.remove(cid)

    def _ref_comment(self, el: ET.Element) -> None:
        cid = _w_attr(el, "id")
        if not cid or not self.para_stack:
            return
        top = self.para_stack[-1]
        top.link_comment(cid)
        if top.in_run:
            top.run_cids.append(cid)
        if top.active_hl_pieces:
            top.active_hl_cids.append(cid)

    def _end_t(self, el: ET.Element) -> None:
        if self.del_depth == 0 and self.para_stack and self.para_stack[-1].in_run:
            if el.text:
                self.para_stack[-1].run_chars.append(el.text)

    def _end_tab(self, _el: ET.Element) -> None:
        if self.del_depth == 0 and self.para_stack and self.para_stack[-1].in_run:
            self.para_stack[-1].run_chars.append("\t")

    def _end_break(self, _el: ET.Element) -> None:
        if self.del_depth == 0 and self.para_stack and self.para_stack[-1].in_run:
            self.para_stack[-1].run_chars.append(" ")

    def _end_r(self, _el: ET.Element) -> None:
        if self.del_depth > 0 or not self.para_stack:
            return
        top = self.para_stack[-1]
        if not top.in_run:
            return
        piece = "".join(top.run_chars)
        is_yellow = top.run_yellow
        run_cids = list(top.run_cids)
        top.in_run = False
        top.run_yellow = False
        top.run_chars.clear()
        top.run_cids.clear()

        # Empty formatting/anchor runs do NOT split adjacent highlighted text runs.
        if not piece:
            if top.active_hl_pieces and run_cids:
                top.active_hl_cids.extend(run_cids)
            return

        top.text_pieces.append(piece)
        if is_yellow:
            top.active_hl_pieces.append(piece)
            top.active_hl_cids.extend(run_cids)
            top.active_hl_cids.extend(self.open_comment_ranges)
        else:
            top.flush_highlight()

    def _end_p(self, _el: ET.Element) -> None:
        if self.del_depth > 0 or not self.para_stack:
            return
        frame = self.para_stack.pop()
        frame.flush_highlight()
        full_text = normalize_whitespace("".join(frame.text_pieces))
        if not full_text:
            return

        if frame.in_table and self.cell_stack:
            self.cell_stack[-1].append(full_text)

        self._maybe_update_section(frame.style_val, full_text, frame.in_table)
        self.para_seq += 1
        pid = f"P{self.para_seq:03d}"
        valid_cids = tuple(cid for cid in frame.comment_ids if cid in self.comments)

        self.paragraphs.append(
            ParagraphRecord(
                paragraph_id=pid,
                section=self.current_section,
                text=full_text,
                in_table=frame.in_table,
                comment_ids=valid_cids,
            )
        )
        for span_text, span_cids in frame.closed_highlights:
            combined_cids = tuple(dict.fromkeys([*(c for c in span_cids if c in self.comments), *valid_cids]))
            self.highlights.append(
                HighlightOccurrence(
                    paragraph_id=pid,
                    section=self.current_section,
                    span_text=span_text,
                    paragraph_text=full_text,
                    in_table=frame.in_table,
                    comment_ids=combined_cids,
                )
            )

    def _maybe_update_section(self, style_val: str, text: str, in_table: bool) -> None:
        if in_table or len(text) > 72:
            return
        low = style_val.lower()
        if "heading" in low or "标题" in style_val or SECTION_HEADING_RE.match(text):
            self.current_section = text


def _parse_comments_stream(xml_bytes: bytes) -> Dict[str, CommentEntry]:
    entries: Dict[str, CommentEntry] = {}
    cid = ""
    author = ""
    date = ""
    chunks: List[str] = []
    inside = False

    for event, elem in ET.iterparse(io.BytesIO(xml_bytes), events=("start", "end")):
        lname = _local_name(elem.tag)
        if event == "start" and lname == "comment":
            inside = True
            cid = _w_attr(elem, "id")
            author = _w_attr(elem, "author") or "reviewer"
            date = _w_attr(elem, "date")
            chunks = []
        elif inside and event == "end":
            if lname == "t" and elem.text:
                chunks.append(elem.text)
            elif lname in {"br", "cr", "tab"}:
                chunks.append(" ")
            elif lname == "p" and chunks and not chunks[-1].endswith(" "):
                chunks.append(" ")
            elif lname == "comment":
                body = normalize_whitespace("".join(chunks))
                if cid and body:
                    entries[cid] = CommentEntry(comment_id=cid, author=author, date=date, text=body)
                inside = False
                elem.clear()
    return entries


def parse_docx_stream(docx_path: Path, start_para_seq: int = 1) -> DocumentStreamResult:
    """Parse OOXML .docx using stdlib zipfile and iterparse without loading DOM trees."""
    result = DocumentStreamResult()
    try:
        with zipfile.ZipFile(docx_path, "r") as zf:
            archive_names = set(zf.namelist())
            if "word/comments.xml" in archive_names:
                result.comments = _parse_comments_stream(zf.read("word/comments.xml"))
            if "word/document.xml" not in archive_names:
                result.diagnostics.append(f"missing_document_xml:{docx_path.name}")
                return result
            machine = _OoxmlEventMachine(result.comments, start_para_seq=start_para_seq)
            machine.feed_xml_bytes(zf.read("word/document.xml"))
            result.paragraphs = machine.paragraphs
            result.tables = machine.tables
            result.highlights = machine.highlights
    except (OSError, zipfile.BadZipFile, ET.ParseError) as exc:
        result.diagnostics.append(f"docx_stream_error:{docx_path.name}:{exc}")
    return result


def parse_text_document(path: Path, start_para_seq: int = 1) -> DocumentStreamResult:
    """Parse UTF-8 Markdown, plain text, or LaTeX manuscript with inline highlight spans."""
    result = DocumentStreamResult()
    try:
        raw_text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        result.diagnostics.append(f"text_read_error:{path.name}:{exc}")
        return result

    section = "正文"
    seq = start_para_seq - 1
    blocks = re.split(r"\r?\n\s*\r?\n", raw_text)
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        heading_match = MARKDOWN_HEADING_RE.match(lines[0])
        if heading_match:
            section = normalize_whitespace(heading_match.group(1))[:64] or section
            if len(lines) == 1:
                # Keep section headings as short structural paragraphs for accurate context
                seq += 1
                pid = f"P{seq:03d}"
                result.paragraphs.append(
                    ParagraphRecord(pid, section, section, False, ())
                )
                continue
            body_raw = "\n".join(lines[1:])
        else:
            body_raw = "\n".join(lines)

        spans: List[str] = []
        for rx in MARKDOWN_SPAN_RES:
            for match in rx.finditer(body_raw):
                extracted = normalize_whitespace(match.group(1))
                if extracted:
                    spans.append(extracted)

        clean_body = body_raw
        for rx in MARKDOWN_SPAN_RES:
            clean_body = rx.sub(r"\1", clean_body)
        clean_body = normalize_whitespace(clean_body)
        if len(clean_body) < 3:
            continue

        seq += 1
        pid = f"P{seq:03d}"
        result.paragraphs.append(
            ParagraphRecord(pid, section, clean_body, False, ())
        )
        for sp in spans:
            result.highlights.append(
                HighlightOccurrence(pid, section, sp, clean_body, False, ())
            )
    return result


def parse_pdf_document(path: Path, start_para_seq: int = 1) -> DocumentStreamResult:
    """Parse PDF manuscript using optional guarded backends (PyMuPDF or pypdf)."""
    result = DocumentStreamResult()
    page_blocks: List[Tuple[str, str]] = []

    if _fitz_mod is not None:
        try:
            doc = _fitz_mod.open(str(path))
            try:
                for page_idx in range(min(len(doc), 40)):
                    page_text = doc.load_page(page_idx).get_text("text") or ""
                    for seg in re.split(r"\r?\n\s*\r?\n", page_text):
                        cleaned = normalize_whitespace(seg)
                        if len(cleaned) >= 6:
                            page_blocks.append((f"p.{page_idx + 1}", cleaned))
            finally:
                doc.close()
        except Exception as exc:
            result.diagnostics.append(f"pymupdf_read_error:{path.name}:{exc}")
            return result
    elif _pypdf_reader_cls is not None:
        try:
            reader = _pypdf_reader_cls(str(path))
            for page_idx, page in enumerate(reader.pages[:40]):
                page_text = page.extract_text() or ""
                for seg in re.split(r"\r?\n\s*\r?\n", page_text):
                    cleaned = normalize_whitespace(seg)
                    if len(cleaned) >= 6:
                        page_blocks.append((f"p.{page_idx + 1}", cleaned))
        except Exception as exc:
            result.diagnostics.append(f"pypdf_read_error:{path.name}:{exc}")
            return result
    else:
        result.diagnostics.append(f"pdf_backend_unavailable:{path.name}")
        return result

    seq = start_para_seq - 1
    for sec, text in page_blocks:
        seq += 1
        pid = f"P{seq:03d}"
        result.paragraphs.append(ParagraphRecord(pid, sec, text, False, ()))
        for rx in MARKDOWN_SPAN_RES:
            for match in rx.finditer(text):
                sp = normalize_whitespace(match.group(1))
                if sp:
                    result.highlights.append(HighlightOccurrence(pid, sec, sp, text, False, ()))
    return result


_DISPATCH_BY_EXT: Dict[str, Callable[[Path, int], DocumentStreamResult]] = {
    ".docx": parse_docx_stream,
    ".md": parse_text_document,
    ".txt": parse_text_document,
    ".tex": parse_text_document,
    ".pdf": parse_pdf_document,
}


def load_manuscript_document(path: Path, start_para_seq: int = 1) -> DocumentStreamResult:
    """Dispatch manuscript parsing based on lowercase file suffix."""
    loader = _DISPATCH_BY_EXT.get(path.suffix.lower())
    if loader is None:
        return DocumentStreamResult(diagnostics=[f"unsupported_format:{path.name}"])
    return loader(path, start_para_seq)
