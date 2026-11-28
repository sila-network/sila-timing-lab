# S-8 AMD64, Vultr bare metal, run 4 (dual verdict rule, boost disabled): DOES NOT COUNT (NOISY)

## Run setup
- **Server:** `1efeb7f3-02bf-4f11-9360-f55d79aaed7b`, plan `vbm-6c-32gb-amd` (AMD EPYC 4245P) in ewr, created 2026-11-28T17:27:54Z, `systemd-detect-virt: none`.
- **Lab:** commit `392a7b1918d330364e973dacb6cb38b2b26e13d0`.
- **SILA:** `afea896d80544fa3a38fecb85b37683d434a2bb1`, clean, built with Go 1.25.14; `dit_go124.go` is compiled in.
- **Command:** `./scripts/timing_dedicated.sh 1000000 10 2`, run as root.
- **Isolation:** SMT off; CPU 2 reserved; 73 IRQs moved off CPU 2.
- **AMD boost:** disabled (HWCR CpbDis=1) and verified. CPU 2 ran at 1.006–1.009 × nominal under load (1.38 × before), with Tctl 51–52 °C.
- **Integrity:** all files were fetched over the signed HTTPS endpoint, and `SHA256SUMS` verified.

## Verdicts
| Path | Verdict |
|---|---|
| masked inverse | pass |
| masked k·G | pass |
| Sign | pass |
| PublicKey | **NOISY** |

`check_evidence.sh` reports **NOT PASSED**. The result does not count, and S-8 stays open.

## Not hidden
1. **PublicKey control:** the pooled control compares two sets of uniformly random keys (`c` vs `b`, with new sets drawn in every run). It is **positive in all 10 runs** (4.40 to 7.63). That is a systematic difference with one sign, not scattered noise.
2. **Sign, production statistic:** the pooled value is negative in 8 of 10 runs (mean −1.76), and the own-crop value is negative in 7 of 10. No run is beyond 4.5 with one sign in all 10 runs, so the rule gives "pass". Taken together, though, the shift is significant and must be explained before S-8 can close.

Both findings were investigated in two diagnostic runs (never S-8 evidence): `results/amd64-baremetal-vultr-2026-11-28-diag1-DIAGNOSTIC/` and `results/amd64-baremetal-vultr-2026-11-28-diag2-FACTORIAL/`. The harness fix and the official re-run are in `results/amd64-baremetal-vultr-2026-11-28-run5-PASS/`.

Copyright 2026 Ahmed Ibrahim; Apache-2.0.
