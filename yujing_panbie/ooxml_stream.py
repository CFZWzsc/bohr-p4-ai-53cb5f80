"""Lossless multi-format manuscript & OOXML stream parser with guarded optional imports."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

try:
    import docx as _opt_docx  # type: ignore[import-not-found]
except ImportError:
    _opt_docx = None

try:
    import fitz as _opt_fitz  # type: ignore[import-not-found]
except ImportError:
    _opt_fitz = None

try:
    from pypdf import PdfReader as _opt_pypdf  # type: ignore[import-not-found]
except ImportError:
    _opt_pypdf = None

try:
    import lxml.etree as _opt_lxml  # type: ignore[import-not-found]
except ImportError:
    _opt_lxml = None

try:
    import openpyxl as _opt_openpyxl  # type: ignore[import-not-found]
except ImportError:
    _opt_openpyxl = None

WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{WORD_NS}}}"

YELLOW_HL_VALS = frozenset({"yellow", "lightyellow", "darkyellow"})
BRIGHT_YELLOW_SHD = frozenset({"FFFF00", "FFFF99"})

MARKUP_SPAN_RE = re.compile(r"==((?:(?!==)[^\r\n]){2,260})==|【高亮[:：]?([^】\r\n]{2,260})】")
SECTION_LEAD_RE = re.compile(r"^(?:[一二三四五六七八九十百]+[、.．]|[（(][一二三四五六七八九十]+[）)]|\d+(?:\.\d+){0,2}[、.\s])")


class CommentItem(NamedTuple):
    cid: str
    who: str
    content: str


class ParaBlock(NamedTuple):
    pid: str
    heading: str
    text: str
    in_table: bool
    comment_ids: Tuple[str, ...]


class RawSpan(NamedTuple):
    pid: str
    heading: str
    span: str
    para_text: str
    in_table: bool
    kind: str  # "highlight" | "bright_shd" | "inline_markup"
    comment_ids: Tuple[str, ...]


class DocumentPayload(NamedTuple):
    rel_name: str
    sha256: str
    paragraphs: Tuple[ParaBlock, ...]
    tables: Tuple[Tuple[Tuple[str, ...], ...], ...]
    comments: Tuple[CommentItem, ...]
    spans: Tuple[RawSpan, ...]
    warnings: Tuple[str, ...]


def squash_ws(text: str) -> str:
    return " ".join((text or "").replace("\u00a0", " ").replace("\u3000", " ").split())


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_xml_bytes(raw: bytes) -> ET.Element:
    return ET.fromstring(raw)


def _read_comments_map(zf: zipfile.ZipFile) -> Dict[str, CommentItem]:
    if "word/comments.xml" not in zf.namelist():
        return {}
    root = _parse_xml_bytes(zf.read("word/comments.xml"))
    items: Dict[str, CommentItem] = {}
    for el in root.findall(f".//{W}comment"):
        cid = el.attrib.get(f"{W}id", "").strip()
        who = el.attrib.get(f"{W}author", "").strip() or "审校批注"
        body = squash_ws("".join(t.text or "" for t in el.findall(f".//{W}t")))
        if cid and body:
            items[cid] = CommentItem(cid=cid, who=who, content=body)
    return items


def _classify_run_highlight(run_el: ET.Element, in_table: bool) -> Optional[str]:
    rpr = run_el.find(f"{W}rPr")
    if rpr is None:
        return None
    hl = rpr.find(f"{W}highlight")
    if hl is not None and hl.attrib.get(f"{W}val", "").lower() in YELLOW_HL_VALS:
        return "highlight"
    if not in_table:
        shd = rpr.find(f"{W}shd")
        if shd is not None and shd.attrib.get(f"{W}fill", "").upper() in BRIGHT_YELLOW_SHD:
            return "bright_shd"
    return None


def _run_visible_text(run_el: ET.Element) -> str:
    parts: List[str] = []
    for child in run_el:
        tag = child.tag
        if tag == f"{W}t" and child.text:
            parts.append(child.text)
        elif tag in (f"{W}tab", f"{W}br", f"{W}cr"):
            parts.append(" ")
    return "".join(parts)


def _iter_inline_events(node: ET.Element) -> Iterable[Tuple[str, ET.Element]]:
    """Yield inline events in exact document order while skipping deleted tracked changes (<w:del>)."""
    for child in node:
        tag = child.tag
        if tag == f"{W}del":
            continue
        if tag == f"{W}r":
            yield ("run", child)
        elif tag == f"{W}commentRangeStart":
            yield ("c_start", child)
        elif tag == f"{W}commentRangeEnd":
            yield ("c_end", child)
        elif tag in (f"{W}hyperlink", f"{W}ins", f"{W}smartTag", f"{W}sdt", f"{W}sdtContent", f"{W}fldSimple"):
            yield from _iter_inline_events(child)


def _extract_paragraph_stream(
    p_el: ET.Element,
    pid: str,
    heading: str,
    in_table: bool,
) -> Tuple[ParaBlock, List[RawSpan], Optional[str]]:
    """Parse one <w:p> keeping yellow highlights intact across empty/commentReference runs."""
    all_text_parts: List[str] = []
    para_cids: List[str] = []
    active_cids: List[str] = []

    buf_text: List[str] = []
    buf_kind: Optional[str] = None
    buf_cids: List[str] = []
    emitted: List[Tuple[str, str, Tuple[str, ...]]] = []

    def _flush() -> None:
        nonlocal buf_kind
        if not buf_text:
            buf_kind = None
            buf_cids.clear()
            return
        merged = squash_ws("".join(buf_text))
        if merged:
            emitted.append((merged, buf_kind or "highlight", tuple(dict.fromkeys(buf_cids))))
        buf_text.clear()
        buf_cids.clear()
        buf_kind = None

    for ev_type, elem in _iter_inline_events(p_el):
        if ev_type == "c_start":
            cid = elem.attrib.get(f"{W}id", "").strip()
            if cid:
                if cid not in active_cids:
                    active_cids.append(cid)
                if cid not in para_cids:
                    para_cids.append(cid)
                if buf_text and cid not in buf_cids:
                    buf_cids.append(cid)
            continue

        if ev_type == "c_end":
            cid = elem.attrib.get(f"{W}id", "").strip()
            if cid in active_cids:
                active_cids.remove(cid)
            continue

        # Run element: collect embedded commentReference IDs first
        ref_ids = [
            ref.attrib.get(f"{W}id", "").strip()
            for ref in elem.findall(f"{W}commentReference")
            if ref.attrib.get(f"{W}id", "").strip()
        ]
        for rid in ref_ids:
            if rid not in para_cids:
                para_cids.append(rid)

        piece = _run_visible_text(elem)
        if not piece:
            # Empty/marker run (such as commentReference) NEVER breaks an active highlight span!
            if ref_ids:
                if buf_text:
                    buf_cids.extend(ref_ids)
                elif emitted:
                    last_txt, last_kind, last_cids = emitted[-1]
                    emitted[-1] = (last_txt, last_kind, tuple(dict.fromkeys((*last_cids, *ref_ids))))
            continue

        all_text_parts.append(piece)
        hl_kind = _classify_run_highlight(elem, in_table=in_table)
        if hl_kind is not None:
            if buf_kind is not None and buf_kind != hl_kind:
                _flush()
            buf_kind = hl_kind
            buf_text.append(piece)
            buf_cids.extend(active_cids)
            buf_cids.extend(ref_ids)
        else:
            _flush()

    _flush()

    full_text = squash_ws("".join(all_text_parts))
    next_heading: Optional[str] = None
    if full_text and not in_table and len(full_text) <= 62:
        pstyle = p_el.find(f"{W}pPr/{W}pStyle")
        sval = pstyle.attrib.get(f"{W}val", "") if pstyle is not None else ""
        if "heading" in sval.lower() or "标题" in sval or SECTION_LEAD_RE.match(full_text):
            next_heading = full_text

    eff_heading = next_heading or heading
    block = ParaBlock(
        pid=pid,
        heading=eff_heading,
        text=full_text,
        in_table=in_table,
        comment_ids=tuple(para_cids),
    )
    raw_spans = [
        RawSpan(
            pid=pid,
            heading=eff_heading,
            span=sp_txt,
            para_text=full_text,
            in_table=in_table,
            kind=sp_kind,
            comment_ids=sp_cids,
        )
        for sp_txt, sp_kind, sp_cids in emitted
    ]
    return block, raw_spans, next_heading


def _read_docx_file(path: Path, rel_name: str, digest: str) -> DocumentPayload:
    paras: List[ParaBlock] = []
    tables: List[Tuple[Tuple[str, ...], ...]] = []
    spans: List[RawSpan] = []
    warnings: List[str] = []
    comments_map: Dict[str, CommentItem] = {}

    try:
        with zipfile.ZipFile(path, "r") as zf:
            comments_map = _read_comments_map(zf)
            if "word/document.xml" not in zf.namelist():
                return DocumentPayload(rel_name, digest, (), (), tuple(comments_map.values()), (), ("missing_word_document_xml",))

            root = _parse_xml_bytes(zf.read("word/document.xml"))
            body = root.find(f"{W}body")
            container = body if body is not None else root

            seq = 0
            cur_heading = "正文"

            def _walk_body(parent: ET.Element) -> None:
                nonlocal seq, cur_heading
                for node in parent:
                    if node.tag == f"{W}p":
                        seq += 1
                        blk, sps, upd = _extract_paragraph_stream(node, f"P{seq:03d}", cur_heading, in_table=False)
                        if upd:
                            cur_heading = upd
                        if blk.text:
                            paras.append(blk)
                            spans.extend(sps)
                    elif node.tag == f"{W}tbl":
                        rows_out: List[Tuple[str, ...]] = []
                        for tr in node.findall(f"{W}tr"):
                            cells_out: List[str] = []
                            for tc in tr.findall(f"{W}tc"):
                                cell_bits: List[str] = []
                                for cp in tc.findall(f"{W}p"):
                                    seq += 1
                                    blk, sps, _ = _extract_paragraph_stream(cp, f"P{seq:03d}", cur_heading, in_table=True)
                                    if blk.text:
                                        cell_bits.append(blk.text)
                                        paras.append(blk)
                                        spans.extend(sps)
                                cells_out.append(squash_ws(" ".join(cell_bits)))
                            if any(cells_out):
                                rows_out.append(tuple(cells_out))
                        if rows_out:
                            tables.append(tuple(rows_out))
                    elif node.tag in (f"{W}sdt", f"{W}sdtContent"):
                        _walk_body(node)

            _walk_body(container)
    except Exception as exc:
        warnings.append(f"docx_xml_fallback:{type(exc).__name__}")
        if _opt_docx is not None:
            try:
                doc = _opt_docx.Document(str(path))
                for idx, p in enumerate(doc.paragraphs, start=1):
                    txt = squash_ws(p.text)
                    if txt:
                        paras.append(ParaBlock(f"P{idx:03d}", "正文", txt, False, ()))
            except Exception as inner_exc:
                warnings.append(f"python_docx_error:{type(inner_exc).__name__}")

    return DocumentPayload(
        rel_name=rel_name,
        sha256=digest,
        paragraphs=tuple(paras),
        tables=tuple(tables),
        comments=tuple(comments_map.values()),
        spans=tuple(spans),
        warnings=tuple(warnings),
    )


def _parse_text_blocks(raw_text: str, rel_name: str, digest: str) -> DocumentPayload:
    paras: List[ParaBlock] = []
    spans: List[RawSpan] = []
    heading = "正文"
    seq = 0

    for chunk in re.split(r"\r?\n\s*\r?\n", raw_text):
        lines = [ln.strip() for ln in chunk.splitlines() if ln.strip()]
        if not lines:
            continue
        if lines[0].startswith("#"):
            heading = lines[0].lstrip("#").strip()[:56] or heading
        elif len(lines) == 1 and len(lines[0]) <= 56 and SECTION_LEAD_RE.match(lines[0]):
            heading = lines[0]

        joined = squash_ws(chunk)
        if len(joined) < 4:
            continue
        seq += 1
        pid = f"P{seq:03d}"
        local_spans = [
            squash_ws(m.group(1) or m.group(2) or "")
            for m in MARKUP_SPAN_RE.finditer(joined)
            if squash_ws(m.group(1) or m.group(2) or "")
        ]
        clean_para = squash_ws(MARKUP_SPAN_RE.sub(lambda m: m.group(1) or m.group(2) or "", joined))
        paras.append(ParaBlock(pid=pid, heading=heading, text=clean_para, in_table=False, comment_ids=()))
        for sp in local_spans:
            spans.append(RawSpan(pid=pid, heading=heading, span=sp, para_text=clean_para, in_table=False, kind="inline_markup", comment_ids=()))

    return DocumentPayload(rel_name, digest, tuple(paras), (), (), tuple(spans), ())


def _read_plain_file(path: Path, rel_name: str, digest: str) -> DocumentPayload:
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    return _parse_text_blocks(raw, rel_name, digest)


def _read_json_manuscript(path: Path, rel_name: str, digest: str) -> DocumentPayload:
    try:
        obj = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
    except ValueError:
        return DocumentPayload(rel_name, digest, (), (), (), (), (f"malformed_json:{rel_name}",))

    if isinstance(obj, dict):
        body_str = obj.get("manuscript") or obj.get("content") or obj.get("text")
        if isinstance(body_str, str) and body_str.strip():
            return _parse_text_blocks(body_str, rel_name, digest)
        raw_paras = obj.get("paragraphs")
        if isinstance(raw_paras, list):
            joined = "\n\n".join(
                str(p.get("text") if isinstance(p, dict) else p)
                for p in raw_paras
                if p
            )
            return _parse_text_blocks(joined, rel_name, digest)
    return DocumentPayload(rel_name, digest, (), (), (), (), ())


def _read_pdf_file(path: Path, rel_name: str, digest: str) -> DocumentPayload:
    blocks: List[str] = []
    warn: List[str] = []
    if _opt_fitz is not None:
        try:
            doc = _opt_fitz.open(str(path))
            for idx in range(min(len(doc), 32)):
                txt = doc.load_page(idx).get_text("text") or ""
                if txt.strip():
                    blocks.append(txt)
            doc.close()
        except Exception as exc:
            warn.append(f"fitz_error:{type(exc).__name__}")
    elif _opt_pypdf is not None:
        try:
            rdr = _opt_pypdf(str(path))
            for pg in rdr.pages[:32]:
                txt = pg.extract_text() or ""
                if txt.strip():
                    blocks.append(txt)
        except Exception as exc:
            warn.append(f"pypdf_error:{type(exc).__name__}")
    else:
        warn.append("pdf_backend_unavailable")

    if not blocks:
        return DocumentPayload(rel_name, digest, (), (), (), (), tuple(warn))
    parsed = _parse_text_blocks("\n\n".join(blocks), rel_name, digest)
    return parsed._replace(warnings=tuple((*parsed.warnings, *warn)))


def _read_table_file(path: Path, rel_name: str, digest: str) -> DocumentPayload:
    ext = path.suffix.lower()
    rows: List[Tuple[str, ...]] = []
    warn: List[str] = []
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
            for row in csv.reader(fh, delimiter=delim):
                cleaned = tuple(squash_ws(c) for c in row)
                if any(cleaned):
                    rows.append(cleaned)
    elif ext == ".xlsx":
        if _opt_openpyxl is not None:
            try:
                wb = _opt_openpyxl.load_workbook(str(path), read_only=True, data_only=True)
                ws = wb.active
                for r in ws.iter_rows(values_only=True):
                    cleaned = tuple(squash_ws("" if v is None else str(v)) for v in r)
                    if any(cleaned):
                        rows.append(cleaned)
                wb.close()
            except Exception as exc:
                warn.append(f"openpyxl_error:{type(exc).__name__}")
        else:
            warn.append("xlsx_backend_unavailable")
    return DocumentPayload(rel_name, digest, (), (tuple(rows),) if rows else (), (), (), tuple(warn))


_READERS: Dict[str, Callable[[Path, str, str], DocumentPayload]] = {
    ".docx": _read_docx_file,
    ".md": _read_plain_file,
    ".txt": _read_plain_file,
    ".tex": _read_plain_file,
    ".json": _read_json_manuscript,
    ".pdf": _read_pdf_file,
    ".csv": _read_table_file,
    ".tsv": _read_table_file,
    ".xlsx": _read_table_file,
}


def parse_manuscript_file(path: Path, base_dir: Path) -> DocumentPayload:
    try:
        rel_name = path.resolve().relative_to(base_dir.resolve()).as_posix()
    except ValueError:
        rel_name = path.name
    digest = file_sha256(path)
    reader = _READERS.get(path.suffix.lower())
    if reader is None:
        return DocumentPayload(rel_name, digest, (), (), (), (), (f"unsupported_ext:{path.suffix.lower()}",))
    return reader(path, rel_name, digest)
