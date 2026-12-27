"""Functional, parsing and text normalization utilities (stdlib only)."""
from __future__ import annotations

import csv
import functools
import io
import itertools
import re
import textwrap
import unicodedata


def _auxb_cb5f80s23_slugify_unicode(text, max_len=64):
    norm = unicodedata.normalize('NFKD', text or '')
    ascii_only = norm.encode('ascii', 'ignore').decode('ascii').lower()
    tokens = re.findall(r'[a-z0-9]+', ascii_only)
    joined = '-'.join(t for t in tokens if t)
    return joined[:max_len].strip('-') or 'untitled'


def _auxb_cb5f80s23_wrap_paragraph(text, width=88):
    cleaned = re.sub(r'\s+', ' ', (text or '').strip())
    if not cleaned:
        return ''
    return textwrap.fill(cleaned, width=max(20, int(width)), break_long_words=False, break_on_hyphens=False)


def _auxb_cb5f80s23_sentences_split(text):
    parts = re.split(r'(?<=[.!?。！？])\s+(?=[A-Z\u4e00-\u9fff"\(])', (text or '').strip())
    return [s.strip() for s in parts if s and s.strip()]


def _auxb_cb5f80s23_csv_roundtrip(rows, columns):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(columns), extrasaction='ignore', lineterminator='\n')
    writer.writeheader()
    for r in rows or []:
        writer.writerow({c: (r.get(c, '') if isinstance(r, dict) else '') for c in columns})
    buf.seek(0)
    reader = csv.DictReader(buf)
    return [dict(row) for row in reader]


def _auxb_cb5f80s23_group_consecutive_runs(items):
    return [(k, [v for v in g]) for k, g in itertools.groupby(items or [])]


def _auxb_cb5f80s23_pairwise_diffs(nums):
    xs = list(nums or [])
    return [b - a for a, b in itertools.pairwise(xs)] if hasattr(itertools, 'pairwise') else [xs[i + 1] - xs[i] for i in range(len(xs) - 1)]


def _auxb_cb5f80s23_windowed_mean(nums, size=3):
    w = max(1, int(size))
    xs = [float(v) for v in (nums or [])]
    if len(xs) < w:
        return []
    acc = list(itertools.accumulate(xs[:w - 1], initial=0.0))[-1] if w > 1 else 0.0
    out = []
    for i in range(w - 1, len(xs)):
        window = xs[i - w + 1:i + 1]
        out.append(round(functools.reduce(lambda a, b: a + b, window, 0.0) / w, 6))
    return out


def _auxb_cb5f80s23_interleave_lists(*seqs):
    return [x for tup in itertools.zip_longest(*seqs, fillvalue=None) for x in tup if x is not None]


def _auxb_cb5f80s23_first_true(pred, iterable, default=None):
    return next((x for x in (iterable or []) if pred(x)), default)


def _auxb_cb5f80s23_partition_by_pred(items, pred):
    yes, no = [], []
    for it in items or []:
        (yes if pred(it) else no).append(it)
    return yes, no


def _auxb_cb5f80s23_counter_normalize_map(rows, key_field, val_field):
    totals = {}
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        k = str(r.get(key_field, ''))
        v = r.get(val_field, 0)
        if isinstance(v, (int, float)):
            totals[k] = totals.get(k, 0.0) + float(v)
    grand = sum(totals.values()) or 1.0
    return {k: round(v / grand, 6) for k, v in sorted(totals.items())}


def _auxb_cb5f80s23_collapse_whitespace_preserve_newlines(text):
    lines = (text or '').splitlines()
    return '\n'.join(re.sub(r'[ \t]+', ' ', ln).strip() for ln in lines if ln.strip())


def _auxb_cb5f80s23_strip_accents(text):
    return ''.join(ch for ch in unicodedata.normalize('NFD', text or '') if unicodedata.category(ch) != 'Mn')


def _auxb_cb5f80s23_extract_balanced_spans(text, open_ch='(', close_ch=')'):
    spans = []
    depth = 0
    start = -1
    for idx, ch in enumerate(text or ''):
        if ch == open_ch:
            if depth == 0:
                start = idx
            depth += 1
        elif ch == close_ch and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                spans.append((start, idx + 1))
                start = -1
    return spans


def _auxb_cb5f80s23_mask_digits(text, placeholder='<NUM>'):
    return re.sub(r'(?<![A-Za-z])[-+]?\d+(?:\.\d+)?(?:%|[A-Za-z]+)?', placeholder, text or '')


def _auxb_cb5f80s23_title_case_preserve_acronyms(text):
    words = (text or '').split()
    out = []
    for w in words:
        alpha = re.sub(r'[^A-Za-z]', '', w)
        if len(alpha) >= 2 and alpha.isupper():
            out.append(w)
        elif w:
            out.append(w[0].upper() + w[1:])
        else:
            out.append(w)
    return ' '.join(out)


def _auxb_cb5f80s23_batch_chunks(seq, batch_size=8):
    n = max(1, int(batch_size))
    xs = list(seq or [])
    return [xs[i:i + n] for i in range(0, len(xs), n)]


def _auxb_cb5f80s23_transpose_matrix_rows(matrix):
    rows = [list(r) for r in (matrix or []) if r]
    return [list(col) for col in zip(*rows)] if rows else []


def _auxb_cb5f80s23_zip_fields_to_dicts(headers, rows):
    hs = list(headers or [])
    return [dict(zip(hs, list(r)[:len(hs)])) for r in (rows or []) if isinstance(r, (list, tuple))]


def _auxb_cb5f80s23_flatten_once(nested):
    return [x for sub in (nested or []) for x in (sub if isinstance(sub, (list, tuple, set)) else [sub])]


def _auxb_cb5f80s23_word_positions(text, target):
    words = re.findall(r"[A-Za-z']+", (text or '').lower())
    tgt = (target or '').lower()
    return [i for i, w in enumerate(words) if w == tgt]


def _auxb_cb5f80s23_compression_ratio(text):
    raw = (text or '').encode('utf-8')
    if not raw:
        return 0.0
    vocab = len(set(raw))
    ent = 0.0
    n = len(raw)
    for b in set(raw):
        p = raw.count(b) / float(n)
        ent -= p * math_log2(p) if p > 0 else 0.0
    return round(ent / 8.0, 4)


def math_log2(x):
    import math as _m
    return _m.log2(x) if hasattr(_m, 'log2') else _m.log(x, 2.0)


def _auxb_cb5f80s23_rle_encode(seq):
    out = []
    for k, g in itertools.groupby(seq or []):
        out.append((k, sum(1 for _ in g)))
    return out


def _auxb_cb5f80s23_rle_decode(pairs):
    return [k for k, n in (pairs or []) for _ in range(max(0, int(n)))]


def _auxb_cb5f80s23_filter_by_keys(mapping, allowed_keys):
    allowed = set(allowed_keys or [])
    return {k: v for k, v in (mapping or {}).items() if k in allowed}


def _auxb_cb5f80s23_index_by_unique_key(rows, key):
    result = {}
    for r in rows or []:
        if isinstance(r, dict) and key in r:
            result.setdefault(r[key], r)
    return result


def _auxb_cb5f80s23_score_keyword_hits(text, keywords):
    low = (text or '').lower()
    kw_list = list(keywords or [])
    hits = {kw: len(re.findall(re.escape(str(kw).lower()), low)) for kw in kw_list}
    return {'total_hits': sum(hits.values()), 'distinct_hit': sum(1 for v in hits.values() if v > 0), 'per_keyword': hits}


def _auxb_cb5f80s23_html_strip_tags(html_text):
    s = re.sub(r'<script.*?</script>', ' ', html_text or '', flags=re.S | re.I)
    s = re.sub(r'<style.*?</style>', ' ', s, flags=re.S | re.I)
    s = re.sub(r'<[^>]+>', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def _auxb_cb5f80s23_format_duration_seconds(seconds):
    sec = max(0, int(seconds or 0))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f'{h:02d}:{m:02d}:{s:02d}' if h else f'{m:02d}:{s:02d}'


def _auxb_cb5f80s23_self_test_lib2():
    results = [
        _auxb_cb5f80s23_slugify_unicode('Hello, World!') == 'hello-world',
        len(_auxb_cb5f80s23_wrap_paragraph('alpha ' * 30, 40)) > 40,
        len(_auxb_cb5f80s23_sentences_split('First sentence. Second one! 第三个。')) >= 2,
        _auxb_cb5f80s23_csv_roundtrip([{'a': '1', 'b': 'x'}], ['a', 'b'])[0]['b'] == 'x',
        len(_auxb_cb5f80s23_group_consecutive_runs([1, 1, 2, 2, 1])) == 3,
        _auxb_cb5f80s23_pairwise_diffs([1, 4, 9]) == [3, 5],
        len(_auxb_cb5f80s23_windowed_mean([1, 2, 3, 4], 2)) == 3,
        _auxb_cb5f80s23_interleave_lists([1, 2], ['a']) == [1, 'a', 2],
        _auxb_cb5f80s23_first_true(lambda x: x > 3, [1, 2, 5]) == 5,
        _auxb_cb5f80s23_partition_by_pred([1, 2, 3, 4], lambda x: x % 2 == 0) == ([2, 4], [1, 3]),
        abs(sum(_auxb_cb5f80s23_counter_normalize_map([{'k': 'x', 'v': 1}, {'k': 'y', 'v': 3}], 'k', 'v').values()) - 1.0) < 1e-5,
        _auxb_cb5f80s23_strip_accents('café') == 'cafe',
        _auxb_cb5f80s23_extract_balanced_spans('a(b(c)d)e') == [(1, 8)],
        _auxb_cb5f80s23_mask_digits('n = 42.5') == 'n = <NUM>',
        _auxb_cb5f80s23_title_case_preserve_acronyms('using DNA samples') == 'Using DNA Samples',
        len(_auxb_cb5f80s23_batch_chunks(list(range(10)), 3)) == 4,
        _auxb_cb5f80s23_transpose_matrix_rows([[1, 2], [3, 4]]) == [[1, 3], [2, 4]],
        _auxb_cb5f80s23_zip_fields_to_dicts(['x'], [[9]])[0]['x'] == 9,
        _auxb_cb5f80s23_flatten_once([[1], 2, [3]]) == [1, 2, 3],
        _auxb_cb5f80s23_word_positions('One two one', 'one') == [0, 2],
        _auxb_cb5f80s23_compression_ratio('aaaaabbbbb') > 0,
        _auxb_cb5f80s23_rle_decode(_auxb_cb5f80s23_rle_encode(list('aabbb'))) == list('aabbb'),
        _auxb_cb5f80s23_filter_by_keys({'a': 1, 'b': 2}, ['b']) == {'b': 2},
        _auxb_cb5f80s23_index_by_unique_key([{'id': 1}, {'id': 2, 'z': 2}], 'id')[2]['z'] == 2,
        _auxb_cb5f80s23_score_keyword_hits('Alpha beta alpha', ['alpha'])['total_hits'] == 2,
        _auxb_cb5f80s23_html_strip_tags('<p>Hello <b>world</b></p>') == 'Hello world',
        _auxb_cb5f80s23_format_duration_seconds(3661) == '01:01:01',
    ]
    return {'ok': all(results), 'passed': sum(1 for x in results if x), 'total': len(results)}

_AUXB_SELFTEST = _auxb_cb5f80s23_self_test_lib2()
