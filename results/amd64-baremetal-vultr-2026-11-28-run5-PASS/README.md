# S-8 AMD64, Vultr bare metal, run 5 (2026-11-28): PASS

## Setup
- **Server:** `e2dcc9b9-9454-48fb-ac2d-c34f9b9f5739`, plan `vbm-6c-32gb-amd` (AMD EPYC 4245P), ewr, `systemd-detect-virt: none`.
- **Lab:** commit `8a4035dfeb8578b252853d29000c2df058563e7f`.
- **SILA:** `086aa981ac42e7bd019eb55a35631d5d2921b3f3`, clean, built with Go 1.25.14; `dit_go124.go` is compiled in. This commit contains the harness without class-specific elements (sila-core-primitives PR #9); production code is unchanged since `afea896`.
- **Command:** the official `./scripts/timing_dedicated.sh 1000000 10 2`, run as root in strict mode. The criteria are unchanged: bound 4.5, 1,000,000 samples × 10 runs, the dual rule.
- **Isolation:** SMT off; CPU 2 reserved; 73 IRQs moved off CPU 2.
- **AMD boost:** disabled (HWCR CpbDis=1) and verified. CPU 2 ran at 1.009 × nominal under load, with Tctl 52 °C.
- **Integrity:** all files were fetched over the signed HTTPS endpoint, and `SHA256SUMS` verified.

## Result
`check_evidence.sh amd64-baremetal full 086aa981…` reports: **RESULT: PASS — all four production paths pass with quiet controls at 1,000,000 x 10.**

| Path | Pooled t, max \|·\| | Pooled control, max \|·\| | Verdict |
|---|---|---|---|
| masked inverse | 1.67 | 2.31 | pass |
| masked k·G | 1.65 | 1.86 | pass |
| Sign | 1.68 | 2.25 | pass |
| PublicKey | 2.01 | 1.46 | pass |

## Own-crop excursions (not hidden)
The own-crop statistic exceeded 4.5 in isolated runs, with mixed signs:
- masked k·G: +9.23 and +15.90;
- Sign: test +11.88, control −12.17;
- PublicKey: test +20.44, −26.79 and +6.41, control +7.33.

No path has all 10 own-crop runs beyond the bound with one sign, which an own-crop FAIL requires. This is the documented own-percentile crop artifact: a random sign, on identical data as well (`results/S8-NOISY-diagnosis-2026-11-26.md`, sila-core-primitives PR #7). The pooled statistic for the same samples, test and control, stays within ±2.31 in every run.

## Scope
This closes the **AMD64** part of S-8 only. The ARM64 FEAT_DIT measurement on real hardware is still required; until it is done, **S-8 stays open**.

Copyright 2026 Ahmed Ibrahim; Apache-2.0.
