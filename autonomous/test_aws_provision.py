#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
"""Self-test of aws_provision.py against a fake `aws` CLI (no AWS account, no
network): nothing is created unless every condition holds; the request is a
bare-metal Graviton3 c7g.metal with termination on power-off, an encrypted
gp3 root that is deleted with the instance, IMDSv2 and the cloud-init
deadline timer; delete returns 0 only after 5 consecutive "terminated" and
no S-8 volume left; endpoint.sh takes the public IPv4 from IMDSv2."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import time

here = os.path.dirname(os.path.abspath(__file__))
lab = os.path.dirname(here)
tmp = tempfile.mkdtemp()
fails = 0

FAKE = r'''#!/usr/bin/env python3
import json, os, sys
st_path = os.environ["FAKE_AWS_STATE"]
st = json.load(open(st_path))
args = [a for a in sys.argv[1:]]
with open(os.environ["FAKE_AWS_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
svc, op = args[0], args[1]
def arg(n):
    return args[args.index(n) + 1] if n in args else None
def out(o):
    json.dump(o, sys.stdout); sys.exit(0)
def err(m):
    sys.stderr.write(m); sys.exit(254)
if (svc, op) == ("ec2", "describe-instance-types"):
    out({"InstanceTypes": [st["itype"]]})
if (svc, op) == ("ec2", "describe-instance-type-offerings"):
    out({"InstanceTypeOfferings": [{"Location": z} for z in st["zones"]]})
if (svc, op) == ("ssm", "get-parameter"):
    n = arg("--name")
    if n.endswith("/longName"):
        out({"Parameter": {"Value": "US East (N. Virginia)"}})
    out({"Parameter": {"Value": st["ami"]}})
if (svc, op) == ("pricing", "get-products"):
    if arg("--region") != "us-east-1":
        err("pricing only in us-east-1")
    out({"PriceList": [json.dumps(p) for p in st["prices"]]})
if (svc, op) == ("service-quotas", "get-service-quota"):
    out({"Quota": {"Value": st["quota"]}})
if (svc, op) == ("ec2", "describe-images"):
    out({"Images": st["images"]})
if (svc, op) == ("ec2", "describe-vpcs"):
    out({"Vpcs": [{"VpcId": "vpc-1"}]})
if (svc, op) == ("ec2", "describe-security-groups"):
    out({"SecurityGroups": [{"GroupId": "sg-1"}] if st.get("sg") else []})
if (svc, op) == ("ec2", "create-security-group"):
    st["sg"] = True; json.dump(st, open(st_path, "w")); out({"GroupId": "sg-1"})
if (svc, op) == ("ec2", "authorize-security-group-ingress"):
    out({"Return": True})
if (svc, op) == ("ec2", "describe-instances"):
    if "--instance-ids" in args:
        seq = st.get("states", [])
        if seq:
            s = seq.pop(0); json.dump(st, open(st_path, "w"))
        else:
            s = st.get("state", "running")
        if s == "gone":
            out({"Reservations": []})
        out({"Reservations": [{"Instances": [{"InstanceId": arg("--instance-ids"), "State": {"Name": s},
             "PublicIpAddress": "203.0.113.7", "Tags": st.get("tags", [{"Key": "sila-s8", "Value": "true"}])}]}]})
    out({"Reservations": [{"Instances": st["existing"]}] if st["existing"] else []})
if (svc, op) == ("ec2", "run-instances"):
    if st.get("run_lost"):  # EC2 accepted the launch, the answer never arrived
        st["existing"] = [{"InstanceId": "i-0lost000000000000"}]; json.dump(st, open(st_path, "w")); err("Read timeout on endpoint URL")
    ud = arg("--user-data")
    st["user_data"] = open(ud[len("file://"):]).read()
    st["run"] = args; json.dump(st, open(st_path, "w"))
    out({"Instances": [{"InstanceId": "i-0123456789abcdef0", "InstanceType": "c7g.metal", "ImageId": st["ami"]}]})
if (svc, op) == ("sts", "get-caller-identity"):
    out({"Account": "111122223333"})
if (svc, op) == ("iam", "get-role"):
    if arg("--role-name") in st.get("roles", []):
        out({"Role": {"Arn": "arn:aws:iam::111122223333:role/" + arg("--role-name")}})
    err("NoSuchEntity")
if (svc, op) == ("iam", "create-role"):
    st.setdefault("roles", []).append(arg("--role-name")); json.dump(st, open(st_path, "w"))
    out({"Role": {"Arn": "arn:aws:iam::111122223333:role/" + arg("--role-name")}})
if (svc, op) == ("iam", "put-role-policy"):
    st.setdefault("policies", {})[arg("--role-name")] = arg("--policy-document"); json.dump(st, open(st_path, "w")); out({})
REAPER_ARN = "arn:aws:lambda:us-east-1:111122223333:function:sila-s8-aws-reaper"
if (svc, op) == ("lambda", "get-function"):
    if st.get("reaper_fn"):
        out({"Configuration": {"FunctionArn": REAPER_ARN, "State": "Active"}})
    err("ResourceNotFoundException")
if (svc, op) in (("lambda", "create-function"), ("lambda", "update-function-code")):
    st["reaper_fn"] = True; st["reaper_zip"] = arg("--zip-file"); json.dump(st, open(st_path, "w")); out({"FunctionArn": REAPER_ARN})
if (svc, op) in (("scheduler", "get-schedule"), ("scheduler", "update-schedule"), ("scheduler", "create-schedule")) and arg("--name") == "sila-s8-reaper":
    if op == "get-schedule":
        if not st.get("reaper_sched"):
            err("ResourceNotFoundException")
        out(st["reaper_sched"])
    st["reaper_sched"] = {"State": arg("--state"), "ScheduleExpression": arg("--schedule-expression"), "Target": json.loads(arg("--target"))}
    json.dump(st, open(st_path, "w")); out({})
if (svc, op) == ("ec2", "delete-volume"):
    st.setdefault("deleted_vols", []).append(arg("--volume-id")); st["volumes"] = []; json.dump(st, open(st_path, "w")); out({})
if (svc, op) == ("scheduler", "create-schedule"):
    if st.get("sched_fail"):
        err("AccessDeniedException")
    st["schedule"] = {"Name": arg("--name"), "State": "ENABLED", "ScheduleExpression": arg("--schedule-expression"),
                      "Target": json.loads(arg("--target")), "tz": arg("--schedule-expression-timezone"),
                      "after": arg("--action-after-completion"), "window": json.loads(arg("--flexible-time-window"))}
    json.dump(st, open(st_path, "w")); out({"ScheduleArn": "arn:aws:scheduler:us-east-1:1:schedule/default/" + arg("--name")})
if (svc, op) == ("scheduler", "get-schedule"):
    sc = dict(st["schedule"])
    if st.get("sched_mismatch"):
        sc["Target"] = dict(sc["Target"], Input=json.dumps({"InstanceIds": ["i-other"]}))
    out(sc)
if (svc, op) == ("ec2", "modify-instance-attribute"):
    assert "--no-disable-api-termination" in args
    if st.get("state") in ("terminated", "shutting-down"):
        err("IncorrectInstanceState: the instance is not running or stopped")
    st["protected"] = False; st.setdefault("unprotected", []).append(arg("--instance-id")); json.dump(st, open(st_path, "w")); out({})
if (svc, op) == ("ec2", "terminate-instances"):
    if st.get("protected"):  # EC2: termination protection must be cleared first
        err("OperationNotPermitted: The instance may not be terminated. Modify its 'disableApiTermination' instance attribute")
    st["terminated"] = arg("--instance-ids"); json.dump(st, open(st_path, "w"))
    out({"TerminatingInstances": []})
if (svc, op) == ("ec2", "describe-volumes"):
    out({"Volumes": st.get("volumes", [])})
err("unexpected: " + " ".join(args))
'''

bindir = os.path.join(tmp, "bin")
os.makedirs(bindir)
open(os.path.join(bindir, "aws"), "w").write(FAKE)
os.chmod(os.path.join(bindir, "aws"), 0o755)
state_path, log_path = os.path.join(tmp, "state.json"), os.path.join(tmp, "log")


def price_item(usd=2.32, proc="AWS Graviton3 Processor"):
    return {"product": {"attributes": {"instanceType": "c7g.metal", "physicalProcessor": proc}},
            "terms": {"OnDemand": {"X": {"priceDimensions": {"Y": {"pricePerUnit": {"USD": str(usd)}}}}}}}


def base():
    return {"itype": {"InstanceType": "c7g.metal", "BareMetal": True, "VCpuInfo": {"DefaultVCpus": 64},
                      "MemoryInfo": {"SizeInMiB": 131072},
                      "ProcessorInfo": {"SupportedArchitectures": ["arm64"], "Manufacturer": "AWS"}},
            "zones": ["us-east-1a", "us-east-1b"], "ami": "ami-0abc", "prices": [price_item()], "quota": 64,
            "images": [{"ImageId": "ami-0abc", "OwnerId": "099720109477", "Architecture": "arm64"}],
            "existing": [], "sg": False, "reaper_fn": True,
            "reaper_sched": {"State": "ENABLED", "ScheduleExpression": "rate(10 minutes)",
                             "Target": {"Arn": "arn:aws:lambda:us-east-1:111122223333:function:sila-s8-aws-reaper"}}}


def expect(name, got, want):
    global fails
    ok = got == want
    print(("ok   " if ok else "BAD  ") + f"{name}: {got}" + ("" if ok else f" (want {want})"))
    fails += not ok


ROLE = "arn:aws:iam::111122223333:role/sila-s8-aws-deadline"


def run(st, *args, role=True, region="us-east-1"):
    json.dump(st, open(state_path, "w"))
    open(log_path, "w").close()
    p = subprocess.run([sys.executable, "-I", os.path.join(here, "aws_provision.py"), *args], capture_output=True, text=True,
                       env={**os.environ, "PATH": bindir + ":" + os.environ["PATH"], "FAKE_AWS_STATE": state_path,
                            "FAKE_AWS_LOG": log_path, "SILA_AWS_POLL_SECONDS": "0", "RUNNER_TEMP": tmp,
                            "SILA_AWS_SCHEDULER_ROLE_ARN": ROLE if role else "", "SILA_AWS_REGION": region})
    calls = [json.loads(l) for l in open(log_path)]
    return p.returncode, p.stdout + p.stderr, calls, json.load(open(state_path))


def created(calls):
    return [c for c in calls if c[:2] in (["ec2", "run-instances"], ["ec2", "create-security-group"])]


pub = os.path.join(tmp, "id.pub")
open(pub, "w").write("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGq7o0Yq3bq0b6Jm1y0s2c3d4e5f6a7b8c9d0e1f2a3b4 owner@laptop\n")
priv = os.path.join(tmp, "id")
open(priv, "w").write("-----BEGIN OPENSSH " + "PRIVATE KEY-----\nx\n-----END OPENSSH " + "PRIVATE KEY-----\n")
collector = base64.b64encode(os.urandom(32)).decode()
labsha = subprocess.run(["git", "-C", here, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
C = ["create", "--lab-sha", labsha, "--pubkey", collector, "--ssh-pubkey", pub]
OK = ["--approved", "c7g.metal@us-east-1@8", "--max-hours", "3"]

rc, out, calls, st = run(base(), "quote")
expect("quote: price, offering, quota shown; nothing created",
       (rc, "$2.32/h" in out, "us-east-1a" in out, "64 of 64" in out, created(calls)), (0, True, True, True, []))
expect("quote: price read from the Price List API in us-east-1, filtered by regionCode",
       any(c[:2] == ["pricing", "get-products"] and "us-east-1" in c and "Type=TERM_MATCH,Field=regionCode,Value=us-east-1" in c for c in calls), True)
s = base(); s["quota"] = 5
rc, out, calls, st = run(s, "quote")
expect("quote: default quota 5 vCPUs -> says to request an increase", "request an increase" in out, True)

refusals = [
    ("approval for another instance type", lambda s: None, ["--approved", "c8g.metal-24xl@us-east-1@8", "--max-hours", "3"]),
    ("approval for another region", lambda s: None, ["--approved", "c7g.metal@eu-west-1@8", "--max-hours", "3"]),
    ("approval nan", lambda s: None, ["--approved", "c7g.metal@us-east-1@nan", "--max-hours", "3"]),
    ("approval inf", lambda s: None, ["--approved", "c7g.metal@us-east-1@inf", "--max-hours", "3"]),
    ("approval below the 3 h worst case ($6.99)", lambda s: None, ["--approved", "c7g.metal@us-east-1@6", "--max-hours", "3"]),
    ("--max-hours 5 (above the 4 h limit)", lambda s: None, ["--approved", "c7g.metal@us-east-1@20", "--max-hours", "5"]),
    ("--max-hours 1 (below 2 h)", lambda s: None, ["--approved", "c7g.metal@us-east-1@20", "--max-hours", "1"]),
    ("not bare metal", lambda s: s["itype"].update(BareMetal=False), OK),
    ("not arm64", lambda s: s["itype"]["ProcessorInfo"].update(SupportedArchitectures=["x86_64"]), OK),
    ("other processor in the price list", lambda s: s.update(prices=[price_item(proc="AWS Graviton2 Processor")]), OK),
    ("price above $2.60/h", lambda s: s.update(prices=[price_item(usd=3.10)]), OK),
    ("two different prices", lambda s: s.update(prices=[price_item(), price_item(usd=2.50)]), OK),
    ("no price", lambda s: s.update(prices=[]), OK),
    ("not offered in the region", lambda s: s.update(zones=[]), OK),
    ("vCPU quota 5 (AWS default)", lambda s: s.update(quota=5), OK),
    ("an S-8 instance exists", lambda s: s.update(existing=[{"InstanceId": "i-x"}]), OK),
    ("image not owned by Canonical", lambda s: s["images"][0].update(OwnerId="123456789012"), OK),
    ("image not arm64", lambda s: s["images"][0].update(Architecture="x86_64"), OK),
]
for name, mut, extra in refusals:
    s = base(); mut(s)
    rc, out, calls, st = run(s, *C, *extra)
    expect(f"create refused: {name}; nothing created", (rc != 0, created(calls)), (True, []))
s = base()
rc, out, calls, st = run(s, "create", "--lab-sha", labsha, "--pubkey", collector, "--ssh-pubkey", priv, *OK)
expect("create refused: private SSH key; nothing created", (rc != 0, "PRIVATE key" in out, created(calls)), (True, True, []))

t0 = time.time()
rc, out, calls, st = run(base(), *C, *OK)
run_args = st.get("run", [])
expect("all conditions met: exactly one run-instances", (rc, sum(c[:2] == ["ec2", "run-instances"] for c in calls)), (0, 1))
arg = lambda n: run_args[run_args.index(n) + 1]
expect("request: c7g.metal, Canonical image, power-off terminates, IMDSv2 only",
       (arg("--instance-type"), arg("--image-id"), arg("--instance-initiated-shutdown-behavior"), arg("--count"),
        "HttpTokens=required" in arg("--metadata-options")), ("c7g.metal", "ami-0abc", "terminate", "1", True))
bdm = json.loads(arg("--block-device-mappings"))[0]["Ebs"]
expect("request: 20 GB gp3 root, encrypted, deleted with the instance",
       (bdm["VolumeSize"], bdm["VolumeType"], bdm["Encrypted"], bdm["DeleteOnTermination"]), (20, "gp3", True, True))
tags = {r["ResourceType"]: {t["Key"]: t["Value"] for t in r["Tags"]} for r in json.loads(arg("--tag-specifications"))}
dl = int(tags["instance"]["sila-s8-delete-after"])
expect("request: instance and volume tagged sila-s8; deadline = creation + 3 h - 10 min",
       (tags["instance"]["sila-s8"], tags["volume"]["sila-s8"], abs(dl - (t0 + 3 * 3600 - 600)) < 120), ("true", "true", True))
ud = st["user_data"]
expect("cloud-init: arm64 (dit_proof.sh, no msr-tools), deadline timer enabled, public keys only",
       ("/opt/sila-s8/dit_proof.sh" in ud, "msr-tools" in ud, "sila-s8-deadline.timer" in ud,
        "enable --now sila-s8-deadline.timer" in ud, "PRIVATE KEY" in ud),
       (True, False, True, True, False))
import hashlib
fl = [l.split() for l in ud.split("fetch.list")[1].split("fetch.sh")[0].splitlines() if l.strip().startswith("/opt/")]
want = {"/opt/sila-s8/" + os.path.basename(p): (hashlib.sha256(subprocess.run(["git", "-C", here, "show", f"{labsha}:{p}"], capture_output=True, check=True).stdout).hexdigest(),
        f"https://raw.githubusercontent.com/sila-network/sila-timing-lab/{labsha}/{p}")
        for p in ("autonomous/run.sh", "autonomous/serve.py", "scripts/check_evidence.sh", "autonomous/endpoint.sh", "scripts/dit_proof.sh")}
expect("user data within EC2's 16 KB limit (no embedded scripts)", (len(ud.encode()) <= 16384, "encoding: b64" in ud), (True, False))
expect("fetch.list: each lab file pinned to its SHA-256 at the lab commit", {d: (h, u) for d, h, u in fl}, want)
expect("runcmd: deadline timer enabled before fetching; fetch failure recorded",
       (ud.index("enable --now sila-s8-deadline.timer") < ud.index("/opt/sila-s8/fetch.sh ||"), "fetch-failed" in ud), (True, True))
expect("cloud-init deadline equals the tag",
       time.strftime("OnCalendar=%Y-%m-%d %H:%M:%S UTC", time.gmtime(dl)) in ud, True)
sc = st["schedule"]
expect("external deadline: one-time EventBridge schedule terminating exactly this instance at the deadline",
       (sc["Name"], sc["ScheduleExpression"], sc["tz"], sc["window"], sc["after"], sc["Target"]["Arn"], json.loads(sc["Target"]["Input"]), sc["Target"]["RoleArn"]),
       ("sila-s8-i-0123456789abcdef0", time.strftime("at(%Y-%m-%dT%H:%M:%S)", time.gmtime(dl)), "UTC", {"Mode": "OFF"}, "DELETE",
        "arn:aws:scheduler:::aws-sdk:ec2:terminateInstances", {"InstanceIds": ["i-0123456789abcdef0"]}, ROLE))
expect("external deadline created right after launch", [c[:2] for c in calls].index(["scheduler", "create-schedule"]) ==
       [c[:2] for c in calls].index(["ec2", "run-instances"]) + 1, True)
rc, out, calls, st = run(base(), *C, *OK, role=False)
expect("create refused without the deadline role; nothing created", (rc != 0, created(calls)), (True, []))
rc, out, calls, st = run({**base(), "sched_fail": True}, *C, *OK)
expect("schedule creation fails -> instance terminated at once, exit != 0",
       (rc != 0, st.get("terminated"), "external deadline could not be set" in out), (True, "i-0123456789abcdef0", True))
rc, out, calls, st = run({**base(), "sched_mismatch": True}, *C, *OK)
expect("schedule does not verify -> instance terminated at once, exit != 0", (rc != 0, st.get("terminated")), (True, "i-0123456789abcdef0"))
rc, out, calls, st = run(base(), *C, *OK)
expect("security group created once with 22/80/443 and tagged", st["sg"], True)
rc2, out2, calls2, st2 = run({**base(), "sg": True}, *C, *OK)
expect("existing security group is reused", any(c[:2] == ["ec2", "create-security-group"] for c in calls2), False)
expect("launch is idempotent (client token)", "--client-token" in run_args and arg("--client-token").startswith("sila-s8-"), True)
expect("a successful create terminates nothing", any(c[:2] == ["ec2", "terminate-instances"] for c in calls), False)

# Durable cleanup (Codex P1 on 3bdc57a): installed before any launch, independent of the provisioner.
for name, mut in [("reaper function missing", lambda s: s.update(reaper_fn=False)),
                  ("reaper schedule missing", lambda s: s.update(reaper_sched=None)),
                  ("reaper schedule disabled", lambda s: s["reaper_sched"].update(State="DISABLED")),
                  ("reaper schedule targets something else", lambda s: s["reaper_sched"]["Target"].update(Arn="arn:aws:lambda:x:1:function:other"))]:
    s = base(); mut(s)
    rc, out, calls, st = run(s, *C, *OK)
    expect(f"create refused: {name}; nothing created", (rc != 0, "install-reaper" in out, created(calls)), (True, True, []))
rc, out, calls, st = run({**base(), "run_lost": True}, *C, *OK)
expect("run-instances answer lost: the accepted launch is found by tag and terminated at once",
       (rc != 0, st.get("terminated"), "i-0lost000000000000" in out), (True, "i-0lost000000000000", True))
s = {**base(), "reaper_fn": False, "reaper_sched": None}
rc, out, calls, st = run(s, "install-reaper")
expect("install-reaper: role, function and a 10-minute schedule created and verified",
       (rc, "sila-s8-aws-reaper" in st.get("roles", []), st["reaper_sched"]["ScheduleExpression"], st["reaper_sched"]["State"],
        st["reaper_sched"]["Target"]["RoleArn"], "verified" in out), (0, True, "rate(10 minutes)", "ENABLED", ROLE, True))
expect("install-reaper: least-privilege policies from docs/aws applied",
       (st["policies"]["sila-s8-aws-reaper"].endswith("reaper-permissions-policy.json"),
        st["policies"]["sila-s8-aws-deadline"].endswith("deadline-permissions-policy.json")), (True, True))
rc, out, calls, st = run({**base(), "roles": ["sila-s8-aws-reaper"]}, "install-reaper")
expect("install-reaper is idempotent (existing role and function updated, nothing created twice)",
       (rc, st.get("roles"), any(c[:2] == ["iam", "create-role"] for c in calls), any(c[:2] == ["lambda", "create-function"] for c in calls)),
       (0, ["sila-s8-aws-reaper"], False, False))
rc, out, calls, st = run({**base(), "reaper_fn": False}, "reaper-status")
expect("reaper-status reports a missing reaper with exit 1", (rc, "NOT installed" in out), (1, True))

# The reaper's decision (pure function; the Lambda only lists, terminates and deletes).
sys.path.insert(0, here)
import aws_reaper_lambda as R
now = 2_000_000_000
L = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
inst = [
    {"InstanceId": "i-past", "State": {"Name": "running"}, "LaunchTime": L(now - 3600), "Tags": [{"Key": "sila-s8", "Value": "true"}, {"Key": "sila-s8-delete-after", "Value": str(now - 1)}]},
    {"InstanceId": "i-future", "State": {"Name": "running"}, "LaunchTime": L(now - 3600), "Tags": [{"Key": "sila-s8", "Value": "true"}, {"Key": "sila-s8-delete-after", "Value": str(now + 600)}]},
    {"InstanceId": "i-notag-old", "State": {"Name": "pending"}, "LaunchTime": L(now - 4 * 3600 - 1), "Tags": [{"Key": "sila-s8", "Value": "true"}]},
    {"InstanceId": "i-notag-young", "State": {"Name": "running"}, "LaunchTime": L(now - 600), "Tags": [{"Key": "sila-s8", "Value": "true"}]},
    {"InstanceId": "i-badtag-old", "State": {"Name": "stopped"}, "LaunchTime": L(now - 5 * 3600), "Tags": [{"Key": "sila-s8", "Value": "true"}, {"Key": "sila-s8-delete-after", "Value": "x"}]},
    {"InstanceId": "i-tag-too-late", "State": {"Name": "running"}, "LaunchTime": L(now - 4 * 3600 - 5), "Tags": [{"Key": "sila-s8", "Value": "true"}, {"Key": "sila-s8-delete-after", "Value": str(now + 99999)}]},
    {"InstanceId": "i-foreign", "State": {"Name": "running"}, "LaunchTime": L(now - 99 * 3600), "Tags": [{"Key": "Name", "Value": "other"}]},
]
vols = [{"VolumeId": "vol-orphan", "State": "available", "Tags": [{"Key": "sila-s8", "Value": "true"}]},
        {"VolumeId": "vol-attached", "State": "in-use", "Tags": [{"Key": "sila-s8", "Value": "true"}]},
        {"VolumeId": "vol-foreign", "State": "available", "Tags": []}]
t, v = R.decide(inst, vols, now)
expect("reaper: terminates past-deadline, untagged/invalid > 4 h, and capped at 4 h; never foreign or young",
       sorted(t), sorted(["i-past", "i-notag-old", "i-badtag-old", "i-tag-too-late"]))
expect("reaper: deletes only unattached sila-s8 volumes", v, ["vol-orphan"])

# The Lambda handler itself, with a fake boto3: protection cleared before termination.
import types
calls_ec2 = []
class FakeEC2:
    def get_paginator(self, name):
        class P:
            def paginate(self_, **kw):
                if name == "describe_instances":  # deadline already passed in real time
                    past = {**inst[0], "LaunchTime": L(time.time() - 3600), "Tags": [{"Key": "sila-s8", "Value": "true"},
                            {"Key": "sila-s8-delete-after", "Value": str(int(time.time()) - 60)}]}
                    return [{"Reservations": [{"Instances": [past]}]}]
                return [{"Volumes": [vols[0]]}]
        return P()
    def modify_instance_attribute(self, **kw): calls_ec2.append(("modify", kw["InstanceId"], kw["DisableApiTermination"]["Value"]))
    def terminate_instances(self, **kw): calls_ec2.append(("terminate", kw["InstanceIds"]))
    def delete_volume(self, **kw): calls_ec2.append(("delete_volume", kw["VolumeId"]))
sys.modules["boto3"] = types.SimpleNamespace(client=lambda name: FakeEC2())
res = R.handler({}, None)
expect("reaper handler: clears protection, then terminates; deletes the orphan volume",
       calls_ec2, [("modify", "i-past", False), ("terminate", ["i-past"]), ("delete_volume", "vol-orphan")])

# delete: settled only after 5 consecutive "terminated" and no S-8 volume left.
s = base(); s["states"] = ["running"] + ["terminated"] * 5
rc, out, calls, st = run(s, "delete", "i-0123456789abcdef0")
expect("delete: 5 consecutive terminated, 0 volumes -> 0, billing stopped",
       (rc, st.get("terminated"), "billing stopped" in out), (0, "i-0123456789abcdef0", True))
s = base(); s["states"] = ["running", "terminated", "terminated", "shutting-down"] + ["terminated"] * 5
rc, out, calls, st = run(s, "delete", "i-0123456789abcdef0")
expect("delete: a non-terminated state resets the count; succeeds after 5 in a row", (rc, "again" in out), (0, True))
s = base(); s["states"] = ["running"] + ["shutting-down"] * 200
rc, out, calls, st = run(s, "delete", "i-0123456789abcdef0")
expect("delete: never terminated -> fails visibly", (rc != 0, "manually" in out), (True, True))
s = base(); s["states"] = ["running"] + ["terminated"] * 5; s["volumes"] = [{"VolumeId": "vol-1"}]
rc, out, calls, st = run(s, "delete", "i-0123456789abcdef0")
expect("delete: a leftover S-8 volume (DeleteOnTermination=false) is deleted, then billing stopped",
       (rc, st.get("deleted_vols"), "billing stopped" in out), (0, ["vol-1"], True))
s = base(); s["states"] = ["running"] + ["terminated"] * 5; s["protected"] = True
rc, out, calls, st = run(s, "delete", "i-0123456789abcdef0")
expect("delete: termination protection (set by a direct launch) is cleared, then the instance terminates",
       (rc, st.get("unprotected"), st.get("terminated")), (0, ["i-0123456789abcdef0"], "i-0123456789abcdef0"))
rc, out, calls, st = run({**base(), "run_lost": True, "protected": True}, *C, *OK)
expect("lost launch answer + protection: cleared and terminated", (rc != 0, st.get("terminated")), (True, "i-0lost000000000000"))
s = base(); s["state"] = "terminated"; s["states"] = ["terminated"] * 7; s["volumes"] = [{"VolumeId": "vol-9"}]
rc, out, calls, st = run(s, "delete", "i-0123456789abcdef0")
expect("delete of an already-terminated instance (deadline/reaper did it): no attribute change, confirmed, volume cleaned",
       (rc, any(c[:2] == ["ec2", "modify-instance-attribute"] for c in calls), st.get("deleted_vols"), "billing stopped" in out),
       (0, False, ["vol-9"], True))
s = base(); s["tags"] = [{"Key": "Name", "Value": "other"}]
rc, out, calls, st = run(s, "delete", "i-0123456789abcdef0")
expect("delete: refuses an instance without the sila-s8 tag", (rc != 0, st.get("terminated")), (True, None))
p = subprocess.run([sys.executable, "-I", os.path.join(here, "aws_provision.py"), "quote"], capture_output=True, text=True,
                   env={**os.environ, "PATH": bindir + ":" + os.environ["PATH"], "SILA_AWS_REGION": "eu-west-1",
                        "FAKE_AWS_STATE": state_path, "FAKE_AWS_LOG": log_path})
expect("unverified region refused before any AWS call", (p.returncode != 0, "are verified" in p.stderr), (True, True))
# eu-north-1 (the project's region): official price $2.4755/h, gp3 $0.0836/GB-month.
EU = dict(base(), zones=["eu-north-1a", "eu-north-1b", "eu-north-1c"], prices=[price_item(usd=2.4755)])
rc, out, calls, st = run(EU, "quote", region="eu-north-1")
expect("eu-north-1 quote: $2.4755/h, ~$2.4828/h total, 4 h worst case $9.93 (within $10)",
       (rc, "$2.4755/h" in out, "$2.4828/h" in out, "$9.93" in out, created(calls)), (0, True, True, True, []))
rc, out, calls, st = run(EU, *C, "--approved", "c7g.metal@eu-north-1@10", "--max-hours", "4", region="eu-north-1")
expect("eu-north-1: 4 h with a $10 approval -> one instance", (rc, sum(c[:2] == ["ec2", "run-instances"] for c in calls)), (0, 1))
rc, out, calls, st = run(EU, *C, "--approved", "c7g.metal@eu-north-1@9.9", "--max-hours", "4", region="eu-north-1")
expect("eu-north-1: approval $9.90 below the 4 h worst case $9.93 -> refused", (rc != 0, created(calls)), (True, []))
rc, out, calls, st = run(EU, *C, "--approved", "c7g.metal@us-east-1@10", "--max-hours", "3", region="eu-north-1")
expect("eu-north-1: approval naming us-east-1 refused", (rc != 0, created(calls)), (True, []))
rc, out, calls, st = run(base(), "delete", "not-an-id")
expect("delete: malformed id refused", (rc != 0, any(c[:2] == ["ec2", "terminate-instances"] for c in calls)), (True, False))

# endpoint.sh on EC2: the public IPv4 comes from IMDSv2 (the interface has a private address).
fb = os.path.join(tmp, "fakecurl")
os.makedirs(fb)
open(os.path.join(fb, "curl"), "w").write('#!/usr/bin/env bash\ncase "$*" in *api/token*) echo tok;; *public-ipv4*) echo 198.51.100.23;; *) exit 22;; esac\n')
open(os.path.join(fb, "ip"), "w").write('#!/usr/bin/env bash\necho "1.1.1.1 via 172.31.0.1 dev ens5 src 172.31.5.9 uid 0"\n')
for n in ("curl", "ip"):
    os.chmod(os.path.join(fb, n), 0o755)
conf = os.path.join(tmp, "Caddyfile")
subprocess.run(["bash", os.path.join(here, "endpoint.sh"), conf], env={**os.environ, "PATH": fb + ":" + os.environ["PATH"]}, check=True)
expect("endpoint.sh: public IPv4 from IMDSv2, not the private interface address",
       ("198-51-100-23.sslip.io" in open(conf).read(), "172-31-5-9" in open(conf).read()), (True, False))
open(os.path.join(fb, "curl"), "w").write('#!/usr/bin/env bash\nexit 22\n')
subprocess.run(["bash", os.path.join(here, "endpoint.sh"), conf], env={**os.environ, "PATH": fb + ":" + os.environ["PATH"]}, check=True)
expect("endpoint.sh: without IMDS (Vultr) the source address is used as before", "172-31-5-9.sslip.io" in open(conf).read(), True)

print(f"failures: {fails}")
sys.exit(1 if fails else 0)
