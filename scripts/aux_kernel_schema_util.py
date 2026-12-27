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

@functools.lru_cache(maxsize=512)
def _pai53cb5fm26_normalize_phrase(text):
    tokens = tuple(re.findall(r'[A-Za-z0-9]+', (text or '').lower()))
    return ' '.join(t for t in tokens if len(t) > 1)


@functools.lru_cache(maxsize=512)
def _pai53cb5fm26_is_prime_int(n):
    v = int(n)
    if v < 2:
        return False
    if v in (2, 3):
        return True
    if v % 2 == 0:
        return False
    r = int(math.isqrt(v))
    return all(v % d != 0 for d in range(3, r + 1, 2))


def _pai53cb5fm26_diff_line_ops(a_text, b_text):
    import difflib
    a_lines = (a_text or '').splitlines()
    b_lines = (b_text or '').splitlines()
    sm = difflib.SequenceMatcher(a=a_lines, b=b_lines, autojunk=False)
    ops = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != 'equal':
            ops.append({'op': tag, 'old_slice': [i1, i2], 'new_slice': [j1, j2], 'count': (i2 - i1) + (j2 - j1)})
    return ops


def _pai53cb5fm26_iter_take_while_pos(pairs):
    for idx, item in enumerate(pairs or []):
        val = item.get('score', 0) if isinstance(item, dict) else item
        if val <= 0:
            break
        yield (idx, val)


def _pai53cb5fm26_exp_weighted_series(values, alpha=0.3):
    out = []
    prev = None
    a = min(1.0, max(0.0, float(alpha)))
    for v in values or []:
        fv = float(v)
        prev = fv if prev is None else (a * fv + (1.0 - a) * prev)
        out.append(round(prev, 6))
    return out


def _pai53cb5fm26_word_cooccurrence(text, window=3):
    toks = re.findall(r'[a-z0-9]+', (text or '').lower())
    co = collections.Counter()
    w = max(1, int(window))
    for i, t in enumerate(toks):
        for j in range(i + 1, min(len(toks), i + w + 1)):
            if toks[j] != t:
                co[tuple(sorted((t, toks[j])))] += 1
    return {f'{a}|{b}': c for (a, b), c in sorted(co.items())}


class _Pai53cb5fm26_TextSpan(NamedTuple):
    start: int
    end: int
    label: str = ''

    @property
    def width(self):
        return max(0, self.end - self.start)

    def shifted(self, delta):
        d = int(delta)
        return _Pai53cb5fm26_TextSpan(self.start + d, self.end + d, self.label)


def _pai53cb5fm26_diff_counters(before, after):
    b = collections.Counter(before or [])
    a = collections.Counter(after or [])
    added = list((a - b).elements())
    removed = list((b - a).elements())
    return {'added': sorted(added, key=str), 'removed': sorted(removed, key=str), 'net_change': len(added) - len(removed)}


def _pai53cb5fm26_invert_unique_mapping(mp):
    vals = [v for v in (mp or {}).values()]
    if len(set(vals)) != len(vals):
        return {}
    return {v: k for k, v in mp.items()}


def _pai53cb5fm26_bounded_product_sizes(pools, max_combos=64):
    total = 1
    for pool in pools or []:
        total *= max(1, len(pool))
    combos = list(itertools.islice(itertools.product(*pools), max(0, int(max_combos)))) if total and pools else []
    return {'total_combinations': total, 'sampled': len(combos), 'preview': combos[:5]}


class _Pai53cb5fm26_RuleSet:
    def __init__(self, rules=None):
        self.rules = list(rules or [])

    def register(self, name, predicate, message=''):
        self.rules.append((str(name), predicate, str(message)))
        return self

    def evaluate(self, payload):
        failed = []
        for name, fn, msg in self.rules:
            try:
                ok = bool(fn(payload))
            except Exception as exc:
                ok = False
                msg = f'{msg}:{type(exc).__name__}'
            if not ok:
                failed.append({'rule': name, 'message': msg})
        return {'passed': len(self.rules) - len(failed), 'failed': failed, 'ok': not failed}


def _pai53cb5fm26_iter_running_max(values):
    best = None
    for v in values or []:
        if best is None or v > best:
            best = v
        yield best


def _pai53cb5fm26_fill_named_template(template, mapping):
    def repl(match):
        name = match.group(1)
        return str(mapping[name]) if name in mapping else match.group(0)
    return re.sub(r'\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}', repl, template or '')


@functools.lru_cache(maxsize=512)
def _pai53cb5fm26_fib_memo(n):
    k = max(0, int(n))
    if k < 2:
        return k
    a, b = 0, 1
    for _ in range(k):
        a, b = b, a + b
    return a


class _Pai53cb5fm26_TextMetrics:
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


def _pai53cb5fm26_compare_semver(a, b):
    def parts(s):
        core = str(s or '').strip().lstrip('v').split('+')[0].split('-')[0]
        nums = []
        for piece in core.split('.'):
            nums.append(int(piece) if piece.isdigit() else 0)
        while len(nums) < 3:
            nums.append(0)
        return tuple(nums[:3])
    pa, pb = parts(a), parts(b)
    return (pa > pb) - (pa < pb)


def _pai53cb5fm26_iso_week_bucket(iso_date_str):
    from datetime import date
    s = str(iso_date_str or '')[:10]
    try:
        y, m, d = [int(x) for x in s.split('-')]
        dt = date(y, m, d)
        yr, wk, _wd = dt.isocalendar()
        return f'{yr}-W{wk:02d}'
    except (ValueError, TypeError):
        return None


def _pai53cb5fm26_digest_word(word, salt='ctx'):
    raw = f'{salt}::{word}'.encode('utf-8')
    return hashlib.blake2b(raw, digest_size=8).hexdigest()


def _pai53cb5fm26_iter_prefixed(strings, prefix):
    pf = str(prefix or '')
    for s in strings or []:
        if isinstance(s, str) and s.startswith(pf):
            yield s[len(pf):]


def _pai53cb5fm26_reduce_by_pairs(pairs, init=0):
    acc = init
    try:
        for k, v in pairs or []:
            acc += v
    except TypeError:
        return {'ok': False, 'partial': acc}
    finally:
        _ = acc
    return {'ok': True, 'total': acc}


@functools.lru_cache(maxsize=512)
def _pai53cb5fm26_binomial_coeff(n, k):
    if k < 0 or n < 0 or k > n:
        return 0
    if k == 0 or k == n:
        return 1
    return _pai53cb5fm26_binomial_coeff(n - 1, k - 1) + _pai53cb5fm26_binomial_coeff(n - 1, k)


class _Pai53cb5fm26_Phase(enum.Enum):
    INTAKE = 'intake'
    CHECK = 'check'
    FINALIZE = 'finalize'

    @classmethod
    def parse(cls, label):
        s = str(label or '').strip().lower()
        for member in cls:
            if member.value == s:
                return member
        return cls.INTAKE

    @property
    def ordinal(self):
        return list(_Pai53cb5fm26_Phase).index(self)


def _pai53cb5fm26_stable_bucket(key, buckets=16):
    n = max(1, int(buckets))
    raw = str(key or '').encode('utf-8')
    digest = hashlib.md5(raw).digest()
    num = int.from_bytes(digest[:4], 'big')
    return num % n


def _pai53cb5fm26_check_invariants_in_range(values, lo, hi):
    violations = []
    for idx, v in enumerate(values or []):
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            violations.append((idx, 'type'))
        elif v < lo or v > hi:
            violations.append((idx, 'range'))
    return {'ok': not violations, 'violations': violations}


def _pai53cb5fm26_iter_slices(seq, size):
    xs = list(seq or [])
    step = max(1, int(size))
    for i in range(0, len(xs), step):
        yield xs[i:i + step]


@functools.lru_cache(maxsize=512)
def _pai53cb5fm26_prime_factors(num):
    n = max(2, int(num))
    facs = []
    d = 2
    while d * d <= n:
        while n % d == 0:
            facs.append(d)
            n //= d
        d += 1 if d == 2 else 2
    if n > 1:
        facs.append(n)
    return tuple(facs)


def _pai53cb5fm26_run_fsm_transitions(initial, transitions, events):
    state = initial
    trace = [state]
    for ev in events or []:
        nxt = transitions.get((state, ev))
        if nxt is None:
            continue
        state = nxt
        trace.append(state)
    return trace


def _pai53cb5fm26_check_schema_contract_keys(obj, required, forbidden):
    if not isinstance(obj, dict):
        return {'ok': False, 'reason': 'not_dict'}
    miss = [k for k in (required or []) if k not in obj]
    bad = [k for k in (forbidden or []) if k in obj]
    return {'ok': not miss and not bad, 'missing': miss, 'forbidden_present': bad}


def _self_test_runner():
    results = [
        (_pai53cb5fm26_normalize_phrase('The Cat, A Hat!') == 'the cat hat'),
        (_pai53cb5fm26_is_prime_int(97) and not _pai53cb5fm26_is_prime_int(91)),
        (len(_pai53cb5fm26_diff_line_ops('a\nb', 'a\nc')) == 1),
        (list(_pai53cb5fm26_iter_take_while_pos([{'score':2},{'score':1},{'score':0},{'score':5}])) == [(0,2),(1,1)]),
        (_pai53cb5fm26_exp_weighted_series([10, 20], 0.5)[-1] == 15.0),
        (_pai53cb5fm26_word_cooccurrence('a b a', 2)['a|b'] == 2),
        (_Pai53cb5fm26_TextSpan(2, 7).width == 5 and _Pai53cb5fm26_TextSpan(1,3).shifted(4).start == 5),
        (_pai53cb5fm26_diff_counters(['x','y'], ['x','z'])['net_change'] == 0),
        (_pai53cb5fm26_invert_unique_mapping({'a': 1, 'b': 2}) == {1: 'a', 2: 'b'}),
        (_pai53cb5fm26_bounded_product_sizes([[1,2],[3,4]])['total_combinations'] == 4),
        (len(_Pai53cb5fm26_RuleSet().register('pos', lambda d: d > 0, 'bad').evaluate(3)['failed']) == 0),
        (list(_pai53cb5fm26_iter_running_max([3,1,4,2])) == [3,3,4,4]),
        (_pai53cb5fm26_fill_named_template('Hi {{ name }}!', {'name': 'Ada'}) == 'Hi Ada!'),
        (_pai53cb5fm26_fib_memo(10) == 55),
        (_Pai53cb5fm26_TextMetrics.summary('a b c')['words'] == 3 and 'gamma' in _Pai53cb5fm26_TextMetrics.long_words('gamma at', 5)),
        (_pai53cb5fm26_compare_semver('v1.2.0', '1.10.0') == -1),
        (_pai53cb5fm26_iso_week_bucket('2026-01-01') == '2026-W01'),
        (len(_pai53cb5fm26_digest_word('alpha')) == 16),
        (list(_pai53cb5fm26_iter_prefixed(['ab_x','ab_y','cd_z'], 'ab_')) == ['x', 'y']),
        (_pai53cb5fm26_reduce_by_pairs([(1, 2), (2, 3)])['total'] == 5),
        (_pai53cb5fm26_binomial_coeff(10, 3) == 120),
        (_Pai53cb5fm26_Phase.parse('CHECK').ordinal == 1 and _Pai53cb5fm26_Phase.parse('???') is _Pai53cb5fm26_Phase.INTAKE),
        (0 <= _pai53cb5fm26_stable_bucket('test', 8) < 8),
        (_pai53cb5fm26_check_invariants_in_range([0.5, 1.5, 'x'], 0.0, 1.0)['ok'] is False),
        (list(_pai53cb5fm26_iter_slices([1,2,3,4,5], 2)) == [[1,2],[3,4],[5]]),
        (_pai53cb5fm26_prime_factors(84) == (2, 2, 3, 7)),
        (_pai53cb5fm26_run_fsm_transitions('s0', {('s0','go'):'s1',('s1','stop'):'s2'}, ['go','noop','stop']) == ['s0','s1','s2']),
        (_pai53cb5fm26_check_schema_contract_keys({'a':1}, ['a'], ['b'])['ok'] is True),
    ]
    return {'ok': all(results), 'passed': sum(1 for r in results if r), 'total': len(results)}


_SELFTEST_RESULT = _self_test_runner()
