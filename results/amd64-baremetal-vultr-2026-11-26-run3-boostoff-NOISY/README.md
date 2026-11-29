# S-8 AMD64, Vultr bare metal, run 3 (AMD boost disabled) — DOES NOT COUNT (NOISY)

- Same server as run 1 (5ff2f706-cc08-452e-b552-a16bc74314b2, AMD EPYC 4245P, `systemd-detect-virt: none`), reinstalled; lab 024d21a4d72f9da274afb860697e4a97595eb1e0.
- SILA 75939d59602318e8eb3561b150cf0944035a03b5 (clean), Go 1.25.14, `./scripts/timing_dedicated.sh 1000000 10 2` as root; SMT off, CPU 2 reserved, 73 IRQs moved.
- AMD Core Performance Boost disabled in hardware (HWCR CpbDis=1) and verified: CPU 2 under load 1.008–1.010 x nominal (1.385 x before); Tctl 47–49 °C.
- Verdicts: masked inverse pass; masked k·G NOISY; Sign NOISY; PublicKey NOISY. `check_evidence.sh`: NOT PASSED. No path showed a production |t| > 4.5 of the same sign in all runs (no FAIL); the result does not count and S-8 stays open.
- The large values come in isolated runs and hit production and control together, which points to intermittent machine-level disturbances rather than frequency boost.
