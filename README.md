# SILA timing lab

Copyright 2026 Ahmed Ibrahim. Apache-2.0.

This repository runs the **S-8 dedicated-hardware timing
measurement** of SILA secp256k1 (Issue #4 of
`sila-network/sila-core-primitives`). It runs on temporary single-job
runners registered only here, never on the public SILA repository.

- **Measured code:** `sila-network/sila-core-primitives` at
  `d12685360fc59afff0fa683d9429e0c9db889e14`, fetched unmodified and
  checked for the exact SHA and a clean tree.
- **Command:** `scripts/timing_dedicated.sh 1000000 10 2`, unchanged.
- **Criteria:** unchanged. `scripts/check_evidence.sh` only reads the
  output.

## Contents

| File | Purpose |
|---|---|
| `.github/workflows/s8-timing.yml` | Manual-only workflow (`workflow_dispatch`). It runs a preflight, installs Go 1.25.14 (checksum-verified), fetches SILA at the approved SHA, checks that the DIT wrapper is compiled in, runs the measurement, evaluates it, and commits the raw output to `results/`. |
| `.github/workflows/selftest.yml` | On every push, on a GitHub-hosted runner, checks the tooling: script syntax, that cloud-init embeds the current `register.sh` and no secret, and `scripts/test_check_evidence.sh`. It measures nothing and never counts for S-8. |
| `scripts/test_check_evidence.sh` | Feeds `check_evidence.sh` 17 synthetic outputs (FAIL, NOISY, INCONCLUSIVE, TRIAL, preflight mode, non-zero exit, wrong SHA, modified tree, Go 1.23, no FEAT_DIT, VM on macOS and Linux, missing path, empty output, ...). Only the two complete passing runs may be accepted. |
| `scripts/check_evidence.sh` | Checks the evidence against Issue #4. All of these must hold: SHA, clean tree, Go ≥ 1.24, FEAT_DIT (arm64), no virtualization, `verdict: pass` on all four production paths at 1,000,000 × 10, exit status 0. |
| `runner/register.sh` | Registers this machine as an ephemeral runner (one job, then it deregisters itself). The runner package is checksum-verified. The token is read hidden, never logged. |
| `runner/cloud-init-amd64.yaml` | Elastic Metal x86-64. Isolates core 2, turns SMT and automatic updates off, installs `register.sh` and reboots. It contains **no token or other secret**. |

## Autonomous x86-64 server (no runner, no secret)

`autonomous/` runs the same measurement on an Elastic Metal server driven
only through the provider API (Scaleway or Vultr). No GitHub runner or
token is involved; SSH (owner's key only) exists for recovery.

How it works:
- **Build:** `build_cloud_init.py <collector public key> <lab commit> <SSH public key>`
  writes the cloud-init. It embeds `run.sh`, `serve.py`, `endpoint.sh` and
  `scripts/check_evidence.sh` from this commit, plus the collector's
  Ed25519 **public** key and the owner's SSH **public** key. It contains no
  token, password or private key.
- **Single boot, no reboot** (see "Two phases" in the Vultr section):
  - Provider firewalls are switched off at the start of boot.
  - The firewall drops everything except 22/80/443; SSH is key-only.
  - Caddy obtains a Let's Encrypt certificate for `<ip>.sslip.io`.
- **`run.sh`** starts when cloud-init has finished, is resumable, and
  performs, with unchanged criteria:
  1. phase 1: cloud-init done, SSH, firewall, GitHub, the preflight
     (rejects VMs); then phase 2: runtime-only isolation (SMT off, CPU 2
     reserved);
  2. Go 1.25.14, checksum-verified;
  3. SILA at `75939d5`, exact SHA and clean tree;
  4. `scripts/timing_dedicated.sh 1000000 10 2`;
  5. `check_evidence.sh`;
  6. `SHA256SUMS` over the results.
- **Results:** `serve.py` listens on localhost only and is read-only. It
  answers only fresh GET requests signed with the collector's **private**
  key, which never leaves the operator's machine. Anything else gets
  403 or 404.
- **Deadlines:**
  - On the server: the downloads and the source fetch are bounded, the
    measurement is limited to 5 h (exit 124, never counted), and the
    systemd unit to 6 h.
  - On the operator side (Scaleway): the server is deleted through the API
    as soon as results are collected, or at creation + 6 h at the latest.
    On Vultr the owner deletes it manually.
- **Billing guard (Scaleway path only).** Two deletion mechanisms,
  independent of each other and of the operator's session. Both use
  `autonomous/reaper.py`. For Vultr there is NO automatic deletion: the
  owner deletes the server manually (see the Vultr section).
  - **Selection:** a server is deleted only if all three hold:
    - its `project_id` is the S-8 project (the listing is filtered by
      project, and each item is checked again);
    - its name starts with `sila-s8-`;
    - it carries the tag `sila-s8`.
  - **Deletion triggers:** a selected server is deleted when it is ≥ 5 h
    old, errored, or past its `sila-s8-delete-after=<unix time>` tag.
    Unattached flexible IPs of the project tagged `sila-s8` are released.
  - **Failures:** every listing is paginated to `total_count`. Access
    denied, connection failure, timeout, an incomplete listing or a failed
    deletion exit 1 with `::error::`. A 404 on deletion (already removed by
    the other guard) counts as success.
  - **Guard 1, GitHub:** `.github/workflows/s8-reaper.yml` runs at minutes
    7, 17, …, 57, away from the busy top of the hour. Its inputs are the
    secret `SCW_REAPER_SECRET_KEY` and the variable `SCW_PROJECT_ID`.
    GitHub can delay or drop scheduled runs, so this guard alone is not a
    guarantee.
  - **Guard 2, Scaleway Serverless Jobs** (`autonomous/scw_job.py`):
    Scaleway's own scheduler runs the same pinned `reaper.py` every
    10 minutes (minutes 3, 13, …, 53 UTC). It is independent of GitHub and
    of any operator session.
    - **Image:** `python:3.13-alpine`, pinned by digest.
    - **Code:** taken from the lab commit's git objects, embedded in
      environment variables, and checked against `REAPER_SHA256` before it
      runs. Nothing is downloaded at run time.
    - **Limits:** each run is bounded to 300 s and retried once.
    - **Deletion key:** reaches the job only as a Secret Manager reference
      exposed as `SCW_SECRET_KEY`. Scaleway resolves it at start, so the
      job itself needs no Secret Manager permission.
    - **Armed check:** `scw_job.py verify <job> <lab commit> <secret id>`
      must report `ARMED` before a paid server is created. It requires all
      of the following:
      - definition, image and arguments equal to the lab commit;
      - the environment **exactly** equal to the pinned one, so no extra
        variable such as `REAPER_FLAGS` or `SCW_API_URL` is allowed;
      - exactly one secret reference, the given secret exposed as
        `SCW_SECRET_KEY`;
      - a cron at minutes 3/13/…/53 UTC;
      - a **successful canary run** of the current definition (see below);
      - a **successful scheduled run** within the last 30 minutes.

      Dry-run test runs are never counted as evidence, and a run with a
      non-pinned environment makes `verify` fail.
    - **Canary** (`scw_job.py canary-run`): proves the runtime key can
      really delete. It creates an unattached flexible IP tagged `sila-s8`
      and `sila-s8-canary` in the project, deletes it, and confirms a 404.
      It costs one started hour of a flexible IP, a few euro cents at most,
      and needs the owner's approval like any spending.
    - **API host:** `reaper.py` refuses any `SCW_API_URL` other than
      `https://api.scaleway.com`, apart from a local mock in tests, so the
      deletion key cannot be sent to another host.
  - **Ordering:** servers are created with the name `sila-s8-<machine>`,
    the tags `sila-s8` and `sila-s8-delete-after=<creation + 5 h>`, and
    only after both guards are verified.
- **Provenance:** `build_cloud_init.py` takes the embedded scripts from the
  given lab commit's git objects, never from the worktree, so `lab.txt`
  names exactly the code that runs.
- **Collection:** `collect.py` fetches the files over HTTPS and verifies
  `SHA256SUMS`. The operator stores them under `results/` (author SILA
  Network) and deletes the server through the API.

## Scaleway identities (least privilege, all scoped to project SILA-S8-Security-Testing)

| Identity | Permission sets | Used by | Lifetime |
|---|---|---|---|
| `sila-s8-amd64-automation` (existing) | ElasticMetalReadOnly | operator: availability, status, deletion checks | unchanged |
| `sila-s8-reaper-runtime` (new) | ElasticMetalFullAccess (Scaleway has no narrower set that can delete) | its key exists **only** in Secret Manager; read by guard 2 (and the GitHub secret, if guard 1 is enabled) | the S-8 test window; revoked afterwards |
| `sila-s8-reaper-setup` (new, temporary) | ServerlessJobsFullAccess | operator: create, verify and test-run the job definition; it never sees the deletion key | revoked, or reduced to ServerlessJobsReadOnly, once guard 2 is verified |

The owner creates the Secret Manager secret holding the runtime key and the
job's secret reference in the console. The deletion key therefore never
passes through the operator session, a repository or a log.

Cost of guard 2 (public catalogue, fr-par, excl. VAT):
- **Per run:** 0.14 vCPU × ~20 s × €0.00001 + 0.25 GB × ~20 s × €0.000002
  + one secret access at €0.000003, which is about €0.00004.
- **Per day:** 144 runs, which is about €0.006.

## Security model

- The repository is **public**, so its stored results are public. They
  contain no secrets: machine facts, Go version, SHA, t values and
  verdicts.
- `s8-timing.yml` starts only by manual dispatch from someone with write
  access, in this repository itself. It has no push, pull_request or
  schedule trigger.
- The job guard accepts only the **main** branch of this repository.
- The lab scripts are fetched at exactly the dispatched commit
  (`GITHUB_SHA`). Any fetch or checkout failure, a different commit or a
  modified tree stops the job before anything else runs.
- A public repository with self-hosted runners has one more risk: a
  fork's pull request could carry its own workflow aimed at the runner
  labels. Settings → Actions → General → "Approval for running fork pull
  request workflows from contributors" must be **"Require approval for
  all external contributors"**. In addition, runners exist only while a
  measurement is running and accept a single job.
- Runners are **ephemeral**: they accept exactly one job, then remove
  their own registration. The servers are deleted after use.
- Registration tokens are typed only into a hidden prompt on the machine.
  They never appear in this repository, in cloud-init or in a log, and
  they expire after one hour. No Scaleway credential is used by any
  script here.
- `GITHUB_TOKEN` has `contents: write` on this repository only, to store
  the results. Its base64 form is masked in logs.
- No private keys of any kind are involved. The timing test generates
  throwaway keys in memory.

## One-time repository settings (owner)

0. Settings → Actions → General → set fork pull request approval to
   **"Require approval for all external contributors"** (see Security
   model).

1. Settings → Secrets and variables → Actions → **Variables** → add
   `SILA_COMMIT_EMAIL`, the e-mail used for the "SILA Network" author of
   result commits. The workflow checks it **before** any measurement and
   stops if it is missing, so no hardware time is spent on a run whose
   results could not be stored. Every raw file is also printed to the job
   log before the commit.
2. Settings → Actions → General → Workflow permissions: keep the default;
   the workflow asks for `contents: write` itself.

## Cost (Scaleway public product catalogue, 2026-11-13, excluding VAT)

Prices come from `api.scaleway.com/product-catalog/v2alpha1/public-catalog`.
The console shows the final price, including VAT, before ordering.

| Machine | Offer | Hardware | Price | Planned use | Cost |
|---|---|---|---|---|---|
| arm64 with FEAT_DIT | Mac mini **M2 Pro - L** (fr-par-1) | Apple M2 Pro | €0.21/h, **24 h minimum** (Apple licence) | 24 h | €5.04 |
| x86-64, AMD | Elastic Metal **EM-A210R-SATA** (fr-par-2), hourly | AMD Ryzen PRO 3600, 6C/12T (SMT turned off by cloud-init) | €0.083/h | ~3 h | ~€0.25 |
| x86-64, alternative | Elastic Metal **EM-A116X-SSD**, hourly | Intel Xeon E3-1220, 4C/4T | €0.077/h | ~3 h | ~€0.23 |
| Public IPv4 | | | a few cents for 3 h | | < €0.10 |
| **Total** | | | | | **≈ €5.4 excl. VAT; ≈ €6.5 with 20 % VAT (≈ $7.5)** |

**Owner's current limit: $3–5 for both machines.** The M2 Pro alone
(€5.04 excl. VAT for the 24 h minimum) exceeds it. Within the limit, only
**Mac mini M1 - M** fits:

| Machines | Cost excl. VAT | With 20 % VAT |
|---|---|---|
| M1 for 24 h (€2.64) + EM-A210R-SATA for ~3 h (≈€0.25) + IPv4 | ≈ €2.95 | ≈ €3.55 (≈ $4.1) |

That leaves no room for a second Mac day or a long AMD retry.

Earlier analysis for a $10 limit:
- **Mac retries:** a second 24 h block on the Mac (+€6) would exceed the
  limit, so every Mac retry must happen within the first 24 h.
- **x86-64 retries:** a repeat run costs about €0.20.
- **Cheaper Mac:** the catalogue also lists **Mac mini M1 - M** at €0.11/h
  (€2.64 per 24 h). M1 implements FEAT_DIT; the preflight checks it
  anyway. Use it only if the console shows it available and the owner
  approves.

## Procedure

Each run needs the owner's approval of the real price first. Claude starts
the workflow, watches it and reads the results; the owner's part is marked
**(owner)**.

### arm64: the owner's own Apple silicon Mac (no rental, preferred)

The owner stopped the Scaleway option on 2026-11-28, and Vultr has no
deployable ARM64 bare metal (`results/S8-arm64-vultr-availability-2026-11-28/`
on `dev/s8-two-phase`). An Apple silicon Mac that the owner already owns
needs no payment. The criteria are unchanged; the workflow itself rejects
the run unless all of these hold:
- macOS on arm64;
- `hw.optional.arm.FEAT_DIT` = 1;
- `kern.hv_vmm_present` = 0 (not a virtual machine);
- SILA at the exact SHA above, with a clean tree;
- `scripts/dit_proof.sh` shows PSTATE.DIT set on this CPU. Go's own tests
  `TestWithDataIndependentTiming` and `TestDITPanic` must PASS, not SKIP.
  The SILA source at the SHA must route Sign and PublicKey through
  `withDIT`. The result is stored as `dit.txt`, and `check_evidence.sh`
  requires it.

The whole path, apart from the VM rejection, is exercised on every push by
the `arm64-mac-dryrun` job of `selftest.yml`. That job runs on a
GitHub-hosted macOS virtual machine, and its trial is rejected as required.

Steps:
1. **(owner)** Close other applications. Connect the Mac to power. Install
   Homebrew if it is missing, for bash ≥ 4.4.
2. **(owner)** Do steps 1 and 3 of the next section on this Mac; skip
   step 2. The token is typed into a hidden prompt on the Mac only, never
   into chat.
3. **Claude:** dispatches `machine=arm64-mac`, `mode=full` (about 1–3 h,
   kept awake with `caffeinate`). The runner deregisters itself after
   this one job.

The job runs as the logged-in user without sudo. It downloads Go 1.25.14,
checksum-verified, and the SILA source. It changes no system settings; the
only installation is bash, which `register.sh` installs with Homebrew if
needed. It writes only under the runner's work directory and commits the
results to this repository.

### arm64: Mac mini M2 Pro (Scaleway; stopped by the owner, 2026-11-28)

1. **(owner)** In this repository: Settings → Actions → Runners → **New
   self-hosted runner** → copy only the token shown after `--token`.
2. **(owner)** Create the Mac mini in the Scaleway console. The
   **Scaleway Dev OS** image, which has Homebrew, is preferred. On the
   standard image, `register.sh` installs bash ≥ 4.4 with MacPorts and
   asks once for the macOS password. If neither Homebrew nor MacPorts is
   present, `register.sh` stops **before** registering, so no paid run
   is wasted.

   Why: macOS `/bin/bash` 3.2 aborts `timing_dedicated.sh` on the empty
   `PIN` array under `set -u`, a bug fixed in bash 4.4. The workflow runs
   the unchanged script with a newer bash and checks for one in the
   preflight.
3. **(owner)** Open a shell on the Mac once, using any supported way:
   - SSH from a phone app such as Termius, with the user and password the
     console shows; or
   - the console's VNC / Screen Sharing link → Terminal.

   Then run (the repository is public, so no sign-in is needed):
   ```sh
   curl -fsSL https://raw.githubusercontent.com/sila-network/sila-timing-lab/main/runner/register.sh -o r.sh && bash r.sh arm64-mac
   ```
   Paste the token when asked (hidden), then close the session.
4. **Claude:**
   - dispatches `S-8 dedicated timing` with `machine=arm64-mac`,
     `mode=preflight` (a few minutes; checks real hardware, FEAT_DIT and the
     SHA);
   - because the runner is single-job, asks the owner to repeat step 3 with
     a new token;
   - dispatches `mode=full` (about 1–2 h).

   To save one registration, the preflight can be skipped:
   `mode=full` runs the same checks first and stops early if they fail.

### x86-64: Elastic Metal

1. **(owner)** Get a new runner token, as in step 1 above.
2. **(owner)** Create EM-A210R-SATA (or EM-A116X-SSD) with hourly
   billing and Ubuntu 24.04. Paste `runner/cloud-init-amd64.yaml` unchanged
   into the cloud-init field.
3. **(owner)** After install and reboot (about 15–30 min), open one SSH
   session and run:
   ```sh
   sudo -iu s8runner bash /opt/sila-s8/register.sh amd64-baremetal
   ```
   Paste the token when asked, then log out.
4. **Claude:** dispatches `machine=amd64-baremetal`, `mode=full`.

### Results

- Every run commits `results/<machine>/s8-<machine>-<UTC time>-run<id>-<attempt>/`.
  This includes failed runs. Each directory holds:
  - `machine.txt`;
  - `go.txt`;
  - `command.txt`;
  - `timing.txt`, the unedited script output with its exit status;
  - `evaluation.txt`.
- **NOISY or INCONCLUSIVE:** Claude checks the preparation and, within the
  budget, repeats the run.
- **FAIL:** reported as found, never discarded.
- **Issue #4:** Claude posts the non-sensitive evidence (machine facts
  without hostnames, Go version, SHA, all t values, verdicts, exit status)
  with links to the stored files. Whether S-8 is closed stays the owner's
  decision, and it requires a `PASS` on both machines.

## Teardown and billing

1. **Elastic Metal:** delete the server in the console (Elastic Metal →
   server → Delete) **as soon as its results are stored**. Hourly billing
   stops at deletion. Also release the flexible IP if it was created
   separately.
2. **Mac mini:** Apple's licence prevents deletion before 24 h. Delete it
   at the 24 h mark (Apple silicon → server → Delete); Claude sets a
   reminder for that time when the Mac is created.
3. **Runners:** ephemeral runners remove themselves after their job.
   Check Settings → Actions → Runners shows none, and remove leftovers.
4. **Final check:** Billing → Consumption shows no running resource.

Scaleway has no scheduled deletion for these servers that this
repository relies on, so deletion is a deliberate step:
- **Mac:** Claude sets a reminder at creation + 24 h.
- **Elastic Metal:** Claude reports the moment its results are stored.

Optional, if the owner wants Claude to do steps 1, 2 and 4: a Scaleway API
key scoped to this project. Its IAM policy needs only:
- Elastic Metal and Apple silicon: full access;
- Billing: read.

It is given through the session's secure credential form for
`api.scaleway.com`, header `X-Auth-Token`, and never in chat or in this
repository. Claude still creates nothing without the owner's approval of
the price.

## Vultr x86-64 run (AMD EPYC 4245P, `vbm-6c-32gb-amd`)

The server is created by `autonomous/vultr_provision.py` with the cloud-init
of `build_cloud_init.py`; results are collected with `collect.py` over
signed HTTPS requests. The API key is never handled by these scripts (the
operator session's network proxy injects it) and never reaches the server,
cloud-init, the repository or a log.

### What went wrong on 2026-11-16 (server `1cd82ef2…`, $8.35, no measurement)

Evidence: the server was `active`/`running` in the Vultr API from 14:43 UTC;
port 80 and 443 never answered in two hours of probes every minute, nor at
16:45 or 09:09 the next day (the egress gateway reported *connection
timeout*: packets dropped, not refused); a control probe of another public
address through the same gateway answered, so the path from the operator
side worked. The stored cloud-init passed `cloud-init schema` and `nft -c`.
With our nftables rules active on a running host, a closed port 80 would
have been refused, not timed out, so the host was not running with our
rules; the cause cannot be narrowed further without the console (it is
behind a browser check). Two causes remain possible and both are removed:

| Possible cause | Old design | Now |
|---|---|---|
| Host did not come back from the cloud-init reboot with `isolcpus/nohz_full/nosmt` | grub change + `reboot` in runcmd | no reboot, no boot setting; isolation is runtime-only (phase 2) and undone by any reboot |
| Provider firewall (ufw) still dropping 80/443 (runcmd not reached) | ufw switched off late, in runcmd | ufw/firewalld off in `bootcmd`, first thing on every boot |
| No way in to diagnose | SSH disabled by design | SSH on 22, key only (owner's public key), plus Vultr View Console |
| Billing for 18.6 h unnoticed | no early signal; nothing reachable | `check` reports phase 1, failure or silence within 15 min (plain-HTTP `/health`); deletion stays manual |

### Two phases

1. **Phase 1, stock boot** (no reboot): provider firewalls off at boot;
   nftables admits 22/80/443; SSH key-only; `run.sh` starts when
   cloud-init has finished and checks: cloud-init `status: done`, SSH
   listening on 22, firewall, bare metal (`systemd-detect-virt` = `none`,
   unchanged), root, GitHub reachable, Go 1.25.14 checksum-verified, SILA at
   `086aa981…` clean, DIT wrapper compiled. Any failure stops the run as
   `failed: …` before the measurement.
2. **Phase 2, only after "phase 1: ok"**: SMT off at runtime, system/user
   slices confined to the other CPUs (`systemctl set-property --runtime`),
   IRQs moved off CPU 2; the measurement runs in its own `sila-s8.slice`.
   Nothing is written to the boot configuration; a reboot restores the
   stock, reachable state. Then the unchanged
   `./scripts/timing_dedicated.sh 1000000 10 2` (bounded at 5 h) and
   `check_evidence.sh`; only an accepted evidence check reports
   `done: PASS`.

Resumable: verified steps are not redone after a restart or reboot; an
interrupted measurement is never continued or counted (its partial output is
moved out of the result directory) and starts again, at most 3 attempts.
The phase is visible without credentials at `http://<ip>/health` (also over
HTTPS; last status line only; results need the collector's signature).
Phase 1 also checks the EFFECTIVE sshd settings (`sshd -T`: password and
keyboard-interactive login off, public key on) and that the owner's key is
installed for root.

### Deletion is manual (owner's decision, 2026-11-19)

The owner deletes the server in the Vultr console. Nothing in this lab
deletes a server unless the owner runs `vultr_provision.py delete <id>`.

| Automatic deletion logic | State | Conflict with manual deletion |
|---|---|---|
| `.github/workflows/s8-vultr-reaper.yml` (`vultr_reaper.py`) | **no schedule** (manual dispatch only, dry run by default); not on main; secret `VULTR_REAPER_API_KEY` not set | none: it can only run when someone dispatches it by hand with dry_run=false **and** the secret exists. |
| Claude scheduled tasks "SILA S-8 Vultr deletion guard 1/2" | **disabled** since 2026-11-15 | none while disabled |
| Scaleway reaper / Serverless Job | other provider | none for Vultr |

`vultr_provision.py create` requires no guard. Right after creation, run
the read-only follow-up (it never deletes):

```
python3 -I autonomous/vultr_provision.py check <server id>     # up to 15 min
```

Exit 0: phase 1 ok (SSH, firewall, cloud-init, GitHub, Go, SILA verified on
the server). Exit 2: no phase 1 within 15 min. Exit 3: the server reports
`failed: …`. On 2 or 3: SSH in or open View Console, or delete the server
to stop billing. It uses the plain-HTTP `/health` (phase only), so it does
not depend on the TLS certificate. It runs in the operator's session: an
alert, not a billing guarantee.

### Cost (vbm-6c-32gb-amd, $0.41/h before tax; checked 2026-11-19, available in ewr)

| Step | Time | Cost |
|---|---|---|
| Install + cloud-init + phase 1 | ~10–15 min | ~$0.10 |
| Measurement 1,000,000 × 10 | ~45 min measured-scale estimate (20,000 × 2 took 11.3 s on a 2.1 GHz Xeon VM; ×250); bounded at 5 h | ~$0.30–0.60 expected |
| Server left running after `done` | until the owner deletes it | $0.41 per hour |

### Collecting the evidence

Over HTTPS (needs the certificate): `collect.py fetch https://<ip-with-dashes>.sslip.io <collector.key> results/amd64-baremetal`.
sslip.io is not on the Public Suffix List, so Let's Encrypt issuance can be
rate-limited; if HTTPS does not come up, collect over SSH (owner's key):

```
scp -r root@<ip>:/var/lib/sila-s8/out results/amd64-baremetal
(cd results/amd64-baremetal && sha256sum -c SHA256SUMS)
bash scripts/check_evidence.sh results/amd64-baremetal amd64-baremetal full d12685360fc59afff0fa683d9429e0c9db889e14
```

### Not proven before a real run

The simulations and the real tools (cloud-init schema, nftables in a
network namespace, Caddy, sshd -T, the Go download, the official timing
script at reduced size) cannot prove that the Vultr image boots this
cloud-init as intended, that Vultr's network delivers 22/80/443, or that a
certificate is issued. `check` answers the first two within 15 minutes.

### Recovery through Vultr View Console

If the server does not answer: my.vultr.com → Products → `sila-s8-amd64`
→ **View Console** (top right). Log in as `root` with the password shown
on the server's Overview page. Useful commands:

```
cloud-init status --long          # done / error / running
journalctl -u cloud-final -b --no-pager | tail -50
systemctl status ssh nftables sila-s8-measure caddy --no-pager
nft list ruleset; ufw status
cat /var/lib/sila-s8/status       # phases of run.sh
ip -4 addr; ip route              # network up?
```

`ufw --force disable && systemctl restart nftables` reopens 22/80/443;
`reboot` (or Vultr → Restart) undoes phase 2. Results stay in
`/var/lib/sila-s8/out` across reboots; reinstalling the OS erases them.

## Vultr arm64 bare-metal run (GH200, Grace Neoverse V2, FEAT_DIT)

Prepared, not run: on 2026-11-29 the only Vultr ARM64 bare-metal plan,
`vbm-72c-480gb-gh200-gpu` ($1.99/h before tax), is not deployable in any
region (`deploy_ondemand: false`, no locations), and the account lists no
Ubuntu 24.04 arm64 image. Nothing is created until it is available **and**
the owner approves the exact price.

The same `autonomous/` path as x86-64, with these differences:

- `vultr_provision.py quote|create --plan vbm-72c-480gb-gh200-gpu`: the plan
  must report CPU "Grace Neoverse V2"; the image is looked up in `/os`
  (exactly one Ubuntu 24.04 arm64/aarch64 image, otherwise nothing is
  created); label `sila-s8-arm64`. The $10 budget allows at most
  `--max-hours 5` ($9.95); an approval names this plan:
  `--approved vbm-72c-480gb-gh200-gpu@<region>@<USD>`.
- cloud-init (`build_cloud_init.py --arch arm64`) also embeds
  `scripts/dit_proof.sh` from the lab commit and omits msr-tools.
- `run.sh` sets the machine label from `uname` (`arm64-baremetal`), requires
  the `dit` flag in `/proc/cpuinfo`, downloads the checksum-verified Go
  linux-arm64 archive and, before measuring, runs `dit_proof.sh` for the
  measured SHA (Go's `TestWithDataIndependentTiming` and `TestDITPanic` must
  PASS on that CPU; a SKIP fails). Frequency: if cpufreq is writable, boost
  off, governor performance, min = max = `cpuinfo_max_freq`, verified by 10
  busy samples within 2 % (otherwise the run fails before measuring); with
  no cpufreq interface this is recorded and the noise controls decide.
- `check_evidence.sh <dir> arm64-baremetal full <sha>` additionally requires
  `machine label: arm64-baremetal`, no virtualization, `FEAT_DIT: yes`, a
  linux/arm64 Go build, the recorded frequency line and a passing `dit.txt`
  for the SHA. A run is accepted only under the label it was made for.

Expected cost: like the x86-64 run, ~1–1.5 h ≈ $2–3; worst case at
`--max-hours 3` $5.97. Deletion is manual, as above.
