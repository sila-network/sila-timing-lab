# S-8 AMD64, Vultr bare metal, final candidate `d126853` (2026-11-29): PASS

## Setup
- **Server:** `fb675031-caa0-4b30-9bf7-032240acc55d`, plan `vbm-6c-32gb-amd` (AMD EPYC 4245P), ewr, `systemd-detect-virt: none`.
  - Created 2026-11-29 12:16:36Z.
  - Measurement 12:22:44Z – 13:14:55Z, attempt 1 of 3.
- **Lab:** commit `9f77b685377d2c562c3188f3c91330a61a0912e6`.
- **SILA:** `d12685360fc59afff0fa683d9429e0c9db889e14`, the frozen final candidate and head of sila-core-primitives PR #3.
  - Clean tree; built with Go 1.25.14; `dit_go124.go` is compiled in.
  - Production code differs from the earlier PASS at `086aa98` (S-20 fresh blinding, round-4 inversion), so that PASS was not transferred and this run replaces it for this commit.
- **Command:** the official `./scripts/timing_dedicated.sh 1000000 10 2`, run as root in strict mode. The criteria are unchanged: bound 4.5, 1,000,000 samples × 10 runs, the dual rule.
- **Isolation:** SMT off; CPU 2 reserved; 73 IRQs moved off CPU 2.
- **AMD boost:** disabled (HWCR CpbDis=1) and verified on the busy CPU 2. Effective/nominal was 1.379–1.385 before and 1.006–1.008 after (10 samples); Tctl was 52 °C.
- **Integrity:** all files were fetched over the signed HTTPS endpoint; `SHA256SUMS` verified 6 of 6.

## Result
`check_evidence.sh <dir> amd64-baremetal full d12685360fc59afff0fa683d9429e0c9db889e14` exits 0 and reports **RESULT: PASS — all four production paths pass with quiet controls at 1,000,000 x 10**. Re-running it on the fetched copy gives a byte-identical `evaluation.txt`.

| Path | Pooled t, max \|·\| | Pooled control, max \|·\| | Verdict |
|---|---|---|---|
| masked inverse | 1.89 | 1.92 | pass |
| masked k·G | 1.73 | 1.37 | pass |
| Sign | 1.69 | 1.73 | pass |
| PublicKey | 1.48 | 2.07 | pass |

All 10 values of every statistic are in `evaluation.txt`.

## Own-crop excursions (not hidden)
The own-crop statistic exceeded 4.5 in isolated runs, with mixed signs:
- masked k·G: control −5.43, −9.40, +13.06, −16.10 (the test stays within ±2.83);
- Sign: test −9.68 (one run);
- PublicKey: test −17.55 (one run), control +8.50.

No path has all 10 own-crop runs beyond the bound with one sign, which an own-crop FAIL requires. This is the documented own-percentile crop artifact, which has a random sign. The pooled statistic for the same samples, test and control, stays within ±2.07 in every run.

## Scope
This is the **AMD64** part of S-8 for the final candidate. The ARM64 FEAT_DIT measurement on real hardware is still required; until it is done, **S-8 stays open**.

Copyright 2026 Ahmed Ibrahim; Apache-2.0.
