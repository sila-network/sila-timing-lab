#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
"""Self-test of vultr_provision.py against local mocks of the Vultr and
GitHub APIs: nothing billable is ever created unless the owner's approval
matches, the SSH key is a public key and no S-8 server exists; the request
carries no secret; no billing guard is required (deletion is manual); and
"check" only reads (never deletes) and reports phase 1, failure or silence."""
import base64
import datetime as dt
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading

here = os.path.dirname(os.path.abspath(__file__))
now = dt.datetime.now(dt.timezone.utc)
st = {"servers": [], "avail": True, "avail_arm": False, "os": [{"id": 2284, "name": "Ubuntu 24.04 LTS x64", "arch": "x64", "family": "ubuntu"}], "posts": [], "deletes": [], "health": None, "server": None}


class Mock(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        p = self.path
        if p.startswith("/health"):
            if st["health"] is None:
                return self.send(502, {})
            b = st["health"].encode()
            self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
            return
        if p.startswith("/bare-metals/"):
            if st.get("get_seq"):  # scripted GET answers for the delete tests
                code = st["get_seq"].pop(0)
                st["servers"] = [{"id": p.split("/")[2]}] if code == 200 else []
                return self.send(code, {"bare_metal": {"id": p.split("/")[2]}} if code == 200 else {"error": "not found"})
            return self.send(200, {"bare_metal": st["server"]}) if st["server"] else self.send(404, {"error": "not found"})
        if p.startswith("/plans-metal"):
            return self.send(200, {"plans_metal": [{"id": "vbm-6c-32gb-amd", "cpu_model": "EPYC 4245P", "hourly_cost": 0.41,
                                                    "monthly_cost": 295, "cpu_cores": 6, "cpu_threads": 12, "ram": 32768, "locations": ["ewr"]},
                                                   {"id": "vbm-72c-480gb-gh200-gpu", "cpu_model": st.get("gh200_cpu", "Grace Neoverse V2"), "hourly_cost": 1.99,
                                                    "monthly_cost": 1450, "cpu_cores": 72, "cpu_threads": 72, "ram": 491520, "locations": []}]})
        if p.startswith("/os"):
            return self.send(200, {"os": st["os"]})
        if p.startswith("/regions/"):
            return self.send(200, {"available_plans": (["vbm-6c-32gb-amd"] if st["avail"] else []) +
                                                     (["vbm-72c-480gb-gh200-gpu"] if st["avail_arm"] else [])})
        if p.startswith("/bare-metals"):
            return self.send(200, {"bare_metals": st["servers"]})
        if p.startswith("/account"):
            return self.send(200, {"account": {"balance": -50, "pending_charges": 0}})
        self.send(404, {})

    def do_DELETE(self):
        st["deletes"].append(self.path)
        self.send(204, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        st["posts"].append((self.path, body, dict(self.headers)))
        self.send(202, {"bare_metal": {"id": "new-id", "label": body["label"], "tags": body["tags"], "status": "pending",
                                       "main_ip": "", "region": body["region"], "plan": body["plan"], "date_created": now.isoformat()}})


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Mock)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_address[1]}"
tmp = tempfile.mkdtemp()
pub = os.path.join(tmp, "id.pub")
open(pub, "w").write("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGq7o0Yq3bq0b6Jm1y0s2c3d4e5f6a7b8c9d0e1f2a3b4 owner@laptop\n")
priv = os.path.join(tmp, "id")
open(priv, "w").write("-----BEGIN OPENSSH " + "PRIVATE KEY-----\nnot-a-key\n-----END OPENSSH " + "PRIVATE KEY-----\n")
collector = base64.b64encode(os.urandom(32)).decode()
lab = subprocess.run(["git", "-C", here, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
fails = 0


def expect(name, got, want):
    global fails
    ok = got == want
    print(("ok   " if ok else "BAD  ") + f"{name}: {got}" + ("" if ok else f" (want {want})"))
    fails += not ok


def run(*args):
    st["posts"].clear()
    p = subprocess.run([sys.executable, "-I", os.path.join(here, "vultr_provision.py"), *args],
                       env={**os.environ, "VULTR_API_URL": URL, "S8_HEALTH_URL": URL + "/health?ip={ip}", "VULTR_API_KEY": "vk-secret-never-sent-in-body"},
                       capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr, len(st["posts"])


create = ["create", "--region", "ewr", "--lab-sha", lab, "--pubkey", collector, "--ssh-pubkey", pub]
rc, out, posts = run(*create, "--approved", "vbm-6c-32gb-amd@ewr@2")
expect("approval below the 6 h worst case ($2.46): refused, nothing created", (rc != 0, posts), (True, 0))
for bad in ("nan", "inf", "-1", "0", "", "3usd"):
    rc, out, posts = run(*create, "--approved", f"vbm-6c-32gb-amd@ewr@{bad}", "--max-hours", "2")
    expect(f"approval limit {bad!r}: refused, nothing created", (rc != 0, posts), (True, 0))
rc, out, posts = run(*create, "--approved", "vbm-6c-32gb-amd@ams@3")
expect("approval for another region: refused, nothing created", (rc != 0, posts), (True, 0))
A = ["--approved", "vbm-6c-32gb-amd@ewr@3"]
rc, out, posts = run("create", "--region", "ewr", "--lab-sha", lab, "--pubkey", collector, "--ssh-pubkey", priv, *A)
expect("private key given as SSH key: refused, nothing created", (rc != 0, "PRIVATE key" in out, posts), (True, True, 0))
st["servers"] = [{"id": "x", "label": "sila-s8-amd64", "tags": ["sila-s8"]}]
rc, out, posts = run(*create, *A)
expect("an S-8 server exists: refused (never a second one)", (rc != 0, "second" in out, posts), (True, True, 0))
st["servers"] = []
st["avail"] = False
rc, out, posts = run(*create, *A)
expect("plan unavailable: refused", (rc != 0, posts), (True, 0))
st["avail"] = True
rc, out, posts = run("quote", "--region", "ewr")
expect("quote creates nothing", (rc, posts), (0, 0))
rc, out, posts = run(*create, *A)
expect("all conditions met: exactly one server requested", (rc, posts), (0, 1))
path, body, headers = st["posts"][0]
ud = base64.b64decode(body["user_data"]).decode()
deadline = int([t for t in body["tags"] if t.startswith("sila-s8-delete-after=")][0].split("=")[1])
expect("request: plan, label, guard tag", (path, body["plan"], body["label"], "sila-s8" in body["tags"]), ("/bare-metals", "vbm-6c-32gb-amd", "sila-s8-amd64", True))
expect("request: delete-after = creation + 5 h 50 min", abs(deadline - (now.timestamp() + 350 * 60)) < 120, True)
expect("request: cloud-init carries the SSH public key, no private key, no API key",
       ("ssh-ed25519 AAAAC3Nza" in ud, "PRIVATE KEY" in ud, "vk-secret" in json.dumps(body)), (True, False, False))
expect("x64 request: Ubuntu image 2284, msr-tools, no dit_proof.sh", (body["os_id"], "msr-tools" in ud, "dit_proof" in ud), (2284, True, False))
rc, out, posts = run(*create, "--approved", "vbm-6c-32gb-amd@ewr@2")
expect("$2 approval with the default 6 h ceiling ($2.46): refused", (rc != 0, posts), (True, 0))
rc, out, posts = run(*create, "--approved", "vbm-6c-32gb-amd@ewr@2", "--max-hours", "4")
dl = int([t for t in st["posts"][0][1]["tags"] if t.startswith("sila-s8-delete-after=")][0].split("=")[1]) if posts else 0
expect("$2 approval with --max-hours 4 ($1.64): one server, delete-after = creation + 3 h 50 min",
       (rc, posts, abs(dl - (now.timestamp() + 4 * 3600 - 600)) < 120), (0, 1, True))
rc, out, posts = run(*create, "--approved", "vbm-6c-32gb-amd@ewr@2", "--max-hours", "5")
expect("$2 approval with --max-hours 5 ($2.05): refused", (rc != 0, posts), (True, 0))
rc, out, posts = run(*create, "--approved", "vbm-6c-32gb-amd@ewr@3", "--max-hours", "0.5")
expect("--max-hours below 1: refused", (rc != 0, posts), (True, 0))
rc, out, posts = run(*create, "--approved", "vbm-6c-32gb-amd@ewr@3")
expect("no billing guard is required; output points to check and manual deletion",
       ("check new-id" in out, "Deletion is manual" in out, "guard" in out.lower()), (True, True, False))
expect("create never deletes anything", st["deletes"], [])

# check: read-only follow-up of phase 1
st["server"] = {"id": "s1", "status": "active", "power_status": "running", "main_ip": "127.0.0.1"}
def chk(*extra):
    st["posts"].clear(); st["deletes"].clear()
    p = subprocess.run([sys.executable, "-I", os.path.join(here, "vultr_provision.py"), "check", "s1", "--interval", "0.2", *extra],
                       env={**os.environ, "VULTR_API_URL": URL, "S8_HEALTH_URL": URL + "/health?ip={ip}"}, capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout, st["deletes"], st["posts"]
st["health"] = "2026-11-19T10:05:00Z phase 1: ok"
rc, out, dels, posts = chk()
expect("check: phase 1 ok -> exit 0, nothing deleted or created", (rc, "phase 1 ok" in out, dels, posts), (0, True, [], []))
st["health"] = "2026-11-19T11:00:00Z measuring (attempt 1 of 3)"
expect("check: later phase also counts as phase 1 ok", chk()[0], 0)
st["health"] = "2026-11-19T12:00:00Z already finished; not repeating"
expect("check: finished run (after a reboot) counts as phase 1 ok", chk()[0], 0)
st["health"] = "2026-11-19T10:03:00Z failed: SSH is not listening on port 22"
rc, out, dels, _ = chk()
expect("check: server reports failure -> exit 3, ALERT, nothing deleted", (rc, "ALERT" in out, dels), (3, True, []))
st["health"] = None
rc, out, dels, _ = chk("--minutes", "0.02")
expect("check: no answer within the limit -> exit 2, ALERT to delete manually, nothing deleted", (rc, "ALERT" in out and "manually" in out, dels), (2, True, []))
st["health"] = "2026-11-19T10:01:00Z phase 1: checks"
rc, out, dels, _ = chk("--minutes", "0.02")
expect("check: stuck before phase 1 ok -> exit 2", (rc, dels), (2, []))
# check --collector-key: the REAL serve.py and collect.py signing path
ss = os.path.join(tmp, "srv"); os.makedirs(os.path.join(ss, "out"))
open(os.path.join(ss, "status"), "w").write("2026-11-19T10:05:00Z phase 1: ok\n")
ck = os.path.join(tmp, "collector.key"); other = os.path.join(tmp, "other.key")
cpub = subprocess.run([sys.executable, os.path.join(here, "collect.py"), "keygen", ck], check=True, capture_output=True, text=True).stdout.strip()
subprocess.run([sys.executable, os.path.join(here, "collect.py"), "keygen", other], check=True, capture_output=True)
open(os.path.join(tmp, "collector.pub"), "w").write(cpub + "\n")
import socket as _so
_s = _so.socket(); _s.bind(("127.0.0.1", 0)); sport = _s.getsockname()[1]; _s.close()
code_ = f"import serve,http.server;http.server.ThreadingHTTPServer(('127.0.0.1',{sport}),serve.Handler).serve_forever()"
srvp = subprocess.Popen([sys.executable, "-c", code_], cwd=here, env={**os.environ, "SILA_S8_STATE": ss, "SILA_S8_PUBKEY": os.path.join(tmp, "collector.pub")})
import time as _t; _t.sleep(1.5)
os.environ["S8_RESULTS_URL"] = f"http://127.0.0.1:{sport}"
st["health"] = "2026-11-19T10:05:00Z phase 1: ok"
rc, out, dels, _ = chk("--collector-key", ck)
expect("check --collector-key: signed /status accepted by the real serve.py -> exit 0", (rc, "collection path ok" in out, dels), (0, True, []))
rc, out, dels, _ = chk("--collector-key", other, "--minutes", "0.03")
expect("check --collector-key: wrong key (403) -> exit 5 ALERT, nothing deleted", (rc, "ALERT" in out, dels), (5, True, []))
srvp.terminate(); srvp.wait()
rc, out, dels, _ = chk("--collector-key", ck, "--minutes", "0.03")
expect("check --collector-key: endpoint down -> exit 5", (rc, dels), (5, []))
expect("check never prints the collector private key", open(ck, "rb").read().hex() in out, False)
del os.environ["S8_RESULTS_URL"]
st["health"] = "2026-11-28T18:27:42Z diagnostic run (not S-8 evidence)"
st["server"] = {"id": "s1", "status": "active", "power_status": "running", "main_ip": "127.0.0.1"}
rc, out, dels, _ = chk()
expect("check: diagnostic run (after phase 1) -> exit 0, no ALERT", (rc, "ALERT" in out), (0, False))
st["server"] = None
expect("check: server gone -> exit 4", chk()[0], 4)
p = subprocess.run([sys.executable, "-I", os.path.join(here, "vultr_provision.py"), "quote"],
                   env={**os.environ, "S8_HEALTH_URL": "http://attacker.example/{ip}"}, capture_output=True, text=True)
# arm64 bare metal: Vultr GH200 (Grace Neoverse V2, FEAT_DIT), $1.99/h.
GH = "vbm-72c-480gb-gh200-gpu"
ARM64_OS = {"id": 9999, "name": "Ubuntu 24.04 LTS arm64", "arch": "arm64", "family": "ubuntu"}
carm = ["create", "--plan", GH, "--region", "ewr", "--lab-sha", lab, "--pubkey", collector, "--ssh-pubkey", pub]
rc, out, posts = run("quote", "--plan", GH, "--region", "ewr")
expect("arm64 quote: reads plan and availability, creates nothing", (rc, "Grace Neoverse V2" in out, "available now in: none" in out, posts), (0, True, True, 0))
rc, out, posts = run(*carm, "--approved", f"{GH}@ewr@12")
expect("arm64: not available -> refused, nothing created", (rc != 0, posts), (True, 0))
st["avail_arm"] = True
rc, out, posts = run(*carm, "--approved", f"{GH}@ewr@12")
expect("arm64: 6 h worst case $11.94 > budget $10 -> refused even with a $12 approval", (rc != 0, "budget" in out, posts), (True, True, 0))
rc, out, posts = run(*carm, "--approved", f"{GH}@ewr@5", "--max-hours", "3")
expect("arm64: approval $5 below the 3 h worst case $5.97 -> refused", (rc != 0, posts), (True, 0))
rc, out, posts = run(*carm, "--approved", "vbm-6c-32gb-amd@ewr@6", "--max-hours", "3")
expect("arm64: approval for the AMD plan does not cover GH200", (rc != 0, posts), (True, 0))
rc, out, posts = run(*carm, "--approved", f"{GH}@ewr@6", "--max-hours", "3")
expect("arm64: no Ubuntu 24.04 arm64 image listed -> refused, nothing created", (rc != 0, "arm64 image" in out, posts), (True, True, 0))
st["os"].append(dict(ARM64_OS, id=9998, name="Ubuntu 24.04 LTS aarch64 (alt)"))
st["os"].append(ARM64_OS)
rc, out, posts = run(*carm, "--approved", f"{GH}@ewr@6", "--max-hours", "3")
expect("arm64: two candidate arm64 images -> refused (never guesses)", (rc != 0, posts), (True, 0))
st["os"].pop(1)
st["gh200_cpu"] = "Ampere Altra"
rc, out, posts = run(*carm, "--approved", f"{GH}@ewr@6", "--max-hours", "3")
expect("arm64: plan reports another CPU -> refused", (rc != 0, "not Grace" in out, posts), (True, True, 0))
del st["gh200_cpu"]
rc, out, posts = run("create", "--plan", "vbm-24c-256gb-amd", "--region", "ewr", "--lab-sha", lab, "--pubkey", collector,
                     "--ssh-pubkey", pub, "--approved", "vbm-24c-256gb-amd@ewr@6")
expect("plan outside PLANS: refused by the CLI", (rc != 0, posts), (True, 0))
rc, out, posts = run(*carm, "--approved", f"{GH}@ewr@6", "--max-hours", "3")
expect("arm64: all conditions met -> exactly one server", (rc, posts), (0, 1))
path, body, headers = st["posts"][0]
ud = base64.b64decode(body["user_data"]).decode()
dl = int([t for t in body["tags"] if t.startswith("sila-s8-delete-after=")][0].split("=")[1])
expect("arm64 request: GH200 plan, the listed arm64 image, arm64 label, guard tag",
       (body["plan"], body["os_id"], body["label"], "sila-s8" in body["tags"]), (GH, 9999, "sila-s8-arm64", True))
expect("arm64 request: delete-after = creation + 2 h 50 min", abs(dl - (now.timestamp() + 3 * 3600 - 600)) < 120, True)
expect("arm64 cloud-init: dit_proof.sh embedded, no msr-tools, no secret",
       ("/opt/sila-s8/dit_proof.sh" in ud, "msr-tools" in ud, "PRIVATE KEY" in ud, "vk-secret" in json.dumps(body)), (True, False, False, False))
st["servers"] = [{"id": "x", "label": "sila-s8-amd64", "tags": ["sila-s8"]}]
rc, out, posts = run(*carm, "--approved", f"{GH}@ewr@6", "--max-hours", "3")
expect("arm64: an S-8 server (any arch) exists -> refused", (rc != 0, posts), (True, 0))
st["servers"] = []
st["avail_arm"] = False

expect("foreign S8_HEALTH_URL refused", (p.returncode != 0, "refusing S8_HEALTH_URL" in p.stdout + p.stderr), (True, True))
# delete: one 404 is not enough (Vultr listed a deleted server again, 2026-11-28)
def dele(seq):
    st["get_seq"] = list(seq); st["deletes"].clear(); st["servers"] = []
    p = subprocess.run([sys.executable, "-I", os.path.join(here, "vultr_provision.py"), "delete", "d1"],
                       env={**os.environ, "VULTR_API_URL": URL, "VULTR_API_KEY": "vk", "SILA_VULTR_POLL_SECONDS": "0"}, capture_output=True, text=True)
    st["get_seq"] = []
    return p.returncode, p.stdout + p.stderr
rc, out = dele([404] * 5)
expect("delete: 5 consecutive 404s, not listed -> deleted", (rc, "5 consecutive" in out, st["deletes"]), (0, True, ["/bare-metals/d1"]))
rc, out = dele([404, 200, 200, 404, 404, 404, 404, 404])
expect("delete: a 404 followed by the server listed again does not count; succeeds only after 5 in a row", (rc, "listed again" in out, "5 consecutive" in out), (0, True, True))
rc, out = dele([404, 404, 404, 404, 200] * 30)
expect("delete: never 5 in a row -> fails visibly (exit != 0, manual check)", (rc != 0, "delete manually" in out), (True, True))
srv.shutdown()
print(f"failures: {fails}")
sys.exit(1 if fails else 0)
