<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright 2026 Ahmed Ibrahim -->
# AWS fallback for the S-8 arm64 measurement (c7g.metal, eu-north-1)

Vultr stays the first choice, because the account already has credit (tickets
KZC-39ZBR and TLV-93NKD). This path is prepared for use only if Vultr cannot
provide ARM64 bare metal with FEAT_DIT. **Nothing here has been created or
paid for.** No AWS account exists yet, and every step that creates something
or costs money needs the owner's explicit approval.

## The owner's AWS project (verified 2026-12-04, read-only)

Checked with the AWS CLI after `aws login --remote --profile sila-s8` (new
AWS experience, project region **eu-north-1**). Nothing was created.

| Check | Result |
|---|---|
| Account plan (`freetier get-account-plan-state`) | **FREE**, ACTIVE, **$100.00** credits remaining |
| `c7g.metal` (`describe-instance-types`) | BareMetal true, arm64, 64 vCPUs, 128 GiB, 2.6 GHz |
| `c8g.metal-24xl` / `-48xl` | BareMetal true, arm64, 96 / 192 vCPUs |
| Offering | all three: eu-north-1a, eu-north-1b, eu-north-1c |
| Price (Price List API, `regionCode=eu-north-1`) | c7g.metal **$2.4755/h**; c8g.metal-24xl $4.0848/h; gp3 $0.0836/GB-month; public IPv4 $0.005/h |
| `run-instances --dry-run` (c7g.metal, c8g.metal-24xl, Canonical Ubuntu 24.04 arm64 `ami-0ba609f195ec2b078`) | "Request would have succeeded" |
| vCPU quota `L-1216C47A` | **0**: an increase to 64 must be requested (free; AWS decides) |
| Default VPC; existing S-8 instance; deadline role | yes; none; not created |
| `aws_provision.py quote` against the account | runs; total $2.4828/h, 2 h $4.97, 3 h $7.45, 4 h $9.93 |

Free plan service control policy (AWS docs, "Service control policies for the
Free Tier for projects"):
- It allows `ec2:*` except Fleet, dedicated hosts, Spot, capacity
  reservations or blocks, and instance-store roots. There is no
  instance-type restriction, and this path uses none of those.
- It allows `scheduler:*` and `iam:CreateRole`/`PassRole`.
- It **denies `iam:*Provider*`**, so no OIDC identity provider can be
  created and `s8-aws.yml` (GitHub OIDC) cannot be used on the Free plan.

On the Free plan the tool therefore runs from the operator's session with the
owner's short-lived `aws login` credentials: `SILA_AWS_PROFILE=sila-s8
SILA_AWS_REGION=eu-north-1 aws_provision.py ...`. Those credentials last 12 h
and renew for 90 days. Credits: on the Free plan, usage is charged against
the $100 credits; a run within the $10 cap leaves at least $90.

### Steps, each only with the owner's approval

1. **Quota (approved 2026-12-04; refused by the API).**
   `request-service-quota-increase` (`L-1216C47A` → 64) returned
   `AccessDeniedException: Unable to perform this operation. Please contact
   AWS Support`, although the IAM policy simulator shows the request allowed
   by IAM and by the Organizations SCP. The account-level limit is 0 vCPUs
   (the AWS default is 5). The Support API needs a premium support plan
   (`SubscriptionRequiredException`), so the owner opens the case in the
   console: Support Center → Create case → Service limit increase →
   EC2 Instances, eu-north-1, "All Standard (A, C, D, H, I, M, R, T, Z)
   instances" = **64** vCPUs. Basic support is free.
2. **Deadline role (approved and created 2026-12-04, free).**
   `sila-s8-aws-deadline` is trusted only by `scheduler.amazonaws.com`
   (`aws:SourceAccount` = this account). It has one inline policy and no
   managed policies. The IAM simulator allows `ec2:TerminateInstances` only
   for instances tagged `sila-s8=true` in eu-north-1.
3. **Durable cleanup (free; installed before any launch):**
   `aws_provision.py install-reaper`. See below.
4. **Paid, about $5 (at most $9.93) from the credits:**
   `aws_provision.py create --approved c7g.metal@eu-north-1@<USD> --max-hours <2-4> ...`,
   then `check`, collect the evidence, and `delete`.

## Durable cleanup (reaper)

The provisioner alone cannot guarantee cleanup:
- a lost `RunInstances` response leaves an instance it never learns about;
- a direct launch skips its checks;
- a volume launched with `DeleteOnTermination=false` outlives its instance.

So before any launch, `install-reaper` creates three things:
- the Lambda function `sila-s8-aws-reaper` (`autonomous/aws_reaper_lambda.py`,
  role `sila-s8-aws-reaper`, policy `docs/aws/reaper-permissions-policy.json`);
- a recurring EventBridge Scheduler schedule `sila-s8-reaper`, `rate(10 minutes)`;
- an invoke permission on the schedule's role `sila-s8-aws-deadline`, for
  this one function only.

Every run, the reaper:
- terminates each `sila-s8` instance past its `sila-s8-delete-after` tag, and
  any `sila-s8` instance older than 4 hours, whatever its tag says;
- deletes each unattached `sila-s8` volume.

It touches nothing without the tag.

`create` refuses unless the function exists and the schedule is enabled and
targets it. `create` also uses a client token. If the `RunInstances` answer
is lost, it looks up the tagged instance and terminates it. `delete` deletes
leftover tagged volumes before it confirms the billing stop.

At most one instance can run: the requested quota of 64 vCPUs admits exactly
one c7g.metal (64 vCPUs).

Cost: 4,320 runs a month, against a Lambda free tier of 1,000,000 requests
and 400,000 GB-s, and an EventBridge Scheduler free tier of 14,000,000
invocations. That is $0.

## Why c7g.metal qualifies (sources checked 2026-12-01)

| Requirement | Evidence |
|---|---|
| ARM64 with FEAT_DIT | AWS Graviton guide ([aws/aws-graviton-getting-started](https://github.com/aws/aws-graviton-getting-started), README, commit `dbb9d70`, 2026-11-30): Graviton3 = Neoverse-V1, **Armv8.4-a**, where FEAT_DIT is mandatory. `run.sh` still requires the `dit` flag and the DIT proof on the machine itself, and fails closed otherwise. |
| Fixed frequency | Same table: Graviton3 runs at 2600 MHz with "Turbo supported: No". With no cpufreq interface, `run.sh` records this and the noise controls decide (unchanged rule). |
| Real hardware, not a VM | `aws_provision.py` refuses unless EC2 reports `BareMetal: true`. On the machine, `systemd-detect-virt` (systemd v255, Ubuntu 24.04; `src/basic/virt.c`, `detect_vm_dmi`) reports `amazon` when the SMBIOS VM bit is set and `none` only on EC2 bare metal. `check_evidence.sh` accepts only `none`. |
| Price | AWS Price List API, EC2 offer for us-east-1, version `20261201004633`: **$2.32 per hour**, Linux, on demand. gp3 storage: $0.08 per GB-month. VPC offer: public IPv4 $0.005 per hour. |
| Quota | EC2 docs: the default "Running On-Demand Standard (A, C, D, H, I, M, R, T, Z) instances" quota is **5 vCPUs**. c7g.metal needs **64**, so an increase of quota `L-1216C47A` must be requested first (free; AWS decides, which can take hours or days). |
| Free credits | AWS Free Tier FAQ: new accounts get up to **$200** in credits ($100 at sign-up, up to $100 more). The Free plan "is limited from accessing a subset of AWS services and offerings that would immediately consume the entire Free Tier credit amount". After an upgrade to the Paid plan, the remaining credits "automatically apply to future AWS bills" for 12 months. A new account on the Paid plan could therefore pay for the measurement from these credits. Whether the Free plan allows c7g.metal itself is not stated: plan on the Paid plan. Existing or earlier AWS customers get no credits. |

## Cost in us-east-1 (first estimate; the project uses eu-north-1, see above: $2.4828/h), before tax, billed per second

| Item | Rate | 2 h (expected) | 3 h (default cap) | 4 h (maximum) |
|---|---|---|---|---|
| c7g.metal | $2.32/h | $4.64 | $6.96 | $9.28 |
| Public IPv4 | $0.005/h | $0.01 | $0.015 | $0.02 |
| 20 GB gp3 root (encrypted, deleted with the instance) | $0.08/GB-month | < $0.01 | < $0.01 | < $0.01 |
| Data transfer | inbound free; outbound: evidence < 10 MB | < $0.01 | < $0.01 | < $0.01 |
| **Total before tax** | **≈ $2.327/h** | **≈ $4.66** | **≈ $6.98** | **≈ $9.31** |

The AMD64 measurement took 52 minutes; with setup, about 1.5–2 h is
expected. `aws_provision.py` refuses any run whose worst case (instance +
IPv4 + volume for `--max-hours`) exceeds the approved amount or $10, and any
price above $2.60/h. **Tax:** AWS adds VAT/GST/sales tax according to the
billing country of the account. It cannot be computed before the account
exists; add the local rate (for example 14 % → $4.66 becomes $5.31).

## User data (EC2 limit: 16 KB)

EC2 accepts at most 16 KB of raw user data, and embedding the scripts would
take about 43 KB. The AWS cloud-init therefore embeds only the SHA-256 of
each lab file (`run.sh`, `serve.py`, `endpoint.sh`, `check_evidence.sh`,
`dit_proof.sh`) at the lab commit. `fetch.sh` downloads each file from that
commit on raw.githubusercontent.com and refuses any content with another
hash, so nothing starts. Size: about 6 KB (checked in CI). Vultr keeps
embedding the files, and its output is unchanged.

## Automatic deletion and billing stop

Two deadlines, each enough on its own, both at creation + max-hours − 10 min:

1. **External, independent of the server:** right after launch,
   `aws_provision.py` creates an EventBridge Scheduler one-time schedule,
   `sila-s8-<instance id>`, which calls `ec2:TerminateInstances` for this
   instance at the deadline and then deletes itself. The tool reads the
   schedule back and checks it. If creating or verifying it fails, the tool
   terminates the instance at once and exits with an error. The deadline
   therefore holds even if the server never boots, cloud-init hangs, or the
   workflow has ended. (EventBridge pricing page: 14,000,000 free scheduler
   invocations per month, so the cost is effectively $0.)
2. **On the server:** the instance is created with
   `InstanceInitiatedShutdownBehavior=terminate`. The cloud-init enables a
   systemd timer, `sila-s8-deadline.timer` (absolute UTC time, persistent
   across reboots), as its first step; the timer powers the machine off,
   which terminates the instance.

The root volume has `DeleteOnTermination`. No Elastic IP is used: the public
IPv4 is released when the instance terminates.

`aws_provision.py delete <id>` (after the evidence has been collected)
terminates the instance earlier. It returns 0 only after EC2 reports it
`terminated` in 5 consecutive polls and no volume tagged `sila-s8` is left.
That is the billing-stop check for instance, volume and IPv4.

Recommended once (free): an AWS Budgets alert at $10.

## Owner setup (each step needs the owner's decision)

1. Create an AWS account and choose the Paid plan, so that c7g.metal is
   available and any credits apply.
2. Request quota `L-1216C47A` (EC2, Running On-Demand Standard instances)
   = 64 in eu-north-1.
3. IAM → Identity providers → add `token.actions.githubusercontent.com`
   (audience `sts.amazonaws.com`).
4. IAM role `sila-s8-aws`:
   - trust policy: [`docs/aws/trust-policy.json`](aws/trust-policy.json)
     (only this repository's environment `sila-s8-aws`);
   - permissions: [`docs/aws/permissions-policy.json`](aws/permissions-policy.json).
     It allows c7g.metal only, in eu-north-1 only (`aws:RequestedRegion` on
     every mutating action), tagged `sila-s8`, Canonical images only, a
     root volume of at most 20 GB gp3, encrypted, at baseline IOPS and
     throughput, and termination of `sila-s8` instances only. No IAM
     actions and no Elastic IP. `aws_provision.py` refuses any other region.
5. IAM role `sila-s8-aws-deadline` (used only by EventBridge Scheduler):
   - trust policy: [`docs/aws/deadline-trust-policy.json`](aws/deadline-trust-policy.json);
   - permissions: [`docs/aws/deadline-permissions-policy.json`](aws/deadline-permissions-policy.json)
     (terminate instances tagged `sila-s8` in eu-north-1, and invoke the reaper; nothing else).
   The provisioning role may pass only this role, and only to
   `scheduler.amazonaws.com`.
6. GitHub → this repository → Settings → Environments: create `sila-s8-aws`
   with the owner as **required reviewer**, so every run waits for approval.
7. Repository variables (not secrets): `SILA_AWS_ROLE_ARN` (provisioning
   role), `SILA_AWS_SCHEDULER_ROLE_ARN` (deadline role); `SILA_AWS_REGION`
   stays `eu-north-1` (the project's region; prices and policies are verified for it).

## Procedure (after approval)

1. `s8-aws` workflow, action `quote`: reads type, price, offering and quota.
   Creates nothing.
2. With the owner's approval of `c7g.metal@eu-north-1@<USD>`, run action
   `create`. Inputs: lab SHA, collector public key, owner SSH public key,
   `max_hours` (2–4).
3. Action `check`, then collect the evidence as for Vultr:
   `collect.py fetch` over HTTPS, or `scp` with the owner's key.
4. `check_evidence.sh <dir> arm64-baremetal full d12685360fc59afff0fa683d9429e0c9db889e14`
   uses the same criteria as Vultr, with no exception for AWS.
5. Action `delete`, and confirm it reports "billing stopped".

## Not proven before a real run

- That Canonical's arm64 AMI boots this cloud-init on c7g.metal.
- That Let's Encrypt issues a certificate for `<ip>.sslip.io`. If it does
  not, collect the evidence over SSH.
- That AWS grants the quota increase.

`check` reports the first point within 20 minutes. The external
EventBridge deadline bounds the cost in every case, including a server
that never boots.
