# S-8 AMD64, Vultr bare metal, run 1 — DOES NOT COUNT (NOISY)

- Server: Vultr `vbm-6c-32gb-amd` (AMD EPYC 4245P, bare metal, `systemd-detect-virt: none`), ewr, id 5ff2f706-cc08-452e-b552-a16bc74314b2, created 2026-11-26T10:01:16Z.
- SILA: 75939d59602318e8eb3561b150cf0944035a03b5 (clean tree), Go 1.25.14, `./scripts/timing_dedicated.sh 1000000 10 2` as root, runtime isolation (SMT off, CPU 2 reserved).
- Verdicts: masked inverse pass, masked k·G pass, PublicKey pass, **Sign NOISY** (5 of 10 control runs beyond |t| = 4.5). `check_evidence.sh`: NOT PASSED. No secret-dependent difference was found, and this run does not close S-8.
- AMD Core Performance Boost was active (max 5484 MHz); the official script cannot disable it on amd-pstate. Files are as collected from the server (signed HTTPS) and match SHA256SUMS.
