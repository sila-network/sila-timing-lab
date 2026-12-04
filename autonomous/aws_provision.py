#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
"""Fallback for the S-8 arm64 measurement: one AWS EC2 bare-metal Graviton3
server (c7g.metal, Neoverse V1, Armv8.4-A, FEAT_DIT), created and deleted
through the AWS CLI. Run from .github/workflows/s8-aws.yml, which obtains
short-lived credentials through GitHub OIDC (no stored key).

  aws_provision.py quote
  aws_provision.py create --lab-sha SHA --pubkey B64 --ssh-pubkey FILE.pub
                          --approved c7g.metal@REGION@MAXUSD [--max-hours H]
  aws_provision.py show   <instance id>
  aws_provision.py check  <instance id> [--minutes M]
  aws_provision.py delete <instance id>

quote and show only read. create sends nothing unless ALL of these hold:
  - the instance type is c7g.metal, reported by EC2 as bare metal and arm64
    with the processor "AWS Graviton3", and offered in the region;
  - the on-demand price from the AWS Price List API is known and at most
    MAX_PRICE_USD; the worst case (instance + public IPv4 + root volume for
    --max-hours) is within the approved MAXUSD and within BUDGET_USD;
  - --approved names this exact instance type, region and limit;
  - the vCPU quota for On-Demand Standard instances covers 64 vCPUs;
  - the image is Canonical's Ubuntu 24.04 arm64 image (SSM public parameter,
    owner 099720109477);
  - no S-8 instance exists (pending, running, stopping, stopped);
  - --ssh-pubkey is one OpenSSH PUBLIC key.

The instance is created with InstanceInitiatedShutdownBehavior=terminate,
an encrypted gp3 root volume with DeleteOnTermination, IMDSv2 only, and a
cloud-init whose systemd timer powers it off at the deadline (creation +
max-hours - 10 min). A power-off therefore TERMINATES it: billing stops
even if nobody deletes it. delete terminates it explicitly and returns 0
only when EC2 reports it terminated in 5 consecutive polls and no S-8
volume is left.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_cloud_init  # noqa: E402
import vultr_provision  # noqa: E402  (health check and signed /status, shared)

REGION = os.environ.get("SILA_AWS_REGION", "eu-north-1")
# Storage and IPv4 prices per verified region (AWS Price List API); the
# instance price is always read live. The project's region is eu-north-1
# (new AWS experience: resources only in the project's region); the IAM
# policies in docs/aws/ name it in aws:RequestedRegion.
REGION_PRICES = {
    "eu-north-1": {"gp3": 0.0836, "ipv4": 0.005},   # 2026-12-04
    "us-east-1": {"gp3": 0.08, "ipv4": 0.005},      # 2026-12-01
}
if REGION not in REGION_PRICES:
    raise SystemExit(f"region {REGION!r}: only {', '.join(REGION_PRICES)} are verified (prices, IAM policy)")
INSTANCE_TYPE = "c7g.metal"
PROCESSOR = "AWS Graviton3 Processor"   # Price List attribute physicalProcessor
VCPUS = 64
QUOTA_CODE = "L-1216C47A"               # Running On-Demand Standard (A, C, D, H, I, M, R, T, Z) instances
AMI_PARAM = "/aws/service/canonical/ubuntu/server/24.04/stable/current/arm64/hvm/ebs-gp3/ami-id"
CANONICAL = "099720109477"
LABEL = "sila-s8-arm64-aws"
ROOT_GB = 20
GP3_USD_GB_MONTH = REGION_PRICES[REGION]["gp3"]
IPV4_USD_H = REGION_PRICES[REGION]["ipv4"]  # in-use public IPv4
MAX_PRICE_USD = 2.60                    # refuse if c7g.metal costs more than this per hour (eu-north-1: $2.4755)
BUDGET_USD = 10.0
MAX_HOURS = 4.0
DEFAULT_HOURS = 3.0
LIVE = ["pending", "running", "stopping", "stopped", "shutting-down"]
# External deadline, independent of the guest: an EventBridge Scheduler
# one-time schedule calls ec2:TerminateInstances with this role
# (docs/aws/deadline-*.json) and deletes itself afterwards.
SCHEDULER_ROLE = os.environ.get("SILA_AWS_SCHEDULER_ROLE_ARN", "")
TERMINATE_TARGET = "arn:aws:scheduler:::aws-sdk:ec2:terminateInstances"
# Durable cleanup installed before any launch (aws_reaper_lambda.py): a Lambda
# function run every 10 minutes by a recurring schedule; create() refuses
# unless both exist and the schedule is enabled.
REAPER = "sila-s8-aws-reaper"
REAPER_SCHEDULE = "sila-s8-reaper"
DOCS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "aws")


# Optional named profile (e.g. one from `aws login --profile sila-s8`); an
# explicit --profile takes precedence over AWS_ACCESS_KEY_ID in the environment.
PROFILE = os.environ.get("SILA_AWS_PROFILE", "")


def aws(*args, region=REGION):
    prof = ["--profile", PROFILE] if PROFILE else []
    p = subprocess.run(["aws", *args, *prof, "--region", region, "--output", "json"], capture_output=True, text=True)
    if p.returncode != 0:
        raise SystemExit(f"aws {args[0]} {args[1] if len(args) > 1 else ''}: {p.stderr.strip()[:400]}")
    return json.loads(p.stdout or "{}")


def instance_type():
    d = aws("ec2", "describe-instance-types", "--instance-types", INSTANCE_TYPE)["InstanceTypes"]
    if len(d) != 1:
        raise SystemExit(f"{INSTANCE_TYPE} not described")
    t = d[0]
    if t.get("BareMetal") is not True:
        raise SystemExit(f"{INSTANCE_TYPE} is not reported as bare metal")
    if t.get("ProcessorInfo", {}).get("SupportedArchitectures") != ["arm64"]:
        raise SystemExit(f"{INSTANCE_TYPE} is not arm64")
    if t.get("VCpuInfo", {}).get("DefaultVCpus") != VCPUS:
        raise SystemExit(f"{INSTANCE_TYPE} does not have {VCPUS} vCPUs")
    return t


def zones():
    d = aws("ec2", "describe-instance-type-offerings", "--location-type", "availability-zone",
            "--filters", f"Name=instance-type,Values={INSTANCE_TYPE}")
    return sorted(o["Location"] for o in d.get("InstanceTypeOfferings", []))


def price():
    """On-demand Linux price per hour from the AWS Price List API (only in us-east-1)."""
    # regionCode, not the location name: the Price List says "EU (Stockholm)"
    # where SSM says "Europe (Stockholm)".
    filt = [f"Type=TERM_MATCH,Field={k},Value={v}" for k, v in (
        ("instanceType", INSTANCE_TYPE), ("regionCode", REGION), ("operatingSystem", "Linux"), ("tenancy", "Shared"),
        ("preInstalledSw", "NA"), ("capacitystatus", "Used"))]
    items = aws("pricing", "get-products", "--service-code", "AmazonEC2", "--filters", *filt, region="us-east-1")["PriceList"]
    found = set()
    for raw in items:
        it = json.loads(raw) if isinstance(raw, str) else raw
        if it["product"]["attributes"].get("physicalProcessor") != PROCESSOR:
            raise SystemExit(f"{INSTANCE_TYPE} is {it['product']['attributes'].get('physicalProcessor')}, not {PROCESSOR}")
        for term in it["terms"].get("OnDemand", {}).values():
            for dim in term["priceDimensions"].values():
                found.add(float(dim["pricePerUnit"]["USD"]))
    if len(found) != 1:
        raise SystemExit(f"no unique on-demand price for {INSTANCE_TYPE} in {REGION} (found {sorted(found)})")
    h = found.pop()
    if not 0 < h <= MAX_PRICE_USD:
        raise SystemExit(f"{INSTANCE_TYPE} costs ${h}/h, above the S-8 limit ${MAX_PRICE_USD}/h")
    return h


def hourly_total(h):
    return h + IPV4_USD_H + ROOT_GB * GP3_USD_GB_MONTH / 730.0


def quota():
    return float(aws("service-quotas", "get-service-quota", "--service-code", "ec2",
                     "--quota-code", QUOTA_CODE)["Quota"]["Value"])


def image():
    ami = aws("ssm", "get-parameter", "--name", AMI_PARAM)["Parameter"]["Value"]
    imgs = aws("ec2", "describe-images", "--image-ids", ami)["Images"]
    if len(imgs) != 1 or imgs[0].get("OwnerId") != CANONICAL or imgs[0].get("Architecture") != "arm64":
        raise SystemExit(f"{ami} is not Canonical's arm64 image")
    return ami


def unprotect_and_terminate(ids, known=None):
    """Clears termination protection (a direct launch may set it), then terminates.
    Instances already shutting down or terminated are left alone: EC2 changes the
    attribute only while an instance is running or stopped, and they need nothing."""
    todo = []
    for i in ids:
        if known and i in known:
            state = known[i]
        else:
            x = describe(i)
            state = x["State"]["Name"] if x else "gone"
        if state in ("shutting-down", "terminated", "gone"):
            print(f"{i}: already {state}")
            continue
        try:
            aws("ec2", "modify-instance-attribute", "--instance-id", i, "--no-disable-api-termination")
        except SystemExit as e:  # e.g. pending; termination below shows whether protection remains
            print(f"{i}: termination protection not changed ({e})")
        todo.append(i)
    if todo:
        aws("ec2", "terminate-instances", "--instance-ids", *todo)


def s8_instances():
    d = aws("ec2", "describe-instances", "--filters", "Name=tag:sila-s8,Values=true",
            f"Name=instance-state-name,Values={','.join(LIVE)}")
    return [i for r in d.get("Reservations", []) for i in r.get("Instances", [])]


def describe(iid):
    d = aws("ec2", "describe-instances", "--instance-ids", iid)
    xs = [i for r in d.get("Reservations", []) for i in r.get("Instances", [])]
    return xs[0] if xs else None


def security_group():
    """The S-8 security group of the default VPC (22/80/443), created once if missing."""
    vpc = aws("ec2", "describe-vpcs", "--filters", "Name=is-default,Values=true")["Vpcs"]
    if len(vpc) != 1:
        raise SystemExit("no default VPC in this region")
    vid = vpc[0]["VpcId"]
    g = aws("ec2", "describe-security-groups", "--filters", f"Name=vpc-id,Values={vid}",
            "Name=group-name,Values=sila-s8")["SecurityGroups"]
    if g:
        return g[0]["GroupId"]
    gid = aws("ec2", "create-security-group", "--group-name", "sila-s8", "--vpc-id", vid,
              "--description", "SILA S-8: SSH (key only), HTTP/HTTPS result endpoint",
              "--tag-specifications", "ResourceType=security-group,Tags=[{Key=sila-s8,Value=true}]")["GroupId"]
    aws("ec2", "authorize-security-group-ingress", "--group-id", gid, "--ip-permissions",
        json.dumps([{"IpProtocol": "tcp", "FromPort": p, "ToPort": p, "IpRanges": [{"CidrIp": "0.0.0.0/0"}]}
                    for p in (22, 80, 443)]))
    return gid


def quote():
    t = instance_type()
    h = price()
    z = zones()
    q = quota()
    tot = hourly_total(h)
    print(f"{INSTANCE_TYPE} in {REGION}: {t['ProcessorInfo'].get('Manufacturer', '')} {PROCESSOR}, bare metal, "
          f"{VCPUS} vCPUs, {t['MemoryInfo']['SizeInMiB'] // 1024} GiB; ${h}/h on demand (AWS Price List)")
    print(f"with public IPv4 ${IPV4_USD_H}/h and {ROOT_GB} GB gp3 root: ${tot:.4f}/h; "
          f"2 h ${2 * tot:.2f}; worst case {DEFAULT_HOURS:g} h ${DEFAULT_HOURS * tot:.2f}, "
          f"{MAX_HOURS:g} h ${MAX_HOURS * tot:.2f} (budget ${BUDGET_USD:g}); excl. tax, billed per second")
    print(f"offered in: {', '.join(z) or 'none'}")
    print(f"vCPU quota (On-Demand Standard): {q:g} of {VCPUS} needed" + ("" if q >= VCPUS else " -> request an increase first"))
    return 0


def create(a):
    if not 2.0 <= a.max_hours <= MAX_HOURS:
        raise SystemExit(f"--max-hours must be between 2 and {MAX_HOURS:g}")
    want = f"{INSTANCE_TYPE}@{REGION}@"
    if not a.approved.startswith(want):
        raise SystemExit(f"--approved must be {want}<max USD> as approved by the owner")
    try:
        limit = float(a.approved[len(want):])
    except ValueError:
        raise SystemExit("--approved must end in a dollar amount")
    if not math.isfinite(limit) or limit <= 0:
        raise SystemExit("--approved must end in a finite, positive dollar amount")
    if not SCHEDULER_ROLE.startswith("arn:aws:iam::") or not SCHEDULER_ROLE.endswith(":role/sila-s8-aws-deadline"):
        raise SystemExit("SILA_AWS_SCHEDULER_ROLE_ARN must name the role sila-s8-aws-deadline (external deadline)")
    ssh_pubkey = open(a.ssh_pubkey).read()
    if "PRIVATE KEY" in ssh_pubkey:
        raise SystemExit("--ssh-pubkey names a PRIVATE key; give the .pub file")
    instance_type()
    worst = hourly_total(price()) * a.max_hours
    if worst > limit or worst > BUDGET_USD:
        raise SystemExit(f"worst case ${worst:.2f} ({a.max_hours:g} h) exceeds the approved ${limit:g} or the budget ${BUDGET_USD:g}")
    if not zones():
        raise SystemExit(f"{INSTANCE_TYPE} is not offered in {REGION}")
    if quota() < VCPUS:
        raise SystemExit(f"vCPU quota below {VCPUS}: request an increase of {QUOTA_CODE} first")
    if s8_instances():
        raise SystemExit("an S-8 instance already exists; refusing to create a second one")
    if not reaper_ok():
        raise SystemExit(f"durable cleanup not installed or not enabled ({REAPER}, schedule {REAPER_SCHEDULE}): run install-reaper first")
    ami = image()
    deadline = int(time.time()) + int(a.max_hours * 3600) - 600
    user_data = build_cloud_init.build(a.pubkey, a.lab_sha, ssh_pubkey, arch="arm64", poweroff_at=deadline, fetch=True)
    gid = security_group()
    tags = [{"Key": "sila-s8", "Value": "true"}, {"Key": "Name", "Value": LABEL},
            {"Key": "sila-s8-delete-after", "Value": str(deadline)}]
    ud = os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "sila-s8-user-data.yaml")
    with open(ud, "w") as f:
        f.write(user_data)
    token = f"sila-s8-{deadline}"
    try:
        d = aws("ec2", "run-instances", "--instance-type", INSTANCE_TYPE, "--image-id", ami, "--count", "1",
                "--client-token", token,
            "--security-group-ids", gid, "--instance-initiated-shutdown-behavior", "terminate",
            "--metadata-options", "HttpTokens=required,HttpEndpoint=enabled",
            "--block-device-mappings", json.dumps([{"DeviceName": "/dev/sda1", "Ebs": {
                "VolumeSize": ROOT_GB, "VolumeType": "gp3", "DeleteOnTermination": True, "Encrypted": True}}]),
                "--tag-specifications", json.dumps([{"ResourceType": r, "Tags": tags} for r in ("instance", "volume")]),
                "--user-data", f"file://{ud}")
    except SystemExit as e:
        # The launch may have been accepted although its answer was lost:
        # find it by its tag and terminate it (the reaper is the backstop).
        live = s8_instances()
        if live:
            unprotect_and_terminate([x["InstanceId"] for x in live])
        raise SystemExit(f"run-instances failed ({e}); S-8 instances found and terminated: {[x['InstanceId'] for x in live]}")
    i = d["Instances"][0]
    iid = i["InstanceId"]
    print(json.dumps({k: i.get(k) for k in ("InstanceId", "InstanceType", "ImageId", "LaunchTime")}, default=str))
    try:
        external_deadline(iid, deadline)
    except SystemExit as e:
        # Without the external deadline the cost bound does not hold: stop now.
        print(f"ALERT: external deadline not set ({e}); terminating {iid} now")
        unprotect_and_terminate([iid])
        raise SystemExit(f"{iid} terminated: the external deadline could not be set")
    print(f"termination deadline (EventBridge Scheduler and guest power-off): {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(deadline))}")
    print(f"NEXT: aws_provision.py check {i['InstanceId']}; after collecting the evidence: aws_provision.py delete {i['InstanceId']}")
    return 0


def external_deadline(iid, deadline):
    """One-time schedule that terminates the instance at the deadline even if
    the guest never boots and nobody acts; verified after creation."""
    name = f"sila-s8-{iid}"
    at = time.strftime("at(%Y-%m-%dT%H:%M:%S)", time.gmtime(deadline))
    target = {"Arn": TERMINATE_TARGET, "RoleArn": SCHEDULER_ROLE, "Input": json.dumps({"InstanceIds": [iid]})}
    aws("scheduler", "create-schedule", "--name", name, "--schedule-expression", at,
        "--schedule-expression-timezone", "UTC", "--flexible-time-window", json.dumps({"Mode": "OFF"}),
        "--action-after-completion", "DELETE", "--target", json.dumps(target))
    g = aws("scheduler", "get-schedule", "--name", name)
    if (g.get("State") != "ENABLED" or g.get("ScheduleExpression") != at
            or json.loads(g.get("Target", {}).get("Input", "{}")) != {"InstanceIds": [iid]}
            or g.get("Target", {}).get("Arn") != TERMINATE_TARGET):
        raise SystemExit(f"schedule {name} does not match")
    print(f"external deadline: schedule {name} {at} UTC -> ec2:TerminateInstances {iid} (verified)")


def reaper_ok():
    try:
        f = aws("lambda", "get-function", "--function-name", REAPER)["Configuration"]
        g = aws("scheduler", "get-schedule", "--name", REAPER_SCHEDULE)
    except SystemExit:
        return False
    return (f.get("State") in (None, "Active") and g.get("State") == "ENABLED"
            and g.get("Target", {}).get("Arn") == f.get("FunctionArn") and g.get("ScheduleExpression") == "rate(10 minutes)")


def install_reaper():
    """One-time, free: Lambda role + function + recurring schedule (idempotent)."""
    import tempfile
    import zipfile
    acc = aws("sts", "get-caller-identity")["Account"]
    trust = json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"},
                         "Action": "sts:AssumeRole", "Condition": {"StringEquals": {"aws:SourceAccount": acc}}}]})
    try:
        role = aws("iam", "get-role", "--role-name", REAPER)["Role"]["Arn"]
    except SystemExit:
        role = aws("iam", "create-role", "--role-name", REAPER, "--assume-role-policy-document", trust,
                   "--tags", "Key=sila-s8,Value=true", "--description", "SILA S-8 reaper Lambda")["Role"]["Arn"]
    aws("iam", "put-role-policy", "--role-name", REAPER, "--policy-name", "reap-sila-s8-only",
        "--policy-document", f"file://{os.path.join(DOCS, 'reaper-permissions-policy.json')}")
    if not SCHEDULER_ROLE.endswith(":role/sila-s8-aws-deadline"):
        raise SystemExit("SILA_AWS_SCHEDULER_ROLE_ARN must name the role sila-s8-aws-deadline")
    aws("iam", "put-role-policy", "--role-name", "sila-s8-aws-deadline", "--policy-name", "terminate-sila-s8-only",
        "--policy-document", f"file://{os.path.join(DOCS, 'deadline-permissions-policy.json')}")
    z = os.path.join(tempfile.mkdtemp(), "reaper.zip")
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(os.path.join(os.path.dirname(os.path.abspath(__file__)), "aws_reaper_lambda.py"), "aws_reaper_lambda.py")
    try:
        fn = aws("lambda", "get-function", "--function-name", REAPER)["Configuration"]["FunctionArn"]
        aws("lambda", "update-function-code", "--function-name", REAPER, "--zip-file", f"fileb://{z}")
    except SystemExit:
        for _ in range(12):  # a new role needs a few seconds before Lambda accepts it
            try:
                fn = aws("lambda", "create-function", "--function-name", REAPER, "--runtime", "python3.13",
                         "--architectures", "arm64", "--handler", "aws_reaper_lambda.handler", "--role", role,
                         "--timeout", "60", "--memory-size", "128", "--zip-file", f"fileb://{z}",
                         "--tags", "sila-s8=true")["FunctionArn"]
                break
            except SystemExit:
                time.sleep(float(os.environ.get("SILA_AWS_POLL_SECONDS", "10")))
        else:
            raise SystemExit(f"could not create {REAPER}")
    target = json.dumps({"Arn": fn, "RoleArn": SCHEDULER_ROLE})
    args = ["--name", REAPER_SCHEDULE, "--schedule-expression", "rate(10 minutes)", "--state", "ENABLED",
            "--flexible-time-window", json.dumps({"Mode": "OFF"}), "--target", target]
    try:
        aws("scheduler", "get-schedule", "--name", REAPER_SCHEDULE)
        aws("scheduler", "update-schedule", *args)
    except SystemExit:
        aws("scheduler", "create-schedule", *args)
    if not reaper_ok():
        raise SystemExit("reaper installed but does not verify")
    print(f"durable cleanup installed and verified: {REAPER} every 10 minutes (terminates sila-s8 instances past their "
          f"deadline or 4 h old, deletes unattached sila-s8 volumes)")
    return 0


def show(iid):
    i = describe(iid)
    if not i:
        print(f"{iid}: not found")
        return 4
    print(json.dumps({"InstanceId": i["InstanceId"], "State": i["State"]["Name"], "Type": i.get("InstanceType"),
                      "PublicIp": i.get("PublicIpAddress"), "LaunchTime": i.get("LaunchTime"),
                      "Tags": {t["Key"]: t["Value"] for t in i.get("Tags", [])}}, default=str))
    return 0


def check(iid, minutes, interval=30):
    """Read-only, like vultr_provision.check: 0 = phase 1 ok, 2 = no answer in time, 3 = failure, 4 = gone."""
    end = time.time() + minutes * 60
    last = None
    while True:
        i = describe(iid)
        state = i["State"]["Name"] if i else "gone"
        if state in ("shutting-down", "terminated", "gone"):
            print(f"{iid}: {state}")
            return 4
        ip = i.get("PublicIpAddress", "")
        phase = vultr_provision.health(ip) if ip else None
        line = f"ec2 state={state} ip={ip or '-'} health={phase or 'no answer'}"
        if line != last:
            print(time.strftime("%H:%M:%SZ", time.gmtime()), line, flush=True)
            last = line
        p = (phase or "").split(" ", 1)[-1]
        if p.startswith("failed"):
            print(f"ALERT: the server reports a failed run ({p}). Collect what is useful, then delete it.")
            return 3
        if p.startswith(("phase 1: ok", "phase 2", "measuring", "resuming", "evaluating", "done", "already finished")):
            print("phase 1 ok: SSH, firewall, cloud-init, GitHub, Go, SILA and the DIT proof verified on the server")
            return 0
        if time.time() >= end:
            print(f"ALERT: phase 1 not reached within {minutes:g} min (health: {phase or 'no answer'}). Delete it now.")
            return 2
        time.sleep(interval)


def delete(iid, confirmations=5, polls=90, interval=None):
    """Terminates the instance; 0 only when it reads terminated in `confirmations`
    consecutive polls and no S-8 volume is left (billing for both has stopped)."""
    interval = float(os.environ.get("SILA_AWS_POLL_SECONDS", "10")) if interval is None else interval
    i = describe(iid)
    if not i or {"Key": "sila-s8", "Value": "true"} not in i.get("Tags", []):
        raise SystemExit(f"{iid} is not an S-8 instance; not touching it")
    unprotect_and_terminate([iid], known={iid: i["State"]["Name"]})
    streak = 0
    for _ in range(polls):
        i = describe(iid)
        state = i["State"]["Name"] if i else "gone"
        if state in ("terminated", "gone"):
            streak += 1
            if streak >= confirmations:
                break
        else:
            if streak:
                print(f"{iid}: reported {state} again after terminated; waiting for {confirmations} in a row")
            streak = 0
        time.sleep(interval)
    else:
        print(f"ALERT: {iid} not confirmed terminated; terminate it manually in the EC2 console and check billing")
        return 1
    left = aws("ec2", "describe-volumes", "--filters", "Name=tag:sila-s8,Values=true", "Name=status,Values=available")["Volumes"]
    for v in left:  # e.g. launched with DeleteOnTermination=false
        aws("ec2", "delete-volume", "--volume-id", v["VolumeId"])
        print(f"deleted leftover S-8 volume {v['VolumeId']}")
    time.sleep(interval)
    vols = aws("ec2", "describe-volumes", "--filters", "Name=tag:sila-s8,Values=true")["Volumes"]
    if vols:
        print(f"ALERT: S-8 volumes left: {[v['VolumeId'] for v in vols]}; delete them manually")
        return 1
    print(f"{iid}: terminated ({confirmations} consecutive confirmations), 0 S-8 volumes; "
          "instance, volume and public IPv4 billing stopped")
    return 0


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("quote")
    c = sub.add_parser("create")
    c.add_argument("--lab-sha", required=True)
    c.add_argument("--pubkey", required=True)
    c.add_argument("--ssh-pubkey", required=True)
    c.add_argument("--approved", required=True)
    c.add_argument("--max-hours", type=float, default=DEFAULT_HOURS)
    sub.add_parser("install-reaper")
    sub.add_parser("reaper-status")
    for n in ("show", "delete"):
        sub.add_parser(n).add_argument("id")
    k = sub.add_parser("check")
    k.add_argument("id")
    k.add_argument("--minutes", type=float, default=20)
    a = ap.parse_args(argv)
    if a.cmd in ("show", "check", "delete") and not a.id.startswith("i-"):
        raise SystemExit("instance id must start with i-")
    if a.cmd == "quote":
        return quote()
    if a.cmd == "install-reaper":
        return install_reaper()
    if a.cmd == "reaper-status":
        ok = reaper_ok()
        print(f"durable cleanup {REAPER}: {'installed and enabled' if ok else 'NOT installed or not enabled'}")
        return 0 if ok else 1
    if a.cmd == "create":
        return create(a)
    if a.cmd == "show":
        return show(a.id)
    if a.cmd == "check":
        return check(a.id, a.minutes)
    return delete(a.id)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
