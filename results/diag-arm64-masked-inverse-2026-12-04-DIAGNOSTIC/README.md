<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright 2026 Ahmed Ibrahim -->
# Diagnostic: masked inverse own-crop FAIL in 3,000 x 1 ARM64 dry runs (2026-12-04)

**Diagnostic only; never S-8 evidence.** All runs used the frozen SILA
`d12685360fc59afff0fa683d9429e0c9db889e14` and the unchanged timing test and
criteria.

## Trigger

The CI job `arm64-linux-dryrun` ran a 3,000 x 1 trial of the official timing
script on a GitHub Linux ARM64 VM (Neoverse-N2, `systemd-detect-virt:
microsoft`, no `dit` flag). Twice, it reported **masked inverse: FAIL** on
the own-crop statistic, while the pooled statistic stayed within the bound:

| Run | own-crop t | pooled t |
|---|---|---|
| `dryrun-47322808831` | -5.44 | -1.92 |
| `dryrun-47324867888` | -6.70 | +1.16 |

## Investigation (same VM type, masked inverse only)

| Run | Result |
|---|---|
| `run-47323667239`: 25 trials at 3,000 x 1 (stopped by a workflow bug, fixed) | production own-crop beyond 4.5: 1 (-7.54); **control** own-crop beyond 4.5: 3 (-5.67, +4.60, -4.60); pooled max 1.61 |
| `run-47324393972`: 40 trials at 3,000 x 1 | production own-crop beyond 4.5: **1 of 40** (-5.75); **control** (random vs random, no secret dependence) beyond 4.5: **5 of 40** (-6.72, -5.76, +4.67, -6.54, +5.47); pooled max 2.60 |
| `run-47324393972`: **1,000,000 x 10, the full official rule** | **verdict: pass**, exit status 0. Pooled t per run: 0.04 0.17 0.50 0.21 -1.31 -1.10 1.46 -1.51 0.60 0.27 (both signs; max 1.51). Own-crop t: identical. |
| x86 container, 40 trials at 3,000 x 1 (`x86-container-40-trials.txt`) | own-crop max 3.80, pooled max 2.89; no excursion |
| Apple M1 with DIT, `arm64-mac-dryrun` CI history (19 runs) | own-crop max 4.49, both signs; no FAIL |

## Reading

- The own-crop statistic crops each class at its own percentile. On this
  VM it exceeds 4.5 between two **identical** random classes (the control)
  in 5 of 40 trials, more often than in production (1 of 40). This is the
  own-crop artifact documented in the frozen test
  (`maxAbsWelchPooled`, `TestTimingDetectorBimodalNull`).
- With one run (R = 1), the official protection does not apply: it
  requires the same sign in all 10 runs plus a quiet own-crop control. So a
  3,000 x 1 trial can report FAIL from this artifact alone.
- The four production excursions so far share one sign (-5.44, -7.54,
  -6.70, -5.75). Four equal signs occur by chance with probability 1/8.
- At **1,000,000 x 10 the full rule passes**, with max |t| 1.51 and both
  signs, even on this CPU **without** FEAT_DIT. If a secret-dependent
  difference existed, its t would grow with the sample count.

**Conclusion:** no evidence of a secret-dependent timing difference in
masked inverse. The 3,000 x 1 FAIL comes from the documented own-crop
artifact under R = 1.

This does not replace the official ARM64 measurement, which requires bare
metal with FEAT_DIT, and the S-8 criteria are unchanged.
