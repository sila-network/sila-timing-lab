# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
"""Durable cleanup for the S-8 AWS fallback (Lambda, every 10 minutes via
EventBridge Scheduler), installed BEFORE any launch and independent of the
provisioner: if the provisioner never learns an instance id (lost
RunInstances response, interrupted process), a direct launch skips its
checks, or a tagged volume survives its instance, this still ends billing.

Every run:
  - terminates each instance tagged sila-s8=true (pending, running,
    stopping, stopped) whose sila-s8-delete-after tag has passed; an instance
    with a missing or invalid tag is terminated MAX_AGE_S after launch;
  - deletes each volume tagged sila-s8=true that is not attached (state
    "available"), e.g. one launched with DeleteOnTermination=false.
It touches nothing without the sila-s8=true tag.
"""
import datetime as dt
import os

MAX_AGE_S = int(os.environ.get("SILA_MAX_AGE_S", "14400"))   # 4 h, the longest approved run
LIVE = ["pending", "running", "stopping", "stopped"]


def _tags(x):
    return {t["Key"]: t["Value"] for t in x.get("Tags", [])}


def decide(instances, volumes, now):
    """Pure decision (tested without AWS): (instance ids to terminate, volume ids to delete)."""
    term = []
    for i in instances:
        tags = _tags(i)
        if tags.get("sila-s8") != "true" or i.get("State", {}).get("Name") not in LIVE:
            continue
        launched = i["LaunchTime"]
        if isinstance(launched, str):
            launched = dt.datetime.fromisoformat(launched.replace("Z", "+00:00"))
        limit = launched.timestamp() + MAX_AGE_S
        try:
            limit = min(limit, int(tags["sila-s8-delete-after"]))
        except (KeyError, ValueError):
            pass
        if now >= limit:
            term.append(i["InstanceId"])
    vols = [v["VolumeId"] for v in volumes if _tags(v).get("sila-s8") == "true" and v.get("State") == "available"]
    return term, vols


def handler(event, context):
    import boto3  # Lambda runtime
    ec2 = boto3.client("ec2")
    inst = [i for p in ec2.get_paginator("describe_instances").paginate(
                Filters=[{"Name": "tag:sila-s8", "Values": ["true"]}, {"Name": "instance-state-name", "Values": LIVE}])
            for r in p["Reservations"] for i in r["Instances"]]
    vols = [v for p in ec2.get_paginator("describe_volumes").paginate(
                Filters=[{"Name": "tag:sila-s8", "Values": ["true"]}, {"Name": "status", "Values": ["available"]}])
            for v in p["Volumes"]]
    term, dele = decide(inst, vols, dt.datetime.now(dt.timezone.utc).timestamp())
    for i in term:
        # A launch with DisableApiTermination=true cannot be terminated until
        # the protection is cleared (EC2 documentation); clear it first. EC2
        # changes it only for running or stopped instances: a failure here must
        # not stop the run (termination then reports any remaining protection).
        try:
            ec2.modify_instance_attribute(InstanceId=i, DisableApiTermination={"Value": False})
        except Exception as e:
            print({"instance": i, "protection_not_changed": type(e).__name__})
    if term:
        ec2.terminate_instances(InstanceIds=term)
    for v in dele:
        ec2.delete_volume(VolumeId=v)
    result = {"instances_seen": len(inst), "terminated": term, "volumes_deleted": dele}
    print(result)
    return result
