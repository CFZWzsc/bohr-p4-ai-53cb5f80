"""Numerical, statistical and matrix analysis utilities (stdlib only)."""
from __future__ import annotations

import math
import random
from statistics import mean, median, pstdev


def _auxc_cb5f80s24_dot_product(u, v):
    return sum(a * b for a, b in zip(u or [], v or []))


def _auxc_cb5f80s24_l2_norm(vec):
    return math.sqrt(sum(x * x for x in (vec or [])))


def _auxc_cb5f80s24_matrix_mul(a, b):
    if not a or not b:
        return []
    bt = [list(col) for col in zip(*b)]
    return [[sum(x * y for x, y in zip(row, col)) for col in bt] for row in a]


def _auxc_cb5f80s24_matrix_transpose(m):
    if not m:
        return []
    width = min(len(r) for r in m)
    return [[m[i][j] for i in range(len(m))] for j in range(width)]


def _auxc_cb5f80s24_lu_determinant(mat):
    a = [list(map(float, row)) for row in (mat or [])]
    n = len(a)
    if n == 0 or any(len(r) != n for r in a):
        return 0.0
    det = 1.0
    for i in range(n):
        piv = max(range(i, n), key=lambda r: abs(a[r][i]))
        if abs(a[piv][i]) < 1e-12:
            return 0.0
        if piv != i:
            a[i], a[piv] = a[piv], a[i]
            det = -det
        det *= a[i][i]
        for r in range(i + 1, n):
            factor = a[r][i] / a[i][i]
            for c in range(i, n):
                a[r][c] -= factor * a[i][c]
    return round(det, 6)


def _auxc_cb5f80s24_linear_fit_slope_intercept(xs, ys):
    x = [float(v) for v in (xs or [])]
    y = [float(v) for v in (ys or [])]
    n = min(len(x), len(y))
    if n < 2:
        return {'slope': 0.0, 'intercept': (y[0] if y else 0.0)}
    mx, my = mean(x[:n]), mean(y[:n])
    denom = sum((xi - mx) ** 2 for xi in x[:n])
    if abs(denom) < 1e-12:
        return {'slope': 0.0, 'intercept': round(my, 6)}
    slope = sum((x[i] - mx) * (y[i] - my) for i in range(n)) / denom
    return {'slope': round(slope, 6), 'intercept': round(my - slope * mx, 6)}


def _auxc_cb5f80s24_pearson_corr(xs, ys):
    x, y = list(xs or []), list(ys or [])
    n = min(len(x), len(y))
    if n < 2:
        return 0.0
    mx, my = mean(x[:n]), mean(y[:n])
    num = sum((x[i] - mx) * (y[i] - my) for i in range(n))
    dx = math.sqrt(sum((x[i] - mx) ** 2 for i in range(n)))
    dy = math.sqrt(sum((y[i] - my) ** 2 for i in range(n)))
    return round(num / (dx * dy), 6) if dx and dy else 0.0


def _auxc_cb5f80s24_moving_average_ema(vals, alpha=0.2):
    xs = [float(v) for v in (vals or [])]
    if not xs:
        return []
    out = [xs[0]]
    a = min(1.0, max(0.0, float(alpha)))
    for v in xs[1:]:
        out.append(round(a * v + (1.0 - a) * out[-1], 6))
    return out


def _auxc_cb5f80s24_convolve_1d(signal, kernel):
    s = list(signal or [])
    k = list(kernel or [])
    if not s or not k:
        return []
    return [round(sum(s[i + j] * k[j] for j in range(len(k)) if 0 <= i + j < len(s)), 6) for i in range(len(s) - len(k) + 1)] if len(s) >= len(k) else []


def _auxc_cb5f80s24_autocorrelation_lag(vals, max_lag=5):
    xs = [float(v) for v in (vals or [])]
    if len(xs) < 2:
        return []
    mu = mean(xs)
    var = sum((v - mu) ** 2 for v in xs) or 1.0
    out = []
    for lag in range(1, min(max_lag, len(xs) - 1) + 1):
        cov = sum((xs[i] - mu) * (xs[i + lag] - mu) for i in range(len(xs) - lag))
        out.append(round(cov / var, 6))
    return out


def _auxc_cb5f80s24_poly_eval_horner(coeffs_desc, x):
    acc = 0.0
    for c in coeffs_desc or []:
        acc = acc * x + c
    return round(acc, 8)


def _auxc_cb5f80s24_bisect_root(func, lo, hi, iterations=40):
    a, b = float(lo), float(hi)
    fa = func(a)
    for _ in range(iterations):
        mid = 0.5 * (a + b)
        fm = func(mid)
        if abs(fm) < 1e-10 or abs(b - a) < 1e-10:
            return round(mid, 8)
        if (fa < 0) == (fm < 0):
            a, fa = mid, fm
        else:
            b = mid
    return round(0.5 * (a + b), 8)


def _auxc_cb5f80s24_trapezoidal_integral(func, a, b, steps=100):
    n = max(1, int(steps))
    dx = (float(b) - float(a)) / n
    total = 0.5 * (func(a) + func(b))
    for i in range(1, n):
        total += func(a + i * dx)
    return round(total * dx, 8)


def _auxc_cb5f80s24_shannon_entropy(probs):
    ent = 0.0
    for p in probs or []:
        if p and p > 0:
            ent -= p * math.log2(p)
    return round(ent, 6)


def _auxc_cb5f80s24_kl_divergence(p_dist, q_dist):
    kl = 0.0
    for p, q in zip(p_dist or [], q_dist or []):
        if p > 0 and q > 0:
            kl += p * math.log(p / q)
    return round(kl, 6)


def _auxc_cb5f80s24_sigmoid(x):
    if x >= 0:
        z = math.exp(-x)
        return round(1.0 / (1.0 + z), 8)
    z = math.exp(x)
    return round(z / (1.0 + z), 8)


def _auxc_cb5f80s24_kmeans_1d(values, k=3, iters=20):
    xs = sorted(float(v) for v in (values or []))
    if not xs:
        return []
    kk = min(max(1, int(k)), len(xs))
    centers = [xs[int(i * (len(xs) - 1) / max(1, kk - 1))] for i in range(kk)] if kk > 1 else [mean(xs)]
    for _ in range(iters):
        buckets = [[] for _ in range(kk)]
        for v in xs:
            nearest = min(range(kk), key=lambda j: abs(v - centers[j]))
            buckets[nearest].append(v)
        new_centers = [round(mean(b), 6) if b else centers[i] for i, b in enumerate(buckets)]
        if max(abs(a - b) for a, b in zip(centers, new_centers)) < 1e-7:
            centers = new_centers
            break
        centers = new_centers
    return sorted(centers)


def _auxc_cb5f80s24_linear_programming_grid_2d(a1, b1, c, a2, b2, d, obj_x, obj_y):
    best = None
    steps = 40
    for i in range(steps + 1):
        x = c * i / steps if c > 0 else 0.0
        for j in range(steps + 1):
            y = d * j / steps if d > 0 else 0.0
            if a1 * x + b1 * y <= a1 * c + b1 * d and a2 * x + b2 * y <= a2 * c + b2 * d:
                sc = obj_x * x + obj_y * y
                if best is None or sc > best[0]:
                    best = (round(sc, 4), round(x, 4), round(y, 4))
    return {'value': best[0], 'x': best[1], 'y': best[2]} if best else {'value': 0.0, 'x': 0.0, 'y': 0.0}


def _auxc_cb5f80s24_zscore_standardize(vals):
    xs = [float(v) for v in (vals or [])]
    if len(xs) < 2:
        return [0.0 for _ in xs]
    mu = mean(xs)
    sd = pstdev(xs)
    if sd == 0:
        return [0.0 for _ in xs]
    return [round((v - mu) / sd, 6) for v in xs]


def _auxc_cb5f80s24_median_absolute_deviation(vals):
    xs = [float(v) for v in (vals or [])]
    if not xs:
        return 0.0
    med = median(xs)
    return round(median([abs(v - med) for v in xs]), 6)


def _auxc_cb5f80s24_welford_running_stats(vals):
    n = 0
    mu = 0.0
    m2 = 0.0
    series = []
    for v in vals or []:
        n += 1
        delta = v - mu
        mu += delta / n
        m2 += delta * (v - mu)
        series.append(round(mu, 6))
    var = m2 / n if n else 0.0
    return {'n': n, 'mean': round(mu, 6), 'variance': round(var, 6), 'running_mean': series}


def _auxc_cb5f80s24_bayesian_binomial_posterior(successes, trials, prior_a=1.0, prior_b=1.0):
    n = max(0, int(trials))
    k = min(n, max(0, int(successes)))
    a = prior_a + k
    b = prior_b + (n - k)
    return {'alpha': a, 'beta': b, 'posterior_mean': round(a / (a + b), 6)}


def _auxc_cb5f80s24_seed_deterministic_permutation(items, seed=42):
    rng = random.Random(seed)
    arr = list(items or [])
    rng.shuffle(arr)
    return arr


def _auxc_cb5f80s24_sparse_coo_to_dense(rows, cols, data, shape):
    nr, nc = shape
    grid = [[0.0 for _ in range(nc)] for _ in range(nr)]
    for r, c, v in zip(rows or [], cols or [], data or []):
        if 0 <= r < nr and 0 <= c < nc:
            grid[r][c] += v
    return grid


def _auxc_cb5f80s24_vector_l1_distance(a, b):
    return round(sum(abs(x - y) for x, y in zip(a or [], b or [])), 6)


def _auxc_cb5f80s24_histogram_fixed_bins(vals, bin_start, bin_end, bins=10):
    n = max(1, int(bins))
    width = (float(bin_end) - float(bin_start)) / n
    counts = [0 for _ in range(n)]
    if width <= 0:
        return counts
    for v in vals or []:
        idx = int((v - bin_start) / width)
        if 0 <= idx < n:
            counts[idx] += 1
        elif idx == n and v == bin_end:
            counts[-1] += 1
    return counts


def _auxc_cb5f80s24_self_test_lib3():
    res = [
        _auxc_cb5f80s24_dot_product([1, 2], [3, 4]) == 11,
        abs(_auxc_cb5f80s24_l2_norm([3, 4]) - 5.0) < 1e-9,
        _auxc_cb5f80s24_matrix_mul([[1, 2]], [[3], [4]]) == [[11]],
        _auxc_cb5f80s24_matrix_transpose([[1, 2], [3, 4]]) == [[1, 3], [2, 4]],
        abs(_auxc_cb5f80s24_lu_determinant([[1, 2], [3, 4]]) - (-2.0)) < 1e-5,
        _auxc_cb5f80s24_linear_fit_slope_intercept([0, 1, 2], [1, 3, 5])['slope'] == 2.0,
        abs(_auxc_cb5f80s24_pearson_corr([1, 2, 3], [2, 4, 6]) - 1.0) < 1e-5,
        len(_auxc_cb5f80s24_moving_average_ema([1, 2, 3], 0.5)) == 3,
        _auxc_cb5f80s24_convolve_1d([1, 2, 3], [1, 1]) == [3, 5],
        len(_auxc_cb5f80s24_autocorrelation_lag([1, 2, 3, 4], 2)) == 2,
        _auxc_cb5f80s24_poly_eval_horner([1, 0, -1], 2) == 3.0,
        abs(_auxc_cb5f80s24_bisect_root(lambda x: x * x - 4, 0, 5) - 2.0) < 1e-6,
        abs(_auxc_cb5f80s24_trapezoidal_integral(lambda x: x, 0, 1, 50) - 0.5) < 1e-6,
        abs(_auxc_cb5f80s24_shannon_entropy([0.5, 0.5]) - 1.0) < 1e-6,
        _auxc_cb5f80s24_kl_divergence([0.5, 0.5], [0.5, 0.5]) == 0.0,
        abs(_auxc_cb5f80s24_sigmoid(0.0) - 0.5) < 1e-8,
        len(_auxc_cb5f80s24_kmeans_1d([1, 1.1, 10, 10.1], 2)) == 2,
        _auxc_cb5f80s24_zscore_standardize([1, 2, 3])[0] < 0,
        _auxc_cb5f80s24_median_absolute_deviation([1, 1, 2, 3, 100]) >= 0,
        _auxc_cb5f80s24_welford_running_stats([2, 4, 6])['mean'] == 4.0,
        _auxc_cb5f80s24_bayesian_binomial_posterior(3, 4)['posterior_mean'] == 0.666667,
        sorted(_auxc_cb5f80s24_seed_deterministic_permutation([1, 2, 3])) == [1, 2, 3],
        _auxc_cb5f80s24_sparse_coo_to_dense([0], [1], [5.0], (2, 2))[0][1] == 5.0,
        _auxc_cb5f80s24_vector_l1_distance([1, 5], [2, 1]) == 5.0,
        sum(_auxc_cb5f80s24_histogram_fixed_bins([0.5, 1.5, 9.5], 0, 10, 10)) == 3,
    ]
    return {'ok': all(res), 'passed': sum(1 for x in res if x), 'total': len(res)}

_AUXC_SELFTEST = _auxc_cb5f80s24_self_test_lib3()
