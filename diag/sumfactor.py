#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
"""Summarises diag/factor_diag_test.go output per path and variant: test and control half differences h per run (control with its position), runs beyond 4.5 and the largest half.

  sumfactor.py <diag.txt>
"""
import re,sys,collections
D=collections.defaultdict(lambda: collections.defaultdict(lambda: {"test":[], "ctl":[], "pos":[]}))
for l in open(sys.argv[1]):
    m=re.search(r"(Sign|PublicKey)\s+rep (\d+) \|(.*)",l)
    if not m: continue
    for v,pos,th,t1,t2,ch,c1,c2 in re.findall(r"(\w)\(pos (\d)\) test h\s+([+-][\d.]+) \(\s*([+-][\d.]+)\s+([+-][\d.]+)\) ctl h\s+([+-][\d.]+) \(\s*([+-][\d.]+)\s+([+-][\d.]+)\)",m.group(3)):
        e=D[m.group(1)][v]; e["test"].append(float(th)); e["ctl"].append((float(ch),float(c1),float(c2),int(pos)))
for op,vs in D.items():
    print(op)
    for v in "DABC":
        e=vs[v]; ct=[x[0] for x in e["ctl"]]
        over=sum(abs(x)>4.5 for x in ct)
        print(f"  {v} test h {' '.join(f'{x:+5.1f}' for x in e['test'])} | ctl h {' '.join(f'{x[0]:+5.1f}@{x[3]}' for x in e['ctl'])} | ctl>|4.5|: {over}/{len(ct)} | max |half| {max([abs(x[1]) for x in e['ctl']]+[abs(x[2]) for x in e['ctl']]):.1f}")
