#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
#
# Autonomous S-8 measurement on a dedicated x86-64 or arm64 server. Started by
# sila-s8-measure.service once cloud-init has finished; same steps and
# criteria as .github/workflows/s8-timing.yml: preflight, checksum-verified
# Go, SILA at the approved SHA (unmodified), the unchanged
# scripts/timing_dedicated.sh 1000000 10 2, check_evidence.sh.
#
# Two phases, no reboot, nothing persistent:
#   phase 1  stock Ubuntu boot: cloud-init finished, SSH listening on 22,
#            firewall admits 22/80/443, bare metal (no virtualization), root,
#            GitHub reachable, Go and SILA prepared and verified;
#   phase 2  only after phase 1: runtime-only CPU isolation (SMT off, other
#            work confined to the other CPUs, IRQs moved away). It touches no
#            boot setting and is undone by any reboot, so a Vultr reboot
#            always returns the server to the stock, reachable state.
#
# Resumable: finished steps leave markers in $STATE and are verified, not
# redone, on the next start (after a reboot or a service restart). An
# interrupted measurement is never continued or counted: its partial output
# is moved out of the result directory and the measurement starts again
# (at most 3 attempts). A failure is terminal and never reported as a pass;
# only check_evidence.sh decides "done: PASS".
set -uo pipefail
SILA_REPO=https://github.com/sila-network/sila-core-primitives.git
SILA_SHA=d12685360fc59afff0fa683d9429e0c9db889e14
GO_VERSION=go1.25.14
GO_SHA256=a21ae5633a269bcd7e90cf767e48225633795e99d831742cbf3397064fee7712 # linux-amd64
GO_SHA256_ARM64=9bf234ea70ffec9347fdf6b22ce4add51717d3386a38a441e8c8743fceb5eaee # linux-arm64
CPU=2
MAX_ATTEMPTS=3
STATE=${SILA_S8_STATE:-/var/lib/sila-s8}
BASE=${SILA_S8_HOME:-/opt/sila-s8}
SYS=${SILA_S8_SYS:-/sys}
AUTHKEYS=${SILA_S8_AUTHKEYS:-/root/.ssh/authorized_keys}
PROC=${SILA_S8_PROC:-/proc}
OUT=$STATE/out
mkdir -p "$OUT"
phase() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$1" >>"$STATE/status"; }
finish() { (cd "$OUT" && rm -f SHA256SUMS && sha256sum -- * >SHA256SUMS 2>/dev/null); }
fail() {
	echo "PREFLIGHT FAILED: $*" >>"$OUT/machine.txt"
	echo "$*" >"$STATE/failed"
	phase "failed: $*"
	finish
	exit 1
}
mark() { touch "$STATE/done.$1"; }
# The machine class decides the Go archive, the arm64 checks (FEAT_DIT, the
# DIT proof, frequency control) and the label check_evidence.sh applies.
case "$(uname -s)-$(uname -m)" in
Linux-x86_64) MACHINE=amd64-baremetal GO_ARCH=amd64 ;;
Linux-aarch64) MACHINE=arm64-baremetal GO_ARCH=arm64 GO_SHA256=$GO_SHA256_ARM64 ;;
*) MACHINE=unsupported GO_ARCH=none ;;
esac
marked() { [ -e "$STATE/done.$1" ]; }

if marked evaluated; then phase "already finished; not repeating"; exit 0; fi
if [ -e "$STATE/failed" ]; then
	phase "failed earlier ($(cat "$STATE/failed")); not repeating (remove $STATE/failed to retry)"
	exit 1
fi

# ---------------------------------------------------------------- phase 1
phase "phase 1: checks"
{
	echo "machine label: $MACHINE"
	echo "date (UTC): $(date -u +%FT%TZ)"
	uname -a
	lscpu
	echo "virtualization (systemd-detect-virt): $(systemd-detect-virt 2>/dev/null || true)"
	echo "kernel cmdline: $(cat "$PROC/cmdline" 2>/dev/null)"
	echo "running as: $(id -un)"
	echo "cloud-init: $(cloud-init status 2>&1 | tr '\n' ' ')"
} >"$OUT/machine.txt" 2>&1
cp "$BASE/lab.txt" "$OUT/lab.txt" 2>/dev/null || true
[ "$MACHINE" != unsupported ] || fail "not Linux on x86-64 or arm64"
if [ "$MACHINE" = arm64-baremetal ]; then
	grep -qw dit "$PROC/cpuinfo" 2>/dev/null || fail "FEAT_DIT not available (no dit flag in /proc/cpuinfo)"
	[ -s "$BASE/dit_proof.sh" ] || fail "dit_proof.sh missing"
fi
[ "$(systemd-detect-virt 2>/dev/null || true)" = none ] || fail "virtualization detected"
[ "$(id -u)" = 0 ] || fail "not root (needed for the governor and turbo settings)"
timeout 900 cloud-init status --wait >/dev/null 2>&1
cloud-init status 2>/dev/null | grep -q '^status: done' || fail "cloud-init did not finish (status: $(cloud-init status 2>&1 | head -1))"
ss -Hltn 'sport = :22' 2>/dev/null | grep -q . || fail "SSH is not listening on port 22"
# Key only, as configured: the EFFECTIVE sshd settings, not the file we wrote
# (a provider drop-in could override it), and the owner's key installed.
eff=$(sshd -T -C user=root,host=check,addr=127.0.0.1 2>/dev/null)
printf '%s\n' "$eff" | grep -qx 'passwordauthentication no' || fail "SSH password login is enabled"
printf '%s\n' "$eff" | grep -qx 'kbdinteractiveauthentication no' || fail "SSH keyboard-interactive login is enabled"
printf '%s\n' "$eff" | grep -qx 'pubkeyauthentication yes' || fail "SSH public-key login is disabled"
grep -qE '(^|[[:space:]])(ssh-ed25519|ecdsa-sha2-nistp(256|384)|sk-ssh-ed25519@openssh.com|ssh-rsa) ' "$AUTHKEYS" 2>/dev/null ||
	fail "owner's SSH public key is not installed for root"
nft list ruleset 2>/dev/null | grep -q 'tcp dport { 22, 80, 443 } accept' || fail "firewall does not admit 22/80/443"
timeout 120 git ls-remote "$SILA_REPO" >/dev/null 2>&1 || fail "GitHub (SILA repository) not reachable"

cd "$BASE" || fail "no $BASE"
if marked go && "$BASE/go/bin/go" version 2>/dev/null | grep -q "^go version $GO_VERSION "; then
	phase "phase 1: Go $GO_VERSION already verified"
else
	phase "phase 1: Go"
	file=$GO_VERSION.linux-$GO_ARCH.tar.gz
	curl -fsSL --max-time 900 -o "$file" "https://go.dev/dl/$file" || fail "Go download failed"
	[ "$(sha256sum "$file" | cut -d' ' -f1)" = "$GO_SHA256" ] || fail "Go archive checksum mismatch"
	rm -rf go && tar -xzf "$file" && rm -f "$file" || fail "Go unpack failed"
	mark go
fi
export PATH=$BASE/go/bin:$PATH HOME=/root GOCACHE=/var/cache/sila-s8-go GOPATH=/var/cache/sila-s8-gopath
export GOTOOLCHAIN=local GOFLAGS=-mod=readonly

src=$BASE/sila-core-primitives
if marked source && [ "$(git -C "$src" rev-parse HEAD 2>/dev/null)" = "$SILA_SHA" ] &&
	[ -z "$(git -C "$src" status --porcelain 2>/dev/null)" ]; then
	phase "phase 1: SILA $SILA_SHA already verified"
else
	phase "phase 1: SILA source"
	rm -rf "$src" && git init -q "$src" || fail "git init"
	timeout 900 git -C "$src" fetch -q --depth 1 "$SILA_REPO" "$SILA_SHA" || fail "fetch of $SILA_SHA failed"
	git -C "$src" -c advice.detachedHead=false checkout -q FETCH_HEAD || fail "checkout failed"
	mark source
fi
cd "$src" || fail "no source directory"
[ "$(git rev-parse HEAD)" = "$SILA_SHA" ] || fail "wrong commit"
[ -z "$(git status --porcelain)" ] || fail "working tree not clean"
go version >"$OUT/go.txt"
timeout 900 go list -f '{{join .GoFiles " "}}' ./secp256k1 | tr ' ' '\n' | grep '^dit_' >>"$OUT/go.txt"
grep -qx dit_go124.go "$OUT/go.txt" || fail "DIT wrapper not compiled in"
if [ "$MACHINE" = arm64-baremetal ]; then
	# PSTATE.DIT must be shown set on this CPU, for this commit, before
	# measuring (check_evidence.sh requires dit.txt for arm64).
	timeout 900 bash "$BASE/dit_proof.sh" "$src" "$OUT/dit.txt" >/dev/null 2>&1 || fail "DIT proof failed (see dit.txt)"
fi
echo "preflight: ok" >>"$OUT/machine.txt"
phase "phase 1: ok"

# ---------------------------------------------------------------- phase 2
# Runtime only (undone by a reboot); a step that is not possible here is
# recorded, and the noise controls of the measurement decide whether the
# run counts, exactly as before.
phase "phase 2: runtime CPU isolation"
{
	smt=$SYS/devices/system/cpu/smt/control
	if [ -w "$smt" ] && echo off >"$smt" 2>/dev/null; then echo "SMT: $(cat "$smt") (runtime)"; else echo "SMT: $(cat "$smt" 2>/dev/null || echo unknown) (not changed)"; fi
	others=""
	for d in "$SYS"/devices/system/cpu/cpu[0-9]*; do
		n=${d##*cpu}
		[ "$n" = "$CPU" ] && continue
		[ -e "$d/online" ] && [ "$(cat "$d/online")" != 1 ] && continue
		others=${others:+$others,}$n
	done
	if [ -n "$others" ]; then
		for u in system.slice user.slice init.scope; do
			systemctl set-property --runtime "$u" "AllowedCPUs=$others" >/dev/null 2>&1 || echo "WARNING: could not confine $u"
		done
		moved=0
		for f in "$PROC"/irq/*/smp_affinity_list; do
			echo "$others" >"$f" 2>/dev/null && moved=$((moved + 1))
		done
		echo "isolation (runtime): other work on CPUs $others, CPU $CPU reserved, $moved IRQs moved"
	else
		echo "WARNING: no other online CPU; isolation not applied"
	fi
	echo "isolated CPUs: $(cat "$SYS/devices/system/cpu/isolated" 2>/dev/null || echo unknown) (boot-time isolcpus not used)"
} >>"$OUT/machine.txt" 2>&1

# AMD Core Performance Boost (cpuinfo flag "cpb"): the official script can
# disable turbo only through intel_pstate/no_turbo or cpufreq/boost, which
# amd-pstate does not offer; the first Vultr run (2026-11-26) was NOISY with
# boost active (max 5484 MHz). Disable it in hardware (HWCR MSR 0xC0010015
# bit 25, CpbDis) on every online CPU, at runtime only (a reboot undoes it),
# and VERIFY from the APERF/MPERF counters that CPU $CPU, fully busy, runs
# at <= 1.02 x nominal. If that cannot be shown, stop before measuring.
if grep -qw cpb "$PROC/cpuinfo" 2>/dev/null; then
	phase "phase 2: AMD boost control"
	modprobe msr 2>/dev/null
	command -v rdmsr >/dev/null && command -v wrmsr >/dev/null || fail "AMD boost control needs msr-tools (rdmsr/wrmsr)"
	pol=$SYS/devices/system/cpu/cpu$CPU/cpufreq
	# Nominal from sysfs is informational only (not every kernel/driver has
	# it; the 2026-11-26 Vultr kernel did not): the check below needs none.
	nom=$(cat "$pol/amd_pstate_nominal_freq" 2>/dev/null || cat "$pol/base_frequency" 2>/dev/null || echo unknown)
	hwcr_dis() { echo $(((0x$(rdmsr -p "$CPU" 0xc0010015) >> 25) & 1)); }
	amd_sample() { # "<APERF/MPERF>/<MPERF/TSC>" of CPU $CPU under a busy loop, 0.5 s:
		# effective/nominal frequency, and the busy fraction (MPERF and the
		# invariant TSC both count at the nominal P0 rate; MPERF only in C0)
		taskset -c "$CPU" sh -c 'while :; do :; done' &
		local p=$! t0 a0 m0 t1 a1 m1
		sleep 0.3
		t0=$(rdmsr -p "$CPU" -u 0x10); a0=$(rdmsr -p "$CPU" -u 0xE8); m0=$(rdmsr -p "$CPU" -u 0xE7)
		sleep 0.5
		t1=$(rdmsr -p "$CPU" -u 0x10); a1=$(rdmsr -p "$CPU" -u 0xE8); m1=$(rdmsr -p "$CPU" -u 0xE7)
		kill "$p" 2>/dev/null; wait "$p" 2>/dev/null
		python3 -c "print(f'{($a1-$a0)/max($m1-$m0,1):.3f}/{($m1-$m0)/max($t1-$t0,1):.2f}')"
	}
	k10() { for h in "$SYS"/class/hwmon/hwmon*; do [ "$(cat "$h/name" 2>/dev/null)" = k10temp ] && echo "$(($(cat "$h/temp1_input") / 1000)) C"; done; }
	{
		echo "AMD boost before: driver $(cat "$pol/scaling_driver" 2>/dev/null), nominal $nom kHz, max $(cat "$pol/cpuinfo_max_freq" 2>/dev/null) kHz, CpbDis=$(hwcr_dis), Tctl $(k10)"
		echo "AMD effective/nominal / busy before (3 samples): $(for i in 1 2 3; do amd_sample; done | tr '\n' ' ')"
	} >>"$OUT/machine.txt" 2>&1
	for d in "$SYS"/devices/system/cpu/cpu[0-9]*; do
		c=${d##*cpu}
		[ -e "$d/online" ] && [ "$(cat "$d/online")" != 1 ] && continue
		v=$(rdmsr -p "$c" 0xc0010015 2>/dev/null) && wrmsr -p "$c" 0xc0010015 $((0x$v | (1 << 25))) 2>>"$OUT/machine.txt"
	done
	[ -w "$SYS/devices/system/cpu/cpufreq/boost" ] && echo 0 >"$SYS/devices/system/cpu/cpufreq/boost"
	if [ "$nom" != unknown ]; then
		echo "$nom" >"$pol/scaling_max_freq" 2>/dev/null
		echo "$nom" >"$pol/scaling_min_freq" 2>/dev/null
	fi
	samples=$(for i in 1 2 3 4 5 6 7 8 9 10; do amd_sample; done | tr '\n' ' ')
	{
		echo "AMD boost after: CpbDis=$(hwcr_dis), scaling min/max $(cat "$pol/scaling_min_freq" 2>/dev/null)/$(cat "$pol/scaling_max_freq" 2>/dev/null) kHz, Tctl $(k10)"
		echo "AMD effective/nominal / busy after (10 samples): $samples"
	} >>"$OUT/machine.txt" 2>&1
	[ "$(hwcr_dis)" = 1 ] || fail "AMD boost still enabled (CpbDis not set)"
	python3 -c "
import sys
s=[tuple(map(float,x.split('/'))) for x in sys.argv[1:]]
sys.exit(0 if len(s)==10 and all(b>=0.9 for _,b in s) and max(r for r,_ in s)<=1.02 else 1)" $samples ||
		fail "AMD boost still active or not verifiable on CPU $CPU ($samples)"
	echo "AMD boost: disabled and verified (effective <= 1.02 x nominal on CPU $CPU, runtime only)" >>"$OUT/machine.txt"
fi

# arm64 frequency control: the official script sets the performance
# governor and cpufreq/boost = 0; additionally fix CPU $CPU at one frequency
# (scaling_min_freq = scaling_max_freq = its maximum after boost is off) and
# VERIFY it under load from scaling_cur_freq: all 10 samples within 2 % of
# that value, otherwise stop before measuring. A server whose frequency the
# OS cannot set (no cpufreq interface: firmware-managed) is recorded as such;
# its noise controls then decide whether the run counts.
if [ "$MACHINE" = arm64-baremetal ]; then
	phase "phase 2: arm64 frequency control"
	pol=$SYS/devices/system/cpu/cpu$CPU/cpufreq
	if [ -d "$pol" ]; then
		# A cpufreq interface that exists must be controllable: never a silent skip.
		for n in scaling_cur_freq scaling_min_freq scaling_max_freq cpuinfo_max_freq; do
			[ -r "$pol/$n" ] || fail "arm64 cpufreq present but $n missing on CPU $CPU"
		done
		echo "arm64 cpufreq before: driver $(cat "$pol/scaling_driver" 2>/dev/null), governor $(cat "$pol/scaling_governor" 2>/dev/null), min/max $(cat "$pol/scaling_min_freq" 2>/dev/null)/$(cat "$pol/scaling_max_freq" 2>/dev/null) kHz, cpuinfo max $(cat "$pol/cpuinfo_max_freq" 2>/dev/null) kHz, boost $(cat "$SYS/devices/system/cpu/cpufreq/boost" 2>/dev/null || echo none)" >>"$OUT/machine.txt"
		[ -w "$SYS/devices/system/cpu/cpufreq/boost" ] && echo 0 >"$SYS/devices/system/cpu/cpufreq/boost"
		[ -w "$pol/scaling_governor" ] && echo performance >"$pol/scaling_governor"
		f=$(cat "$pol/cpuinfo_max_freq" 2>/dev/null)
		[ -n "$f" ] || fail "arm64 cpufreq: no cpuinfo_max_freq"
		echo "$f" >"$pol/scaling_max_freq" 2>/dev/null
		echo "$f" >"$pol/scaling_min_freq" 2>/dev/null
		[ "$(cat "$pol/scaling_min_freq")" = "$f" ] && [ "$(cat "$pol/scaling_max_freq")" = "$f" ] ||
			fail "arm64 cpufreq: could not set min = max = $f kHz on CPU $CPU"
		taskset -c "$CPU" sh -c 'while :; do :; done' &
		busy=$!
		sleep 0.3
		samples=$(for i in 1 2 3 4 5 6 7 8 9 10; do cat "$pol/scaling_cur_freq"; sleep 0.5; done | tr '\n' ' ')
		kill "$busy" 2>/dev/null; wait "$busy" 2>/dev/null
		echo "arm64 cpufreq after: boost $(cat "$SYS/devices/system/cpu/cpufreq/boost" 2>/dev/null || echo none), governor $(cat "$pol/scaling_governor" 2>/dev/null), min/max $(cat "$pol/scaling_min_freq" 2>/dev/null)/$(cat "$pol/scaling_max_freq" 2>/dev/null) kHz; busy CPU $CPU samples (kHz): $samples" >>"$OUT/machine.txt"
		python3 -c "
import sys
f=float(sys.argv[1]); s=[float(x) for x in sys.argv[2:]]
sys.exit(0 if len(s)==10 and all(abs(x-f)<=0.02*f for x in s) else 1)" "$f" $samples ||
			fail "arm64 frequency not fixed at $f kHz on CPU $CPU ($samples)"
		echo "arm64 frequency: fixed at $f kHz and verified on busy CPU $CPU (10 samples within 2 %)" >>"$OUT/machine.txt"
	else
		echo "arm64 frequency: no cpufreq interface for CPU $CPU (firmware-managed); not changed, the noise controls decide" >>"$OUT/machine.txt"
	fi
fi

# ---------------------------------------------------------------- diagnostic
# A diagnostic run (cloud-init embedded diag_test.go) replaces the official
# measurement: it runs in a separate copy of the SILA tree (the verified
# checkout stays clean), is never evaluated by check_evidence.sh and can
# only end as "done: DIAGNOSTIC ONLY".
if [ -s "$BASE/diag_test.go" ]; then
	phase "diagnostic run (not S-8 evidence)"
	d=$BASE/diag-src
	rm -rf "$d" && cp -a "$src" "$d" && cp "$BASE/diag_test.go" "$d/secp256k1/zz_lab_diag_test.go" || fail "diagnostic tree"
	echo "DIAGNOSTIC ONLY (not S-8 evidence): lab diag test in a copy of SILA $SILA_SHA, CPU $CPU, N=1000000 R=5" >"$OUT/command.txt"
	sha256sum "$BASE/diag_test.go" >>"$OUT/command.txt"
	(cd "$d" && N=1000000 R=5 timeout --kill-after=60 3h taskset -c "$CPU" go test -count=1 -timeout 0 -run 'Test(AddrDiag|FactorDiag)' -v ./secp256k1) >"$OUT/diag.txt" 2>&1
	echo "exit status: $?" >>"$OUT/diag.txt"
	mark evaluated
	finish
	phase "done: DIAGNOSTIC ONLY (not S-8 evidence)"
	exit 0
fi

# ---------------------------------------------------------------- measuring
if [ -e "$STATE/measuring" ]; then
	keep=$STATE/interrupted/$(date -u +%Y%m%dT%H%M%SZ)
	mkdir -p "$keep"
	mv -f "$OUT/timing.txt" "$OUT/command.txt" "$keep/" 2>/dev/null
	phase "resuming: the previous measurement was interrupted; its partial output is set aside in $keep (never counted) and the measurement starts again"
fi
attempt=$(($(cat "$STATE/attempts" 2>/dev/null || echo 0) + 1))
[ "$attempt" -le "$MAX_ATTEMPTS" ] || fail "measurement interrupted $MAX_ATTEMPTS times"
echo "$attempt" >"$STATE/attempts"
touch "$STATE/measuring"
phase "measuring (attempt $attempt of $MAX_ATTEMPTS)"
echo "command: ./scripts/timing_dedicated.sh 1000000 10 $CPU (as root, autonomous, attempt $attempt)" >"$OUT/command.txt"
# Bounded: a stalled run ends with exit status 124 and never counts.
timeout --kill-after=60 5h ./scripts/timing_dedicated.sh 1000000 10 "$CPU" >"$OUT/timing.txt" 2>&1
status=$?
[ "$status" = 124 ] && echo "TIMEOUT: measurement exceeded 5 h" >>"$OUT/timing.txt"
echo "exit status: $status" >>"$OUT/timing.txt"
rm -f "$STATE/measuring"

phase "evaluating"
if bash "$BASE/check_evidence.sh" "$OUT" "$MACHINE" full "$SILA_SHA" >/dev/null 2>&1; then
	verdict="done: PASS"
else
	verdict="done: NOT PASSED (see evaluation.txt)"
fi
mark evaluated
finish
phase "$verdict"
[ "$verdict" = "done: PASS" ]
