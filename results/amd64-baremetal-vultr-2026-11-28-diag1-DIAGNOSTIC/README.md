# S-8 AMD64 diagnostic 1 (2026-11-28): NOT S-8 evidence

## Setup
- **Server:** `b450a1ec-6882-4efa-af70-4db4e892f1e9`, `vbm-6c-32gb-amd` (AMD EPYC 4245P), ewr; `systemd-detect-virt: none`.
- **Machine preparation:** the same as the official runs: SMT off, CPU 2 reserved, 73 IRQs moved, AMD boost disabled and verified.
- **Code:** `diag/addr_diag_test.go` (sha256 in `command.txt`), run in a copy of SILA `afea896`, pooled-crop statistic, 1,000,000 samples per measurement, 6 repetitions.

## Summary (`summary.txt`; h = counterbalanced half difference)
| PublicKey | mean h | per run |
|---|---|---|
| AA (same array) | +0.53 | within ±1.5 |
| same values, other array | +0.27 | within ±1.7 |
| **ctl c,b (official order)** | **−5.57** | **−4.7 … −7.5 in all 6** |
| ctlrev (SAME arrays and values, measurements in reverse order) | −0.67 | one −2.9, rest within ±0.7 |
| both arrays read every sample | +0.68 | within ±2.7 |
| test a,b | +0.94 | one +4.5 |
| interleaved one array | +0.32 | within ±1.3 |

Sign: no comparison beyond 4.5 in mean. One `both` run reached −11.1; it is isolated.

## Conclusion
- The run 4 control anomaly is **reproduced** on the same hardware (official order, PublicKey: |h| ≈ 5–7.5 in every run).
- It is **not a dependence on the secret values**, and **not the static address of the key arrays**. The same arrays and values measured in the other order (ctlrev) are within the bound.
- It is a **label bias of one measurement at a fixed position of the sequence**: ctl first half p1 = −8.9 on average, second half +2.2. Counterbalancing cannot cancel a bias that is present in only one of the two halves.
- The layout hypothesis (separate arrays) is **not confirmed**. The next run (`diag/factor_diag_test.go`) changes each harness factor alone in the official structure, with the variant order rotated.

Copyright 2026 Ahmed Ibrahim; Apache-2.0.
