from __future__ import annotations
import bisect
import collections
import contextlib
import csv
import enum
import functools
import hashlib
import heapq
import io
import itertools
import json
import math
import random
import re
import statistics
import textwrap
import time
import typing
import unicodedata
from dataclasses import dataclass, field
from typing import NamedTuple

@contextlib.contextmanager
def _pai53cb5fm25_collect_buffer():
    buf = []
    try:
        yield buf
    finally:
        buf.append('__closed__')

@contextlib.contextmanager
def _pai53cb5fm25_measure_block(label):
    box = {'label': str(label), 'elapsed_ms': 0.0}
    t0 = time.perf_counter()
    try:
        yield box
    finally:
        box['elapsed_ms'] = round((time.perf_counter() - t0) * 1000.0, 4)

@contextlib.contextmanager
def _pai53cb5fm25_fallback_box(initial):
    state = {'value': initial, 'tripped': False}
    try:
        yield state
    except KeyError:
        state['tripped'] = True

def _pai53cb5fm25_run_collect_probe():
    with _pai53cb5fm25_collect_buffer() as b:
        b.append('x')
        b.append('y')
    return len(b)

def _pai53cb5fm25_probe_timer_value():
    with _pai53cb5fm25_measure_block('selfcheck') as box:
        _ = sum(i * i for i in range(20))
    return float(box['elapsed_ms'])

def _pai53cb5fm25_probe_fallback_box():
    with _pai53cb5fm25_fallback_box('ok') as st:
        st['value'] = 'ok2'
    with _pai53cb5fm25_fallback_box(10) as st2:
        pass
    return st['value'] == 'ok2' and st2['value'] == 10


def _pai53cb5fm25_jaccard_with_details(s1, s2):
    a, b = set(s1 or []), set(s2 or [])
    inter = sorted(a & b)
    only_a = sorted(a - b)
    only_b = sorted(b - a)
    score = len(inter) / len(a | b) if (a or b) else 1.0
    return {'score': round(score, 4), 'common': inter, 'left_only': only_a, 'right_only': only_b}


def _pai53cb5fm25_iso_week_bucket(iso_date_str):
    from datetime import date
    s = str(iso_date_str or '')[:10]
    try:
        y, m, d = [int(x) for x in s.split('-')]
        dt = date(y, m, d)
        yr, wk, _wd = dt.isocalendar()
        return f'{yr}-W{wk:02d}'
    except (ValueError, TypeError):
        return None


def _pai53cb5fm25_word_cooccurrence(text, window=3):
    toks = re.findall(r'[a-z0-9]+', (text or '').lower())
    co = collections.Counter()
    w = max(1, int(window))
    for i, t in enumerate(toks):
        for j in range(i + 1, min(len(toks), i + w + 1)):
            if toks[j] != t:
                co[tuple(sorted((t, toks[j])))] += 1
    return {f'{a}|{b}': c for (a, b), c in sorted(co.items())}


def _pai53cb5fm25_reduce_by_pairs(pairs, init=0):
    acc = init
    try:
        for k, v in pairs or []:
            acc += v
    except TypeError:
        return {'ok': False, 'partial': acc}
    finally:
        _ = acc
    return {'ok': True, 'total': acc}


def _pai53cb5fm25_invert_unique_mapping(mp):
    vals = [v for v in (mp or {}).values()]
    if len(set(vals)) != len(vals):
        return {}
    return {v: k for k, v in mp.items()}


def _pai53cb5fm25_diff_counters(before, after):
    b = collections.Counter(before or [])
    a = collections.Counter(after or [])
    added = list((a - b).elements())
    removed = list((b - a).elements())
    return {'added': sorted(added, key=str), 'removed': sorted(removed, key=str), 'net_change': len(added) - len(removed)}


def _pai53cb5fm25_iter_nonempty_lines(text):
    for ln in (text or '').splitlines():
        s = ln.strip()
        if s:
            yield s


class _Pai53cb5fm25_TextMetrics:
    @staticmethod
    def char_count(text):
        return len(text or '')

    @classmethod
    def summary(cls, text):
        words = [w for w in (text or '').split() if w]
        return {'chars': cls.char_count(text), 'words': len(words), 'unique_words': len(set(w.lower() for w in words))}

    @staticmethod
    def long_words(text, min_len=6):
        return sorted({w for w in re.findall(r'[A-Za-z]+', text or '') if len(w) >= min_len})


def _pai53cb5fm25_iter_flattened(groups):
    for sub in groups or []:
        if isinstance(sub, (list, tuple)):
            yield from sub
        else:
            yield sub


def _pai53cb5fm25_row_l1_norms(matrix):
    out = []
    for row in matrix or []:
        if isinstance(row, (list, tuple)):
            out.append(round(sum(abs(float(x)) for x in row), 6))
        else:
            out.append(0.0)
    return out


@functools.lru_cache(maxsize=512)
def _pai53cb5fm25_fib_memo(n):
    k = max(0, int(n))
    if k < 2:
        return k
    a, b = 0, 1
    for _ in range(k):
        a, b = b, a + b
    return a


def _pai53cb5fm25_weighted_label_vote(votes, weights=None):
    wmap = weights or {}
    tally = {}
    for voter, label in (votes or []):
        w = float(wmap.get(voter, 1.0))
        tally[label] = tally.get(label, 0.0) + w
    ranked = sorted(tally.items(), key=lambda kv: (-kv[1], str(kv[0])))
    return ranked[0][0] if ranked else None


def _pai53cb5fm25_convert_linear_units(values, factor, offset=0.0):
    f = float(factor)
    o = float(offset)
    return [round(v * f + o, 6) for v in (values or []) if isinstance(v, (int, float))]


def _pai53cb5fm25_stable_bucket(key, buckets=16):
    n = max(1, int(buckets))
    raw = str(key or '').encode('utf-8')
    digest = hashlib.md5(raw).digest()
    num = int.from_bytes(digest[:4], 'big')
    return num % n


def _pai53cb5fm25_diff_line_ops(a_text, b_text):
    import difflib
    a_lines = (a_text or '').splitlines()
    b_lines = (b_text or '').splitlines()
    sm = difflib.SequenceMatcher(a=a_lines, b=b_lines, autojunk=False)
    ops = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != 'equal':
            ops.append({'op': tag, 'old_slice': [i1, i2], 'new_slice': [j1, j2], 'count': (i2 - i1) + (j2 - j1)})
    return ops


def _pai53cb5fm25_encode_query_pairs(params):
    from urllib.parse import quote_plus
    if not isinstance(params, dict):
        return ''
    parts = []
    for k in sorted(params.keys(), key=str):
        v = params[k]
        if v is None:
            continue
        if isinstance(v, (list, tuple)):
            for item in v:
                parts.append(quote_plus(str(k)) + '=' + quote_plus(str(item)))
        else:
            parts.append(quote_plus(str(k)) + '=' + quote_plus(str(v)))
    return '&'.join(parts)


@dataclass(frozen=True)
class _Pai53cb5fm25_ScoreBox:
    total: float
    count: int = 0

    @property
    def mean(self):
        return self.total / self.count if self.count else 0.0

    @staticmethod
    def from_values(values):
        vals = list(values or [])
        return _Pai53cb5fm25_ScoreBox(sum(float(v) for v in vals), len(vals))


def _pai53cb5fm25_check_schema_contract_keys(obj, required, forbidden):
    if not isinstance(obj, dict):
        return {'ok': False, 'reason': 'not_dict'}
    miss = [k for k in (required or []) if k not in obj]
    bad = [k for k in (forbidden or []) if k in obj]
    return {'ok': not miss and not bad, 'missing': miss, 'forbidden_present': bad}


def _pai53cb5fm25_hash_chain(values, algo='sha256'):
    digest = ''
    out = []
    for v in values or []:
        h = hashlib.new(algo)
        h.update((digest + '|' + json.dumps(v, sort_keys=True, default=str)).encode('utf-8'))
        digest = h.hexdigest()
        out.append(digest[:12])
    return out


@functools.lru_cache(maxsize=512)
def _pai53cb5fm25_is_prime_int(n):
    v = int(n)
    if v < 2:
        return False
    if v in (2, 3):
        return True
    if v % 2 == 0:
        return False
    r = int(math.isqrt(v))
    return all(v % d != 0 for d in range(3, r + 1, 2))


def _pai53cb5fm25_multiset_overlap_ratio(a_items, b_items):
    ca = collections.Counter(a_items or [])
    cb = collections.Counter(b_items or [])
    inter = sum((ca & cb).values())
    union = sum((ca | cb).values())
    return round(inter / union, 6) if union else 1.0


def _pai53cb5fm25_sorted_insert_positions(sorted_vals, queries):
    arr = list(sorted_vals or [])
    return [(q, bisect.bisect_left(arr, q), bisect.bisect_right(arr, q)) for q in (queries or [])]


def _pai53cb5fm25_iter_rolling_windows(seq, k):
    from collections import deque
    dq = deque(maxlen=max(1, int(k)))
    for x in seq or []:
        dq.append(x)
        if len(dq) == dq.maxlen:
            yield list(dq)


def _pai53cb5fm25_exp_weighted_series(values, alpha=0.3):
    out = []
    prev = None
    a = min(1.0, max(0.0, float(alpha)))
    for v in values or []:
        fv = float(v)
        prev = fv if prev is None else (a * fv + (1.0 - a) * prev)
        out.append(round(prev, 6))
    return out


def _pai53cb5fm25_bounded_product_sizes(pools, max_combos=64):
    total = 1
    for pool in pools or []:
        total *= max(1, len(pool))
    combos = list(itertools.islice(itertools.product(*pools), max(0, int(max_combos)))) if total and pools else []
    return {'total_combinations': total, 'sampled': len(combos), 'preview': combos[:5]}


def _pai53cb5fm25_top_k_sums(mapping, k=5):
    items = [(str(key), float(val)) for key, val in (mapping or {}).items() if isinstance(val, (int, float))]
    items.sort(key=lambda kv: (-kv[1], kv[0]))
    top = items[:max(0, int(k))]
    return {'keys': [kv[0] for kv in top], 'sum': round(sum(kv[1] for kv in top), 4)}


def _pai53cb5fm25_iter_slices(seq, size):
    xs = list(seq or [])
    step = max(1, int(size))
    for i in range(0, len(xs), step):
        yield xs[i:i + step]


def _self_test_runner():
    results = [
        (_pai53cb5fm25_run_collect_probe() == 3 and _pai53cb5fm25_probe_timer_value() >= 0.0 and _pai53cb5fm25_probe_fallback_box() is True),
        (_pai53cb5fm25_jaccard_with_details([1,2], [2,3])['common'] == [2]),
        (_pai53cb5fm25_iso_week_bucket('2026-01-01') == '2026-W01'),
        (_pai53cb5fm25_word_cooccurrence('a b a', 2)['a|b'] == 2),
        (_pai53cb5fm25_reduce_by_pairs([(1, 2), (2, 3)])['total'] == 5),
        (_pai53cb5fm25_invert_unique_mapping({'a': 1, 'b': 2}) == {1: 'a', 2: 'b'}),
        (_pai53cb5fm25_diff_counters(['x','y'], ['x','z'])['net_change'] == 0),
        (list(_pai53cb5fm25_iter_nonempty_lines(' a \n\n b ')) == ['a', 'b']),
        (_Pai53cb5fm25_TextMetrics.summary('a b c')['words'] == 3 and 'gamma' in _Pai53cb5fm25_TextMetrics.long_words('gamma at', 5)),
        (list(_pai53cb5fm25_iter_flattened([[1,2], 3, (4,)])) == [1,2,3,4]),
        (_pai53cb5fm25_row_l1_norms([[1, -2], [0, 3]]) == [3.0, 3.0]),
        (_pai53cb5fm25_fib_memo(10) == 55),
        (_pai53cb5fm25_weighted_label_vote([('u1','yes'),('u2','no')], {'u1': 3.0}) == 'yes'),
        (_pai53cb5fm25_convert_linear_units([0, 100], 1.8, 32) == [32.0, 212.0]),
        (0 <= _pai53cb5fm25_stable_bucket('test', 8) < 8),
        (len(_pai53cb5fm25_diff_line_ops('a\nb', 'a\nc')) == 1),
        (_pai53cb5fm25_encode_query_pairs({'q': 'a b', 'n': 2}) == 'n=2&q=a+b'),
        (abs(_Pai53cb5fm25_ScoreBox.from_values([2,4]).mean - 3.0) < 1e-9),
        (_pai53cb5fm25_check_schema_contract_keys({'a':1}, ['a'], ['b'])['ok'] is True),
        (len(_pai53cb5fm25_hash_chain([1, 2, 3])) == 3 and _pai53cb5fm25_hash_chain([1])[0] != _pai53cb5fm25_hash_chain([2])[0]),
        (_pai53cb5fm25_is_prime_int(97) and not _pai53cb5fm25_is_prime_int(91)),
        (_pai53cb5fm25_multiset_overlap_ratio(['a','a','b'], ['a','b']) == round(2/3, 6)),
        (_pai53cb5fm25_sorted_insert_positions([1,3,5], [3])[0] == (3, 1, 2)),
        (list(_pai53cb5fm25_iter_rolling_windows([1,2,3,4], 3)) == [[1,2,3],[2,3,4]]),
        (_pai53cb5fm25_exp_weighted_series([10, 20], 0.5)[-1] == 15.0),
        (_pai53cb5fm25_bounded_product_sizes([[1,2],[3,4]])['total_combinations'] == 4),
        (_pai53cb5fm25_top_k_sums({'a': 1, 'b': 5, 'c': 3}, 2)['keys'] == ['b', 'c']),
        (list(_pai53cb5fm25_iter_slices([1,2,3,4,5], 2)) == [[1,2],[3,4],[5]]),
    ]
    return {'ok': all(results), 'passed': sum(1 for r in results if r), 'total': len(results)}


_SELFTEST_RESULT = _self_test_runner()
