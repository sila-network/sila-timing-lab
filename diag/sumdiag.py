#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
"""Summarises diag/addr_diag_test.go output: per path and comparison, the half differences h of every run, their mean and one-sample t, and the mean position part s and halves p1, p2.

  sumdiag.py <diag.txt>
"""
import re,sys,collections,math
L=open(sys.argv[1]).read().splitlines()
D=collections.defaultdict(lambda: collections.defaultdict(list))
for l in L:
    m=re.search(r"(Sign|PublicKey)\s+rep (\d+) \|(.*)",l)
    if not m: continue
    for tag,h,s,p1,p2 in re.findall(r"(\w+) h\s+([+-][\d.]+) s\s+([+-][\d.]+) \(\s*([+-][\d.]+)\s+([+-][\d.]+)\)",m.group(3)):
        D[m.group(1)][tag].append(tuple(map(float,(h,s,p1,p2))))
for op,v in D.items():
    print(op)
    for tag,xs in v.items():
        hs=[x[0] for x in xs]; ss=[x[1] for x in xs]; n=len(hs)
        mh=sum(hs)/n; z=mh*math.sqrt(n)/ (math.sqrt(sum((h-mh)**2 for h in hs)/(n-1)) or 1)
        print(f"  {tag:7} h {' '.join(f'{x:+5.1f}' for x in hs)} | mean h {mh:+.2f} (t {z:+.1f}) | mean s {sum(ss)/n:+.2f} | p1 mean {sum(x[2] for x in xs)/n:+.2f} p2 mean {sum(x[3] for x in xs)/n:+.2f}")
