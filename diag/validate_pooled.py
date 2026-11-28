#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
"""Statistical validation of the pooled-crop fix for the S-8 timing statistic.

  validate_pooled.py [--samples N] [--null-trials N] [--power-trials N] [--seed S] [--json FILE]

Reimplements the S-8 statistic exactly (welchT with n-1 variance; signed
max-|t| over keep 0.5/0.75/0.9/1; counterbalanced run value (t1 - t2) / 2;
verdicts: FAIL = all 10 runs beyond 4.5 with one sign; NOISY = more than 1
of 10 control runs beyond 4.5) with both crops:
  own    = each class at its own percentile (approved commit 75939d59)
  pooled = one threshold from both classes together (proposed fix)

Part 1, NULL (identical classes): per-run false rate of |t| > 4.5 and
P(NOISY) for a path, on unimodal, bimodal, heavy-tailed and quantised
(arm64-like 7.5 ns timer ticks) timings.
Part 2, POWER (real leaks, incl. small and rare): per-run rate of
|t| > 4.5 in the leak's direction q, and P(FAIL) = q^10 (10 runs, one sign).
Whatever "own" detects beyond "pooled" is compared with own's NULL rate on
the same base distribution: detection that also happens without a leak is
not power.

Part 3, the ADOPTED RULE ("dual", sila-core-primitives PR #7): FAIL if the
pooled statistic has all 10 runs beyond 4.5 with one sign, or the own-crop
statistic does AND its own control is quiet (<= 1 of 10 beyond; otherwise
INCONCLUSIVE); NOISY judged on the pooled control. Under the null:
P(false FAIL) = 2 (r_own/2)^10 P(Bin(10, r_own) <= 1) + 2 (r_pooled/2)^10
and P(false NOISY) from r_pooled; with a leak: P(FAIL) >= q_pooled^10 and
>= q_own^10 x P(own control quiet).
"""
import argparse
import json
import math

import numpy as np

KEEPS = (0.5, 0.75, 0.9, 1.0)


def welch(a, b):
    va, vb = a.var(ddof=1), b.var(ddof=1)
    d = math.sqrt(va / len(a) + vb / len(b))
    if d == 0:
        return 0.0 if a.mean() == b.mean() else math.copysign(math.inf, a.mean() - b.mean())
    return (a.mean() - b.mean()) / d


def max_abs(a, b, pooled):
    best = 0.0
    if pooled:
        s = np.sort(np.concatenate([a, b]))
    else:
        sa, sb = np.sort(a), np.sort(b)
    for keep in KEEPS:
        if keep >= 1:
            x, y = a, b
        elif pooled:
            lim = s[int(len(s) * keep)]
            x, y = a[a <= lim], b[b <= lim]
        else:
            x, y = a[a <= sa[int(len(sa) * keep)]], b[b <= sb[int(len(sb) * keep)]]
        t = welch(x, y)
        if abs(t) > abs(best):
            best = t
    return best


def base(rng, dist, n):
    if dist == "unimodal":
        return rng.normal(36000, 300, n)
    if dist == "bimodal-50":
        v = rng.normal(36000, 300, n)
        m = rng.random(n) < 0.5
        v[m] = rng.normal(40000, 300, m.sum())
        return v
    if dist == "bimodal-25":
        v = rng.normal(36000, 300, n)
        m = rng.random(n) < 0.25
        v[m] = rng.normal(40000, 300, m.sum())
        return v
    if dist == "heavy-tail":  # interrupts: 2 % of samples +5..50 us
        v = rng.normal(36000, 300, n)
        m = rng.random(n) < 0.02
        v[m] += rng.uniform(5000, 50000, m.sum())
        return v
    if dist == "two-point":  # discrete timing: two values one 7.5 ns tick apart, 50/50
        return 14560.0 + 7.5 * (rng.random(n) < 0.5)
    if dist == "ticks-7.5ns":  # arm64-like timer: quantised in one() AFTER any leak
        return rng.normal(14560, 40, n)
    raise ValueError(dist)


def leak(rng, a, kind, size, frac):
    """Apply a leak to class a (one class only)."""
    if kind == "shift":
        return a + size
    m = rng.random(len(a)) < frac
    if kind == "rare-slow":
        return a + np.where(m, size, 0.0)
    if kind == "rare-fast":
        return a - np.where(m, size, 0.0)
    raise ValueError(kind)


def one(rng, dist, n, kind=None, size=0.0, frac=0.0, leak_first=True):
    d = base(rng, dist, n)
    cls = rng.random(n) < 0.5
    x, y = d[~cls], d[cls]
    if kind:
        if leak_first:
            x = leak(rng, x, kind, size, frac)
        else:
            y = leak(rng, y, kind, size, frac)
    if dist == "ticks-7.5ns":  # the timer quantises the (possibly delayed) time
        x, y = np.round(x / 7.5) * 7.5, np.round(y / 7.5) * 7.5
    return x, y


def runs(rng, dist, n, trials, kind=None, size=0.0, frac=0.0):
    """Counterbalanced run values (t(leaky, clean) - t(clean, leaky)) / 2 for both crops."""
    own, pooled = [], []
    for _ in range(trials):
        a1, b1 = one(rng, dist, n, kind, size, frac, leak_first=True)
        a2, b2 = one(rng, dist, n, kind, size, frac, leak_first=False)
        own.append((max_abs(a1, b1, False) - max_abs(a2, b2, False)) / 2)
        pooled.append((max_abs(a1, b1, True) - max_abs(a2, b2, True)) / 2)
    return np.array(own), np.array(pooled)


def p_noisy(r):
    return 1 - sum(math.comb(10, k) * r ** k * (1 - r) ** (10 - k) for k in (0, 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", type=int, default=200000)
    ap.add_argument("--null-trials", type=int, default=1000)
    ap.add_argument("--power-trials", type=int, default=100)
    ap.add_argument("--seed", type=int, default=20261128)
    ap.add_argument("--json")
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)
    res = {"args": vars(a), "null": [], "power": []}
    print(f"== NULL (identical classes), {a.samples} samples per measurement, {a.null_trials} runs each")
    print(f"{'distribution':14} {'own: runs>4.5':>14} {'P(NOISY)':>9} {'max|t|':>7} | {'pooled: runs>4.5':>17} {'95% upper':>10} {'P(NOISY)':>9} {'max|t|':>7}")
    nullrate = {}
    for dist in ("unimodal", "bimodal-50", "bimodal-25", "heavy-tail", "ticks-7.5ns", "two-point"):
        o, p = runs(rng, dist, a.samples, a.null_trials)
        ro, rp = float(np.mean(np.abs(o) > 4.5)), float(np.mean(np.abs(p) > 4.5))
        k = int(np.sum(np.abs(p) > 4.5))
        upper = (3.0 if k == 0 else k + 2 * math.sqrt(k)) / a.null_trials  # rule of three / ~95 %
        nullrate[dist] = (ro, rp, upper)
        res["null"].append({"dist": dist, "own_rate": ro, "own_p_noisy": p_noisy(ro), "own_max": float(np.max(np.abs(o))),
                            "pooled_rate": rp, "pooled_rate_95_upper": upper, "pooled_p_noisy_upper": p_noisy(upper),
                            "pooled_max": float(np.max(np.abs(p)))})
        print(f"{dist:14} {ro:14.4f} {p_noisy(ro):9.4f} {np.max(np.abs(o)):7.1f} | {rp:17.4f} {upper:10.4f} {p_noisy(upper):9.4f} {np.max(np.abs(p)):7.1f}")
    print(f"\n== POWER (real leaks), {a.power_trials} runs each: q = runs with t > 4.5 in the leak's direction; P(FAIL) = q^10")
    print(f"{'leak':44} {'own q':>7} {'own P(FAIL)':>11} | {'pooled q':>8} {'pooled P(FAIL)':>14} | {'own null rate':>13}  (dual: own branch also needs its control quiet, P = (1-r)^10 + 10 r (1-r)^9 for the null rate r)")
    cases = [
        ("unimodal", "shift", 2, 0), ("unimodal", "shift", 3, 0), ("unimodal", "shift", 5, 0), ("unimodal", "shift", 10, 0),
        ("bimodal-25", "shift", 3, 0), ("bimodal-25", "shift", 5, 0), ("bimodal-25", "shift", 10, 0),
        ("ticks-7.5ns", "shift", 1, 0), ("ticks-7.5ns", "shift", 2, 0),
        ("heavy-tail", "shift", 5, 0), ("heavy-tail", "shift", 10, 0),
        ("unimodal", "rare-slow", 300, 0.05), ("unimodal", "rare-slow", 300, 0.01), ("unimodal", "rare-slow", 1000, 0.01),
        ("unimodal", "rare-slow", 3000, 0.001), ("unimodal", "rare-slow", 10000, 0.001),
        ("unimodal", "rare-fast", 300, 0.05), ("unimodal", "rare-fast", 300, 0.01), ("unimodal", "rare-fast", 1000, 0.01),
        ("bimodal-25", "rare-slow", 1000, 0.01), ("heavy-tail", "rare-slow", 1000, 0.01),
    ]
    for dist, kind, size, frac in cases:
        o, p = runs(rng, dist, a.samples, a.power_trials, kind, size, frac)
        sign = 1.0 if kind in ("shift", "rare-slow") else -1.0
        qo, qp = float(np.mean(sign * o > 4.5)), float(np.mean(sign * p > 4.5))
        name = f"{dist} {kind} {size} ns" + (f" x {frac * 100:g} %" if frac else "")
        res["power"].append({"case": name, "own_q": qo, "own_p_fail": qo ** 10, "pooled_q": qp, "pooled_p_fail": qp ** 10,
                             "own_null_rate": nullrate[dist][0], "dual_p_fail_lower": max(qo ** 10, qp ** 10)})
        print(f"{name:44} {qo:7.2f} {qo ** 10:11.3f} | {qp:8.2f} {qp ** 10:14.3f} | {nullrate[dist][0]:13.4f}")
    print("\n== ADOPTED RULE (dual) under the NULL: pooled FAIL, or own-crop FAIL with a quiet own-crop control; NOISY on pooled control")
    print(f"{'distribution':14} {'P(false FAIL)':>14} {'P(false NOISY) (95% upper)':>27} | {'old rule P(false NOISY)':>24}")
    res["dual_null"] = []
    for dist, (ro, rp, up) in nullrate.items():
        quiet_own = (1 - ro) ** 10 + 10 * ro * (1 - ro) ** 9
        pf = 2 * (ro / 2) ** 10 * quiet_own + 2 * (max(rp, up) / 2) ** 10
        res["dual_null"].append({"dist": dist, "p_false_fail": pf, "p_false_noisy_upper": p_noisy(up), "old_p_false_noisy": p_noisy(ro)})
        print(f"{dist:14} {pf:14.2e} {p_noisy(up):27.4f} | {p_noisy(ro):24.4f}")
    if a.json:
        json.dump(res, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
