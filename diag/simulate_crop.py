#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
"""Reproducible simulation of the S-8 timing statistic under the NULL
hypothesis (both classes drawn from the SAME distribution, interleaved at
random): how often does |t| exceed 4.5?

  simulate_crop.py [--trials N] [--samples N] [--seed S] [--json FILE]

It reimplements the official statistic of secp256k1/timing_test.go at the
approved commit exactly (welchT with n-1 variance; crop = keep values <= the
class's OWN keep-percentile s[int(n*keep)]; signed max-|t| over keep 0.5,
0.75, 0.9, 1; counterbalanced (t1 - t2) / 2) and the dudect variant that
crops both classes at ONE threshold taken from the pooled samples.

Distributions (all identical for both classes, so every |t| > 4.5 is false):
  unimodal       normal, 36000 ns +- 300
  bimodal-50/25/10/30  fast mode 36000 +- 300 ns plus a slow mode 40000 +- 300
                 ns holding 50 / 25 / 10 / 30 % of the samples (the first three
                 put the mode boundary exactly at a crop level)
  quantized      timer-like integers 30 or 31 ns (ties)
and two with a REAL difference (power: the fix must still detect them):
class a +10 ns on bimodal-25, and a tail leak (5 % of class a +300 ns, as
TestTimingDetectorTailLeak) on unimodal.
"""
import argparse
import json
import math

import numpy as np

KEEPS = (0.5, 0.75, 0.9, 1.0)


def welch(a, b):
    va, vb = a.var(ddof=1), b.var(ddof=1)
    d = math.sqrt(va / len(a) + vb / len(b))
    return (a.mean() - b.mean()) / d if d > 0 else (math.inf if a.mean() != b.mean() else 0.0)


def own_crop(x, keep):
    if keep >= 1:
        return x
    s = np.sort(x)
    return x[x <= s[int(len(s) * keep)]]


def max_abs(a, b, pooled):
    best = 0.0
    if pooled:
        s = np.sort(np.concatenate([a, b]))
    for keep in KEEPS:
        if keep >= 1:
            x, y = a, b
        elif pooled:
            lim = s[int(len(s) * keep)]
            x, y = a[a <= lim], b[b <= lim]
        else:
            x, y = own_crop(a, keep), own_crop(b, keep)
        t = welch(x, y)
        if abs(t) > abs(best):
            best = t
    return best


def draw(rng, dist, n):
    if dist == "unimodal":
        return rng.normal(36000, 300, n)
    if dist.startswith("bimodal"):
        slow = int(dist.split("-")[1]) / 100
        v = rng.normal(36000, 300, n)
        m = rng.random(n) < slow
        v[m] = rng.normal(40000, 300, m.sum())
        return v
    if dist == "quantized":
        return 30.0 + (rng.random(n) < 0.6)
    raise ValueError(dist)


def measurement(rng, dist, n, shift=0.0, tail=0.0):
    cls = rng.random(n) < 0.5  # random interleaving, as sampleClasses
    d = draw(rng, dist, n)
    a, b = d[~cls] + shift, d[cls]
    if tail:
        k = rng.random(len(a)) < 0.05
        a = a + np.where(k, tail, 0.0)
    return a, b


def run(dist, trials, n, seed, shift=0.0, tail=0.0):
    rng = np.random.default_rng(seed)
    own, pooled, half_own, half_pool = [], [], [], []
    for _ in range(trials):
        ta = measurement(rng, dist, n, shift, tail)
        tb = measurement(rng, dist, n, -shift, 0.0)  # counterbalanced order: the class roles swap
        if tail:  # swapped order: the leaking class is measured in the second position
            leaky, clean = measurement(rng, dist, n, 0.0, tail)
            tb = (clean, leaky)
        o1, o2 = max_abs(*ta, False), max_abs(*tb, False)
        p1, p2 = max_abs(*ta, True), max_abs(*tb, True)
        own += [o1, o2]
        pooled += [p1, p2]
        half_own.append((o1 - o2) / 2)
        half_pool.append((p1 - p2) / 2)
    f = lambda xs: sum(abs(x) > 4.5 for x in xs) / len(xs)
    return {
        "dist": dist + (f" (+{shift:g} ns on class a)" if shift else "") + (f" (tail leak +{tail:g} ns, 5%)" if tail else ""),
        "trials": trials, "samples": n,
        "rate_single_own": f(own), "rate_single_pooled": f(pooled),
        "rate_run_own": f(half_own), "rate_run_pooled": f(half_pool),
        "max_run_own": max(abs(x) for x in half_own), "max_run_pooled": max(abs(x) for x in half_pool),
        # P(NOISY) for one path: more than 1 of 10 control runs beyond 4.5
        "p_noisy_own": 1 - sum(math.comb(10, k) * f(half_own) ** k * (1 - f(half_own)) ** (10 - k) for k in (0, 1)),
        "p_noisy_pooled": 1 - sum(math.comb(10, k) * f(half_pool) ** k * (1 - f(half_pool)) ** (10 - k) for k in (0, 1)),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=200)
    ap.add_argument("--samples", type=int, default=200000)
    ap.add_argument("--seed", type=int, default=20261126)
    ap.add_argument("--json")
    ap.add_argument("--only", help="comma-separated distributions (null only)")
    a = ap.parse_args()
    out = []
    dists = ("unimodal", "bimodal-50", "bimodal-25", "bimodal-10", "bimodal-30", "quantized")
    for i, dist in enumerate(dists):
        if a.only and dist not in a.only.split(","):
            continue
        out.append(run(dist, a.trials, a.samples, a.seed + i))
    if not a.only:
        out.append(run("bimodal-25", max(a.trials // 4, 10), a.samples, a.seed + 99, shift=10.0))
        out.append(run("unimodal", max(a.trials // 4, 10), a.samples, a.seed + 98, tail=300.0))
    print(f"{'distribution (null unless noted)':38} {'run |t|>4.5 own':>16} {'pooled':>8} {'max own':>8} {'max pooled':>10} {'P(NOISY) own':>13} {'pooled':>8}")
    for r in out:
        print(f"{r['dist']:38} {r['rate_run_own']:16.3f} {r['rate_run_pooled']:8.3f} {r['max_run_own']:8.1f} {r['max_run_pooled']:10.1f} {r['p_noisy_own']:13.3f} {r['p_noisy_pooled']:8.3f}")
    if a.json:
        json.dump({"args": vars(a), "results": out}, open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
