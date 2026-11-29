<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright 2026 Ahmed Ibrahim -->
# Security review: S-8 arm64-baremetal lab path (PR #8)

Scope: the lab changes that prepare the official ARM64 measurement of the
frozen SILA commit `d12685360fc59afff0fa683d9429e0c9db889e14` on Linux ARM64
bare metal (Vultr GH200, Grace Neoverse V2). The SILA code is out of scope
and unchanged. Reviewed at `b580ba3`, 2026-11-29. No server was created and
nothing was spent.

## Threats and controls

| # | Threat | Control | Evidence |
|---|---|---|---|
| 1 | A VM, a trial or partial run counts as S-8 evidence | `check_evidence.sh arm64-baremetal` requires `systemd-detect-virt: none`, a full 1,000,000 × 10 run with four `verdict: pass`, exit status 0, the SHA, a clean tree | `test_check_evidence.sh` (VM, TRIAL, FAIL, preflight mode); `arm64-linux-dryrun`: a real GitHub ARM64 VM trial is rejected |
| 2 | ARM64 measured without PSTATE.DIT | `run.sh` requires the `dit` CPU flag and runs `dit_proof.sh` before measuring; `check_evidence` requires `FEAT_DIT: yes`, `DIT proof: ok`, both Go DIT tests PASS, no SKIP, proof for the measured SHA | `test_run.py` (no flag, proof missing, tests skipped); `test_check_evidence.sh` (missing, failed, skipped, other SHA) |
| 3 | Evidence of one machine accepted under another label | every Linux label requires `machine label: <label>` and the matching Go build (linux/amd64 or linux/arm64); unknown labels are rejected | found during this work (arm64 evidence passed as amd64) and fixed; cases in both test suites |
| 4 | Frequency drift on arm64 hides or fakes timing differences | if cpufreq exists it must be controllable: boost off, governor performance, min = max verified, 10 busy samples within 2 %; otherwise the run fails before measuring. Only a missing interface is recorded (and the line is required) | `test_run.py`: drift, incomplete interface, refused writes |
| 5 | A server created outside the owner's approval | closed `PLANS` table, CPU model must match, approval names plan + region + amount, amount must be finite and > 0, worst case ≤ approval and ≤ $10, one S-8 server at a time, exactly one Ubuntu 24.04 arm64 image or nothing | `test_vultr_provision.py`; **found and fixed**: `@nan` / `@inf` passed the owner-limit comparison (pre-existing; the $10 budget still applied) |
| 6 | Secrets in cloud-init, the repository or logs | unchanged: public keys only; the API key is injected by the proxy; selftest scans the generated cloud-init | `test_vultr_provision.py`, `selftest` cloud-init steps (x64 and arm64) |
| 7 | The x86-64 path weakened | AMD boost control and isolation unchanged; both approved AMD64 PASS directories re-evaluate to a byte-identical `evaluation.txt` | local re-check; `test_run.py` AMD cases |
| 8 | A server left running | deletion stays manual by the owner's decision; the delete-after tag and the reaper match the `sila-s8-` prefix, so `sila-s8-arm64` is covered | `vultr_reaper.py` prefix check |

## Residual risks (not provable before a real run)

- The Vultr arm64 image and the GH200 firmware may not boot this cloud-init.
  The 15-minute read-only `check` reports this.
- Grace cpufreq (CPPC) may behave differently from the simulation. The run
  then fails closed before measuring, and costs setup time only.
- With no cpufreq interface the frequency stays firmware-managed. This is
  disclosed in `machine.txt`, and the noise controls of the unchanged timing
  test decide.

## Functional tests vs. official measurement

- The GitHub-hosted `arm64-linux-dryrun` (Linux ARM64) and `arm64-mac-dryrun`
  (macOS) jobs run the real tools at reduced size (3,000 × 1) on VMs. They
  are functional tests only: the jobs fail if their output is ever accepted
  as evidence.
- The official measurement runs only on approved bare metal, with
  `./scripts/timing_dedicated.sh 1000000 10 2`.
