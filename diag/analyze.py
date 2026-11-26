#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
"""Summarises diag_timing_test.go output (JSON lines), per machine/op/harness:

  analyze.py <label>=<file.jsonl> [...]   [--md FILE]

For every measurement (one half) it compares the OFFICIAL statistic (each
class cropped at its own percentile) with the POOLED one (one threshold for
both classes, as dudect), on the same samples. Per repetition it forms the
official counterbalanced value (t1 - t2) / 2 for test, control and A/A, and
the official verdict rule: NOISY if more than 1 run in 10 (here: more than
10 % of the runs) has |control| > 4.5.
For every official |t| > 4.5 it reports which crop level produced it and how
far the kept fractions of the two classes differ (the mode-boundary
signature: identical data, different kept shares).
"""
import json
import sys
from collections import defaultdict

KEEPS = (0.5, 0.75, 0.9, 1.0)


def load(spec):
    label, path = spec.split("=", 1)
    return label, [json.loads(l) for l in open(path) if l.strip()]


def summarise(label, recs):
    rows, notes = [], []
    groups = defaultdict(list)
    for r in recs:
        groups[(r["Op"], r["Variant"])].append(r)
    for (op, var), rr in sorted(groups.items()):
        by = defaultdict(dict)
        for r in rr:
            by[r["Rep"]][r["Cmp"]] = r
        def comp(key, a, b):
            v = []
            for rep in by.values():
                if a in rep and b in rep:
                    v.append((rep[a][key] - rep[b][key]) / 2)
            return v
        out = {"machine": label, "op": op, "harness": var, "reps": len(by)}
        for key, tag in (("T", "official"), ("TPooled", "pooled")):
            ts = comp(key, "test a,b", "test b,a")
            cs = comp(key, "control c,b", "control b,c")
            aa = comp(key, "AA b,b #1", "AA b,b #2")
            singles = [r[key] for r in rr]
            out[tag] = {
                "halves_over": sum(abs(x) > 4.5 for x in singles), "halves": len(singles),
                "max_half": max(abs(x) for x in singles),
                "control_runs_over": sum(abs(x) > 4.5 for x in cs),
                "test_runs_over": sum(abs(x) > 4.5 for x in ts),
                "aa_runs_over": sum(abs(x) > 4.5 for x in aa),
                "max_control": max(abs(x) for x in cs) if cs else 0,
                "max_aa": max(abs(x) for x in aa) if aa else 0,
                "noisy": sum(abs(x) > 4.5 for x in cs) > len(cs) / 10,
                "test": [round(x, 2) for x in ts], "control": [round(x, 2) for x in cs],
            }
        rows.append(out)
        for r in rr:
            if abs(r["T"]) > 4.5:
                i = max(range(4), key=lambda k: abs(r["TCrop"][k]))
                imb = ""
                if i < 3:
                    f0, f1 = r["Kept0"][i] / r["N0"], r["Kept1"][i] / r["N1"]
                    imb = f"kept {f0:.4f} vs {f1:.4f}; own thresholds {r['Lim0'][i]:.0f} vs {r['Lim1'][i]:.0f} ns (diff {r['Lim0'][i] - r['Lim1'][i]:+.0f} ns)" if "Lim0" in r else f"kept {f0:.4f} vs {f1:.4f}"
                notes.append(f"{label} {op} [{var}] rep {r['Rep']} {r['Cmp']}: official t {r['T']:.2f} at keep {KEEPS[i]} {imb}; pooled t {r['TPooled']:.2f}")
    return rows, notes


def main(argv):
    md = None
    if "--md" in argv:
        i = argv.index("--md")
        md = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    allrows, allnotes = [], []
    for spec in argv:
        label, recs = load(spec)
        rows, notes = summarise(label, recs)
        allrows += rows
        allnotes += notes
    hdr = "| machine | op | harness | reps | halves \\|t\\|>4.5 official / pooled | control runs >4.5 official / pooled | A/A runs >4.5 official / pooled | max \\|control\\| official / pooled | NOISY official / pooled |"
    lines = [hdr, "|" + "---|" * 9]
    for r in allrows:
        o, p = r["official"], r["pooled"]
        lines.append(f"| {r['machine']} | {r['op']} | {r['harness']} | {r['reps']} | {o['halves_over']}/{o['halves']} / {p['halves_over']}/{p['halves']} | "
                     f"{o['control_runs_over']} / {p['control_runs_over']} | {o['aa_runs_over']} / {p['aa_runs_over']} | "
                     f"{o['max_control']:.1f} / {p['max_control']:.1f} | {'NOISY' if o['noisy'] else 'ok'} / {'NOISY' if p['noisy'] else 'ok'} |")
    tot = lambda k, t: sum(r[t][k] for r in allrows)
    lines += ["", f"Totals: halves with |t| > 4.5: official {tot('halves_over', 'official')} / pooled {tot('halves_over', 'pooled')} "
              f"of {tot('halves', 'official')}; control runs > 4.5: official {tot('control_runs_over', 'official')} / pooled {tot('control_runs_over', 'pooled')}; "
              f"A/A runs > 4.5: official {tot('aa_runs_over', 'official')} / pooled {tot('aa_runs_over', 'pooled')}; "
              f"test runs > 4.5: official {tot('test_runs_over', 'official')} / pooled {tot('test_runs_over', 'pooled')}", "",
              "Official excursions (crop level, kept shares):"] + [f"- {n}" for n in allnotes]
    text = "\n".join(lines)
    print(text)
    if md:
        open(md, "w").write(text + "\n")
    json.dump(allrows, open((md or "summary") + ".json", "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1:])
