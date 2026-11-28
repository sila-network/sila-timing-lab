#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
"""Checks the false-FAIL bound of the S-8 dual rule (sila-core-primitives PR #7)
and the assumptions it rests on.

Rule (own-crop branch): FAIL needs all 10 test runs beyond |t| = 4.5 with
one sign AND at most 1 of 10 own-crop control runs beyond 4.5.

Derivation, under the null (no secret dependence), with a per-run
two-sided excursion rate q of the own-crop statistic:
  A1 sign symmetry:   P(run > 4.5) = P(run < -4.5) = q/2
  A2 independence:    the 10 test runs are independent; the 10 control
                      runs are independent; test and control independent
  A3 same rate:       test and control runs have the same q (both compare
                      identically distributed sets under the null)
  P(10 of one sign)  = 2 (q/2)^10                         (A1, A2)
  P(control quiet)   = (1-q)^10 + 10 q (1-q)^9            (A2, A3)
  P(false FAIL)      = 2 (q/2)^10 [(1-q)^10 + 10 q (1-q)^9]
which is maximised over q in (0, 1); its maximum is the per-path bound.

Part 1 computes the maximum exactly (fine grid + golden-section refinement).
Part 2 tests A1-A3 empirically on the null distributions where the
own-crop artifact is strongest (two-point, bimodal 50/50): sign balance,
the count of excursions per 10-run block against Binomial(10, q), and the
correlation between test and control excursions of the same repetition.

  verify_bound.py [--runs N] [--samples N] [--seed S]
"""
import argparse
import math

import numpy as np

KEEPS = (0.5, 0.75, 0.9, 1.0)


def f(q):
    return 2 * (q / 2) ** 10 * ((1 - q) ** 10 + 10 * q * (1 - q) ** 9)


def maximise():
    qs = np.linspace(1e-6, 1 - 1e-6, 200001)
    i = int(np.argmax([f(q) for q in qs]))
    lo, hi = qs[max(i - 1, 0)], qs[min(i + 1, len(qs) - 1)]
    g = (math.sqrt(5) - 1) / 2
    for _ in range(200):
        a, b = hi - g * (hi - lo), lo + g * (hi - lo)
        if f(a) > f(b):
            hi = b
        else:
            lo = a
    q = (lo + hi) / 2
    return q, f(q)


def welch(a, b):
    va, vb = a.var(ddof=1), b.var(ddof=1)
    d = math.sqrt(va / len(a) + vb / len(b))
    if d == 0:
        return 0.0 if a.mean() == b.mean() else math.copysign(math.inf, a.mean() - b.mean())
    return (a.mean() - b.mean()) / d


def own(a, b):
    best = 0.0
    sa, sb = np.sort(a), np.sort(b)
    for keep in KEEPS:
        x, y = (a, b) if keep >= 1 else (a[a <= sa[int(len(sa) * keep)]], b[b <= sb[int(len(sb) * keep)]])
        t = welch(x, y)
        if abs(t) > abs(best):
            best = t
    return best


def draw(rng, dist, n):
    if dist == "two-point":
        return 14560.0 + 7.5 * (rng.random(n) < 0.5)
    v = rng.normal(36000, 300, n)  # bimodal-50
    m = rng.random(n) < 0.5
    v[m] = rng.normal(40000, 300, m.sum())
    return v


def run(rng, dist, n):
    """One counterbalanced run value (t1 - t2) / 2 of identically distributed classes."""
    vals = []
    for _ in range(2):
        d = draw(rng, dist, n)
        c = rng.random(n) < 0.5
        vals.append(own(d[~c], d[c]))
    return (vals[0] - vals[1]) / 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1000, help="repetitions (each: one test run and one control run)")
    ap.add_argument("--samples", type=int, default=200000)
    ap.add_argument("--seed", type=int, default=20261129)
    a = ap.parse_args()
    q, m = maximise()
    print("== Part 1: P(false FAIL) = 2 (q/2)^10 [(1-q)^10 + 10 q (1-q)^9]")
    print(f"maximum {m:.4e} at q = {q:.4f}; per machine (4 paths, union bound) <= {4 * m:.2e}")
    for qq in (0.05, 0.2, 0.5, 0.546, 0.63, 0.75, 0.9):
        print(f"  q = {qq:5.3f}: old rule 2(q/2)^10 = {2 * (qq / 2) ** 10:.2e}; with quiet own control {f(qq):.2e}")
    print(f"\n== Part 2: assumptions on the null, {a.runs} repetitions x (test run + control run), {a.samples} samples")
    rng = np.random.default_rng(a.seed)
    for dist in ("two-point", "bimodal-50"):
        t = np.array([run(rng, dist, a.samples) for _ in range(a.runs)])
        c = np.array([run(rng, dist, a.samples) for _ in range(a.runs)])
        et, ec = np.abs(t) > 4.5, np.abs(c) > 4.5
        qt, qc = et.mean(), ec.mean()
        pos, neg = int(np.sum(t > 4.5) + np.sum(c > 4.5)), int(np.sum(t < -4.5) + np.sum(c < -4.5))
        # A1: sign balance (binomial test, normal approximation)
        z = (pos - neg) / math.sqrt(pos + neg) if pos + neg else 0.0
        # A2: blocks of 10 consecutive runs vs Binomial(10, q)
        qq = (qt + qc) / 2
        counts = np.concatenate([et.reshape(-1, 10).sum(1), ec.reshape(-1, 10).sum(1)])
        obs = np.bincount(counts, minlength=11)
        exp = np.array([math.comb(10, k) * qq ** k * (1 - qq) ** (10 - k) for k in range(11)]) * len(counts)
        # pool bins with expected < 5 at both ends
        o, e, acc_o, acc_e = [], [], 0, 0.0
        for k in range(11):
            acc_o += obs[k]
            acc_e += exp[k]
            if acc_e >= 5:
                o.append(acc_o)
                e.append(acc_e)
                acc_o, acc_e = 0, 0.0
        if acc_e > 0:
            o[-1] += acc_o
            e[-1] += acc_e
        chi2 = sum((oi - ei) ** 2 / ei for oi, ei in zip(o, e))
        dof = max(len(o) - 2, 1)
        # A3 and test/control independence
        corr = float(np.corrcoef(et.astype(float), ec.astype(float))[0, 1]) if et.std() and ec.std() else 0.0
        print(f"{dist:10} q test {qt:.3f} control {qc:.3f} | sign +{pos} -{neg} (z = {z:+.2f}) | "
              f"blocks vs Binomial(10, {qq:.3f}): chi2 = {chi2:.1f} on {dof} dof | corr(test, control excursions) = {corr:+.3f}")
        print(f"           P(false FAIL) at the measured q: {f(qq):.2e}")


if __name__ == "__main__":
    main()
