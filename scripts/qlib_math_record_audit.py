"""Reusable deterministic text/data quality algorithms (stdlib only, side-effect free)."""
from __future__ import annotations
import bisect
import collections
import hashlib
import heapq
import json
import math
import re
import statistics
from dataclasses import dataclass, field

def _auxqcb5f80s22_canonical_digest(payload, sort_keys=True):
    if payload is None:
        payload = {}
    if isinstance(payload, bytes):
        raw = payload
    else:
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=sort_keys, separators=(',', ':')).encode('utf-8')
    h = hashlib.sha256(raw).hexdigest()
    return {'bytes': len(raw), 'sha256': h, 'digest_prefix': h[:16]}

def _auxqcb5f80s22_token_histogram(text, min_len=2, stopwords=None):
    stop = set(stopwords or ('the', 'and', 'of', 'to', 'in', 'a', 'an', 'is', 'for'))
    counts = collections.Counter()
    for tok in re.findall('[A-Za-z0-9_]+', (text or '').lower()):
        if len(tok) >= min_len and tok not in stop:
            counts[tok] += 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return dict(ranked)

def _auxqcb5f80s22_ngram_jaccard(a_text, b_text, n=3):

    def grams(s):
        words = re.findall('[A-Za-z0-9]+', (s or '').lower())
        if len(words) < n:
            return {tuple(words)} if words else set()
        return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}
    (ga, gb) = (grams(a_text), grams(b_text))
    if not ga and (not gb):
        return 1.0
    union = ga | gb
    return round(len(ga & gb) / max(1, len(union)), 6)

def _auxqcb5f80s22_merge_intervals(intervals):
    cleaned = []
    for iv in intervals or []:
        if len(iv) < 2:
            continue
        (lo, hi) = (int(iv[0]), int(iv[1]))
        if lo > hi:
            (lo, hi) = (hi, lo)
        cleaned.append((lo, hi))
    if not cleaned:
        return []
    cleaned.sort()
    out = [list(cleaned[0])]
    for (lo, hi) in cleaned[1:]:
        if lo <= out[-1][1]:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return [tuple(x) for x in out]

def _auxqcb5f80s22_banded_levenshtein(s1, s2, band=12):
    if s1 == s2:
        return 0
    (n, m) = (len(s1 or ''), len(s2 or ''))
    if abs(n - m) > band:
        return abs(n - m)
    prev = list(range(m + 1))
    for i in range(1, n + 1):
        cur = [i] + [0] * m
        lo = max(1, i - band)
        hi = min(m, i + band)
        for j in range(lo, hi + 1):
            cost = 0 if s1[i - 1] == s2[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev = cur
    return prev[m]

def _auxqcb5f80s22_topological_order(nodes, edges):
    adj = {n: [] for n in nodes}
    indeg = {n: 0 for n in nodes}
    for (u, v) in edges or []:
        if u in adj and v in adj and (v not in adj[u]):
            adj[u].append(v)
            indeg[v] += 1
    queue = sorted([n for (n, d) in indeg.items() if d == 0])
    order = []
    while queue:
        u = queue.pop(0)
        order.append(u)
        for v in sorted(adj[u]):
            indeg[v] -= 1
            if indeg[v] == 0:
                bisect.insort(queue, v)
    remaining = sorted([n for n in nodes if n not in order])
    return {'order': order, 'cyclic_remainder': remaining, 'acyclic': not remaining}

def _auxqcb5f80s22_kahn_depths(nodes, edges):
    parents = {n: set() for n in nodes}
    for (u, v) in edges or []:
        if v in parents and u in parents:
            parents[v].add(u)
    memo = {}

    def depth(n, visiting):
        if n in memo:
            return memo[n]
        if n in visiting:
            return 0
        visiting.add(n)
        best = 0
        for p in parents.get(n, ()):
            cand = depth(p, visiting) + 1
            if cand > best:
                best = cand
        visiting.discard(n)
        memo[n] = best
        return best
    return {n: depth(n, set()) for n in sorted(nodes)}

def _auxqcb5f80s22_bm25_rank(query_terms, docs, k1=1.5, b=0.75):
    if not docs:
        return []
    lengths = [max(1, len(d)) for d in docs]
    avgdl = sum(lengths) / float(len(lengths))
    df = collections.Counter()
    for d in docs:
        for t in set(d):
            df[t] += 1
    n_docs = len(docs)
    scores = []
    for (idx, d) in enumerate(docs):
        tf = collections.Counter(d)
        s = 0.0
        for q in query_terms:
            if q not in tf:
                continue
            idf = math.log(1.0 + (n_docs - df[q] + 0.5) / (df[q] + 0.5))
            num = tf[q] * (k1 + 1.0)
            den = tf[q] + k1 * (1.0 - b + b * lengths[idx] / avgdl)
            s += idf * num / den
        scores.append((idx, round(s, 6)))
    scores.sort(key=lambda x: (-x[1], x[0]))
    return scores

def _auxqcb5f80s22_cosine_counters(c1, c2):
    keys = set(c1 or {}) | set(c2 or {})
    dot = sum((c1.get(k, 0) * c2.get(k, 0) for k in keys))
    na = math.sqrt(sum((v * v for v in (c1 or {}).values())))
    nb = math.sqrt(sum((v * v for v in (c2 or {}).values())))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return round(dot / (na * nb), 6)

def _auxqcb5f80s22_percentiles(values):
    xs = sorted((float(v) for v in values or [] if v is not None))
    if not xs:
        return {'count': 0, 'p50': None, 'p90': None, 'mean': None}

    def pct(p):
        pos = (len(xs) - 1) * p
        lo = int(math.floor(pos))
        hi = min(len(xs) - 1, lo + 1)
        frac = pos - lo
        return round(xs[lo] * (1.0 - frac) + xs[hi] * frac, 6)
    return {'count': len(xs), 'p50': pct(0.5), 'p90': pct(0.9), 'mean': round(statistics.mean(xs), 6)}

def _auxqcb5f80s22_precision_recall_f1(pred_items, gold_items):
    (ps, gs) = (set(pred_items or []), set(gold_items or []))
    tp = len(ps & gs)
    prec = tp / len(ps) if ps else 0.0
    rec = tp / len(gs) if gs else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {'tp': tp, 'fp': len(ps - gs), 'fn': len(gs - ps), 'precision': round(prec, 4), 'recall': round(rec, 4), 'f1': round(f1, 4)}

def _auxqcb5f80s22_set_cover(universe_items, candidate_sets):
    universe = set(universe_items or [])
    uncovered = set(universe)
    chosen = []
    pool = [(i, set(s)) for (i, s) in enumerate(candidate_sets or [])]
    while uncovered and pool:
        (best_i, best_cov) = max(pool, key=lambda item: (len(item[1] & uncovered), -item[0]))
        gain = best_cov & uncovered
        if not gain:
            break
        chosen.append(best_i)
        uncovered -= gain
        pool = [it for it in pool if it[0] != best_i]
    return {'chosen_indices': sorted(chosen), 'uncovered_count': len(uncovered), 'full_cover': not uncovered}

def _auxqcb5f80s22_json_pointer_get(doc, pointer):
    if pointer in ('', None):
        return doc
    cur = doc
    for raw_tok in str(pointer).lstrip('/').split('/'):
        tok = raw_tok.replace('~1', '/').replace('~0', '~')
        if isinstance(cur, dict) and tok in cur:
            cur = cur[tok]
        elif isinstance(cur, list):
            try:
                cur = cur[int(tok)]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return cur

def _auxqcb5f80s22_flatten_mapping(mapping, sep='.'):
    flat = {}
    stack = [('', mapping)]
    while stack:
        (prefix, cur) = stack.pop()
        if isinstance(cur, dict) and cur:
            for k in reversed(list(cur.keys())):
                nk = f'{prefix}{sep}{k}' if prefix else str(k)
                stack.append((nk, cur[k]))
        else:
            flat[prefix] = cur
    return flat

def _auxqcb5f80s22_deep_merge(base, overlay):
    if not isinstance(base, dict) or not isinstance(overlay, dict):
        return overlay if overlay is not None else base
    out = dict(base)
    for (k, v) in overlay.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _auxqcb5f80s22_deep_merge(out[k], v)
        else:
            out[k] = v
    return out

def _auxqcb5f80s22_stable_weighted_sample(items, weight_key, count, seed=17):
    scored = []
    for (idx, it) in enumerate(items or []):
        w = max(0.001, float(it.get(weight_key, 1.0)) if isinstance(it, dict) else 1.0)
        h = hashlib.md5(f'{seed}:{idx}'.encode('utf-8')).hexdigest()
        u = (int(h[:8], 16) + 1) / float(4294967295 + 2)
        scored.append((-math.log(u) / w, idx, it))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [it for (_s, _i, it) in scored[:max(0, count)]]

def _auxqcb5f80s22_find_verbatim_anchor(haystack, needle, window=200):
    text = haystack or ''
    q = (needle or '').strip()
    if not q:
        return {'found': False, 'offset': -1, 'context': ''}
    pos = text.find(q)
    if pos < 0:
        norm_q = re.sub('\\s+', ' ', q)
        norm_text = re.sub('\\s+', ' ', text)
        npos = norm_text.find(norm_q)
        return {'found': npos >= 0, 'offset': npos, 'normalized_match': True}
    lo = max(0, pos - window // 2)
    hi = min(len(text), pos + len(q) + window // 2)
    return {'found': True, 'offset': pos, 'normalized_match': False, 'context': text[lo:hi]}

def _auxqcb5f80s22_chunk_text_words(text, max_chars=800, overlap=80):
    words = (text or '').split()
    chunks = []
    cur = []
    cur_len = 0
    for w in words:
        if cur and cur_len + len(w) + 1 > max_chars:
            chunks.append(' '.join(cur))
            tail = []
            tlen = 0
            for tw in reversed(cur):
                if tlen + len(tw) + 1 > overlap:
                    break
                tail.append(tw)
                tlen += len(tw) + 1
            cur = list(reversed(tail))
            cur_len = sum((len(x) + 1 for x in cur))
        cur.append(w)
        cur_len += len(w) + 1
    if cur:
        chunks.append(' '.join(cur))
    return chunks

def _auxqcb5f80s22_parse_markdown_table(md_text):
    rows = []
    for ln in (md_text or '').splitlines():
        s = ln.strip()
        if not s.startswith('|') or not s.endswith('|'):
            continue
        cells = [c.strip() for c in s.strip('|').split('|')]
        if all((re.fullmatch(':?-{2,}:?', c or '') for c in cells)):
            continue
        rows.append(cells)
    if not rows:
        return {'headers': [], 'records': []}
    headers = rows[0]
    recs = []
    for r in rows[1:]:
        padded = list(r) + [''] * max(0, len(headers) - len(r))
        recs.append(dict(zip(headers, padded[:len(headers)])))
    return {'headers': headers, 'records': recs}

def _auxqcb5f80s22_validate_records_schema(records, required_fields, type_map=None):
    issues = []
    tmap = type_map or {}
    for (i, rec) in enumerate(records or []):
        if not isinstance(rec, dict):
            issues.append({'index': i, 'kind': 'not_object'})
            continue
        for f in required_fields or []:
            if f not in rec or rec[f] in (None, ''):
                issues.append({'index': i, 'kind': 'missing_field', 'field': f})
        for (f, typ) in tmap.items():
            if f in rec and rec[f] is not None and (not isinstance(rec[f], typ)):
                issues.append({'index': i, 'kind': 'wrong_type', 'field': f})
    return {'ok': not issues, 'issue_count': len(issues), 'issues': issues[:50]}

def _auxqcb5f80s22_rolling_hash_ring(tokens, modulus=1000003, base=131):
    vals = []
    cur = 0
    for t in tokens or []:
        for ch in str(t):
            cur = (cur * base + ord(ch)) % modulus
        vals.append(cur)
    return vals

def _auxqcb5f80s22_group_by_key(rows, key):
    grouped = collections.defaultdict(list)
    for r in rows or []:
        if isinstance(r, dict):
            grouped[str(r.get(key))].append(r)
    return {k: grouped[k] for k in sorted(grouped)}

def _auxqcb5f80s22_bipartite_greedy_match(left_items, right_items, score_fn):
    edges = []
    for li in left_items or []:
        for ri in right_items or []:
            sc = float(score_fn(li, ri))
            if sc > 0:
                edges.append((sc, str(li), str(ri)))
    edges.sort(key=lambda e: (-e[0], e[1], e[2]))
    (used_l, used_r, pairs) = (set(), set(), [])
    for (sc, ls, rs) in edges:
        if ls not in used_l and rs not in used_r:
            used_l.add(ls)
            used_r.add(rs)
            pairs.append((ls, rs, round(sc, 4)))
    return pairs

def _auxqcb5f80s22_confusion_counts(y_true, y_pred, labels):
    out = {str(l): {str(m): 0 for m in labels} for l in labels}
    for (t, p) in zip(y_true or [], y_pred or []):
        (ts, ps) = (str(t), str(p))
        if ts in out and ps in out[ts]:
            out[ts][ps] += 1
    return out

def _auxqcb5f80s22_softmax_stable(logits):
    xs = [float(x) for x in logits or []]
    if not xs:
        return []
    mx = max(xs)
    exps = [math.exp(x - mx) for x in xs]
    tot = sum(exps) or 1.0
    return [round(e / tot, 6) for e in exps]

def _auxqcb5f80s22_prefix_sums(nums):
    out = []
    acc = 0
    for n in nums or []:
        acc += n
        out.append(acc)
    return out

def _auxqcb5f80s22_inverted_index(docs):
    idx = collections.defaultdict(set)
    for (did, text) in (docs or {}).items():
        for tok in set(re.findall('[A-Za-z0-9]+', (text or '').lower())):
            idx[tok].add(str(did))
    return {t: sorted(idx[t]) for t in sorted(idx)}

def _auxqcb5f80s22_boolean_query_docs(index, query):
    must = [t for t in re.findall('\\+[A-Za-z0-9]+', query or '')]
    plain = re.findall('(?<!\\+)[A-Za-z0-9]{2,}', query or '')
    sets = [set(index.get(t.lstrip('+').lower(), [])) for t in must]
    if sets:
        res = set.intersection(*sets) if len(sets) > 1 else sets[0]
    else:
        res = set()
    for p in plain:
        res |= set(index.get(p.lower(), []))
    return sorted(res)

def _auxqcb5f80s22_dedup_preserve_order(seq, key=None):
    seen = set()
    out = []
    for (i, x) in enumerate(seq or []):
        k = key(x) if callable(key) else x.get(key) if isinstance(x, dict) and key else x
        sk = json.dumps(k, sort_keys=True, default=str, separators=(',', ':')) if isinstance(k, (dict, list)) else str(k)
        if sk not in seen:
            seen.add(sk)
            out.append(x)
    return out

def _auxqcb5f80s22_haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0088
    (p1, p2) = (math.radians(lat1), math.radians(lat2))
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(min(1.0, math.sqrt(a))), 3)

class _AuxQcb5f80s22DisjointSet:

    def __init__(self, items=None):
        self.parent = {}
        self.rank = {}
        for it in items or []:
            self.add(it)

    def add(self, x):
        if x not in self.parent:
            self.parent[x] = x
            self.rank[x] = 0

    def find(self, x):
        self.add(x)
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        cur = x
        while self.parent[cur] != root:
            nxt = self.parent[cur]
            self.parent[cur] = root
            cur = nxt
        return root

    def union(self, a, b):
        (ra, rb) = (self.find(a), self.find(b))
        if ra == rb:
            return False
        if self.rank[ra] < self.rank[rb]:
            (ra, rb) = (rb, ra)
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1
        return True

    def components(self):
        groups = collections.defaultdict(list)
        for x in list(self.parent):
            groups[self.find(x)].append(x)
        return [sorted(g) for g in groups.values()]

class _AuxQcb5f80s22BoundedPriorityQueue:

    def __init__(self, capacity=64):
        self.capacity = max(1, int(capacity))
        self._heap = []

    def offer(self, priority, item_id, payload=None):
        entry = (-float(priority), str(item_id), payload)
        if len(self._heap) < self.capacity:
            heapq.heappush(self._heap, entry)
            return True
        if entry[0] < self._heap[0][0] or (entry[0] == self._heap[0][0] and entry[1] > self._heap[0][1]):
            heapq.heapreplace(self._heap, entry)
            return True
        return False

    def drain_sorted(self):
        ordered = sorted(self._heap, key=lambda e: (e[0], e[1]))
        return [{'priority': -e[0], 'item_id': e[1], 'payload': e[2]} for e in ordered]

@dataclass
class _AuxQcb5f80s22SlidingBudget:
    total_limit: int
    used: int = 0
    history: list = field(default_factory=list)

    def try_spend(self, amount, label=''):
        amt = max(0, int(amount))
        if self.used + amt > self.total_limit:
            self.history.append((label, -1))
            return False
        self.used += amt
        self.history.append((label, amt))
        return True

    def remaining_ratio(self):
        if self.total_limit <= 0:
            return 0.0
        return round(max(0, self.total_limit - self.used) / float(self.total_limit), 6)

def _auxqcb5f80s22_self_check_suite():
    checks = []
    checks.append(_auxqcb5f80s22_canonical_digest({'b': 2, 'a': 1})['bytes'] > 0)
    checks.append(_auxqcb5f80s22_token_histogram('alpha beta alpha gamma', min_len=3)['alpha'] == 2)
    checks.append(_auxqcb5f80s22_ngram_jaccard('one two three', 'one two three') == 1.0)
    checks.append(_auxqcb5f80s22_merge_intervals([(1, 3), (2, 5), (8, 9)]) == [(1, 5), (8, 9)])
    checks.append(_auxqcb5f80s22_banded_levenshtein('kitten', 'sitting') == 3)
    topo = _auxqcb5f80s22_topological_order(['a', 'b'], [('a', 'b')])
    checks.append(topo['acyclic'] and topo['order'] == ['a', 'b'])
    checks.append(_auxqcb5f80s22_kahn_depths(['a', 'b'], [('a', 'b')])['b'] == 1)
    checks.append(len(_auxqcb5f80s22_bm25_rank(['alpha'], [['alpha', 'beta'], ['gamma']])) == 2)
    checks.append(abs(_auxqcb5f80s22_cosine_counters({'x': 1}, {'x': 2}) - 1.0) < 1e-06)
    checks.append(_auxqcb5f80s22_percentiles([1, 2, 3, 4])['p50'] == 2.5)
    checks.append(_auxqcb5f80s22_precision_recall_f1({'a'}, {'a'})['f1'] == 1.0)
    checks.append(_auxqcb5f80s22_set_cover({1, 2}, [{1}, {2}])['full_cover'])
    checks.append(_auxqcb5f80s22_json_pointer_get({'a': [{'b': 7}]}, '/a/0/b') == 7)
    checks.append(_auxqcb5f80s22_flatten_mapping({'x': {'y': 3}})['x.y'] == 3)
    checks.append(_auxqcb5f80s22_deep_merge({'a': 1}, {'b': 2}) == {'a': 1, 'b': 2})
    checks.append(len(_auxqcb5f80s22_stable_weighted_sample([{'w': 1}, {'w': 2}], 'w', 1)) == 1)
    checks.append(_auxqcb5f80s22_find_verbatim_anchor('hello world', 'world')['found'])
    checks.append(len(_auxqcb5f80s22_chunk_text_words('word ' * 100, max_chars=50)) > 1)
    checks.append(_auxqcb5f80s22_parse_markdown_table('| a | b |\n|---|---|\n| 1 | 2 |')['records'][0]['b'] == '2')
    checks.append(_auxqcb5f80s22_validate_records_schema([{'a': 1}], ['a'], {'a': int})['ok'])
    checks.append(len(_auxqcb5f80s22_rolling_hash_ring(['a', 'b'])) == 2)
    checks.append(_auxqcb5f80s22_group_by_key([{'k': 'u'}, {'k': 'v'}], 'k')['u'][0]['k'] == 'u')
    ds = _AuxQcb5f80s22DisjointSet(['a', 'b'])
    ds.union('a', 'b')
    checks.append(len(ds.components()) == 1)
    pq = _AuxQcb5f80s22BoundedPriorityQueue(2)
    pq.offer(1.0, 'x', {'v': 1})
    checks.append(pq.drain_sorted()[0]['item_id'] == 'x')
    sb = _AuxQcb5f80s22SlidingBudget(10)
    checks.append(sb.try_spend(4, 'test') and sb.remaining_ratio() == 0.6)
    return {'ok': all(checks), 'passed': sum((1 for c in checks if c)), 'total': len(checks)}
_AUXQ_SELFTEST_REPORT = _auxqcb5f80s22_self_check_suite()
