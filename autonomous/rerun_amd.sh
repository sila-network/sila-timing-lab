#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
#
# Owner-run repeat of the S-8 measurement on the SAME AMD server, after a
# NOISY result, with AMD Core Performance Boost disabled in hardware. Run as
# root over SSH:  bash rerun_amd.sh
#
# 1. Diagnose (recorded in out/prep.txt): cpufreq driver, boost controls,
#    CPU temperature (k10temp), effective frequency of CPU 2 under load from
#    the APERF/MPERF counters, interrupts on CPU 2, processes on CPU 2.
# 2. Disable boost: HWCR MSR 0xC0010015 bit 25 (CpbDis) on every online CPU,
#    plus the cpufreq boost switch where the driver offers one; CPU 2's
#    frequency is pinned to its nominal value where amd-pstate allows it.
#    Runtime only: undone by a reboot. No GRUB change, no reboot.
# 3. Gate: the effective/nominal frequency ratio of CPU 2 under load must
#    stay <= 1.02 in every sample, else STOP (status "failed: ...").
# 4. Re-apply the runtime isolation and run the UNCHANGED official command
#    ./scripts/timing_dedicated.sh 1000000 10 2 at the approved SHA, in its
#    own systemd unit (survives the SSH session), then check_evidence.sh with
#    unchanged criteria; HWCR is checked again afterwards.
# The first run's results are kept unchanged in /var/lib/sila-s8/run1-out.
set -uo pipefail
SHA=afea896d80544fa3a38fecb85b37683d434a2bb1
CPU=2
ST=/var/lib/sila-s8
BASE=/opt/sila-s8
SRC=$BASE/sila-core-primitives
OUT=$ST/out
phase() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$1" >>"$ST/status"; echo "== $1"; }
die() { phase "failed: $*"; (cd "$OUT" && rm -f SHA256SUMS && sha256sum -- * >SHA256SUMS) 2>/dev/null; exit 1; }

if [ -z "${1:-}" ]; then
	# The SSH session's user.slice is confined away from CPU 2 by the first
	# run's isolation; diagnose from the measurement slice instead.
	[ "$(id -u)" = 0 ] || { echo "run as root"; exit 1; }
	exec systemd-run --quiet --scope --slice=sila-s8.slice bash "$(readlink -f "$0")" --prep
fi

if [ "$1" = --prep ]; then
	[ "$(systemd-detect-virt 2>/dev/null || true)" = none ] || { echo "virtualization detected"; exit 1; }
	grep -q '^.* done: ' "$ST/status" || { echo "the first measurement has not finished; not starting"; exit 1; }
	pgrep -f timing_dedicated.sh >/dev/null && { echo "a measurement is running; not starting"; exit 1; }
	[ -d "$ST/run1-out" ] || mv "$OUT" "$ST/run1-out" || exit 1
	mkdir -p "$OUT"
	cp "$ST/run1-out/go.txt" "$ST/run1-out/lab.txt" "$OUT/" 2>/dev/null
	phase "rerun: diagnosis and boost control (first run kept in run1-out)"
	DEBIAN_FRONTEND=noninteractive apt-get install -y -qq msr-tools >/dev/null 2>&1 || true
	modprobe msr 2>/dev/null
	command -v rdmsr >/dev/null || die "msr-tools not available (rdmsr)"
	temp() { for h in /sys/class/hwmon/hwmon*; do [ "$(cat "$h/name" 2>/dev/null)" = k10temp ] && echo "$(($(cat "$h/temp1_input") / 1000)) C"; done; }
	TSC_KHZ=$(cat /sys/devices/system/cpu/cpu$CPU/cpufreq/amd_pstate_nominal_freq 2>/dev/null || cat /sys/devices/system/cpu/cpu$CPU/cpufreq/base_frequency 2>/dev/null || echo 0)
	ratio() { # effective/nominal frequency of CPU 2 under a busy loop, 0.5 s; "ratio busy-fraction"
		taskset -c "$CPU" sh -c 'while :; do :; done' & local p=$!
		sleep 0.3
		local a0 m0 a1 m1 t0 t1
		t0=$(date +%s%N); a0=$(rdmsr -p "$CPU" -u 0xE8); m0=$(rdmsr -p "$CPU" -u 0xE7)
		sleep 0.5
		t1=$(date +%s%N); a1=$(rdmsr -p "$CPU" -u 0xE8); m1=$(rdmsr -p "$CPU" -u 0xE7)
		kill "$p"; wait "$p" 2>/dev/null
		python3 -c "print(f'{($a1-$a0)/max($m1-$m0,1):.3f}/{($m1-$m0)/max(($t1-$t0)*$TSC_KHZ/1e6,1):.2f}')"
	}
	irqs() { awk -v c=$((CPU + 2)) 'NR>1{s+=$c} END{print s}' /proc/interrupts; }
	{
		echo "== before"
		echo "cpufreq driver: $(cat /sys/devices/system/cpu/cpu$CPU/cpufreq/scaling_driver 2>/dev/null)"
		echo "amd_pstate status: $(cat /sys/devices/system/cpu/amd_pstate/status 2>/dev/null || echo n/a)"
		echo "governor: $(cat /sys/devices/system/cpu/cpu$CPU/cpufreq/scaling_governor 2>/dev/null)"
		echo "EPP: $(cat /sys/devices/system/cpu/cpu$CPU/cpufreq/energy_performance_preference 2>/dev/null || echo n/a)"
		echo "nominal kHz: $(cat /sys/devices/system/cpu/cpu$CPU/cpufreq/amd_pstate_nominal_freq 2>/dev/null || cat /sys/devices/system/cpu/cpu$CPU/cpufreq/base_frequency 2>/dev/null || echo n/a)"
		echo "max kHz: $(cat /sys/devices/system/cpu/cpu$CPU/cpufreq/cpuinfo_max_freq 2>/dev/null)"
		echo "global boost file: $(cat /sys/devices/system/cpu/cpufreq/boost 2>/dev/null || echo absent)"
		echo "policy boost file: $(cat /sys/devices/system/cpu/cpufreq/policy$CPU/boost 2>/dev/null || echo absent)"
		echo "HWCR cpu$CPU: 0x$(rdmsr -p "$CPU" 0xc0010015) (bit 25 CpbDis = $(( (0x$(rdmsr -p "$CPU" 0xc0010015) >> 25) & 1 )))"
		echo "temperature (Tctl): $(temp)"
		echo "effective/nominal ratio / busy fraction under load (5 samples): $(for i in 1 2 3 4 5; do ratio; done | tr '\n' ' ')"
		i0=$(irqs); sleep 10; i1=$(irqs)
		echo "interrupts on CPU $CPU in 10 s idle: $((i1 - i0))"
		echo "threads last on CPU $CPU: $(ps -eLo psr,comm --no-headers | awk -v c=$CPU '$1==c{print $2}' | sort | uniq -c | sort -rn | head -8 | tr -s ' ' | tr '\n' ';')"
		echo "top CPU users: $(ps -eo pcpu,comm --sort=-pcpu --no-headers | head -6 | tr -s ' ' | tr '\n' ';')"
		echo "load: $(cat /proc/loadavg)"
	} >"$OUT/prep.txt" 2>&1

	# Disable Core Performance Boost: hardware (HWCR CpbDis) on all online CPUs.
	for c in $(seq 0 $(($(nproc --all) - 1))); do
		v=$(rdmsr -p "$c" 0xc0010015 2>/dev/null) || continue
		wrmsr -p "$c" 0xc0010015 $((0x$v | (1 << 25))) 2>>"$OUT/prep.txt"
	done
	[ -w /sys/devices/system/cpu/cpufreq/boost ] && echo 0 >/sys/devices/system/cpu/cpufreq/boost
	for f in /sys/devices/system/cpu/cpufreq/policy*/boost; do [ -w "$f" ] && echo 0 >"$f"; done
	echo performance >/sys/devices/system/cpu/cpu$CPU/cpufreq/scaling_governor 2>/dev/null
	nom=$(cat /sys/devices/system/cpu/cpu$CPU/cpufreq/amd_pstate_nominal_freq 2>/dev/null)
	if [ -n "$nom" ]; then
		echo "$nom" >/sys/devices/system/cpu/cpu$CPU/cpufreq/scaling_max_freq 2>/dev/null
		echo "$nom" >/sys/devices/system/cpu/cpu$CPU/cpufreq/scaling_min_freq 2>/dev/null
	fi
	{
		echo "== after boost control"
		echo "HWCR cpu$CPU: 0x$(rdmsr -p "$CPU" 0xc0010015) (bit 25 CpbDis = $(( (0x$(rdmsr -p "$CPU" 0xc0010015) >> 25) & 1 )))"
		echo "scaling min/max kHz: $(cat /sys/devices/system/cpu/cpu$CPU/cpufreq/scaling_min_freq 2>/dev/null)/$(cat /sys/devices/system/cpu/cpu$CPU/cpufreq/scaling_max_freq 2>/dev/null)"
		r=$(for i in $(seq 1 10); do ratio; done | tr '\n' ' ')
		echo "effective/nominal ratio / busy fraction under load (10 samples): $r"
		echo "temperature (Tctl): $(temp)"
	} >>"$OUT/prep.txt" 2>&1
	cat "$OUT/prep.txt"
	[ "$(( (0x$(rdmsr -p "$CPU" 0xc0010015) >> 25) & 1 ))" = 1 ] || die "CpbDis could not be set (boost still enabled)"
	[ "$TSC_KHZ" -gt 0 ] 2>/dev/null || die "nominal frequency unknown; cannot verify boost"
	python3 -c "
import sys
s=[tuple(map(float,x.split('/'))) for x in sys.argv[1:]]
ok=len(s)==10 and all(b>=0.9 for _,b in s) and max(r for r,_ in s)<=1.02
sys.exit(0 if ok else 1)" $r ||
		die "boost check failed: CPU $CPU ratio/busy samples $r (need busy >= 0.9 and ratio <= 1.02)"
	phase "rerun: boost disabled and verified (ratio <= 1.02); starting the measurement"
	# Detached from SSH: its own unit in the measurement slice.
	systemd-run --unit=sila-s8-rerun --slice=sila-s8.slice --collect bash "$(readlink -f "$0")" --measure >/dev/null ||
		die "could not start the measurement unit"
	echo "started; follow with: tail -f $ST/status"
	exit 0
fi

[ "$1" = --measure ] || { echo "usage: bash rerun_amd.sh"; exit 1; }
# ---- --measure (inside systemd unit sila-s8-rerun) ----
{
	echo "machine label: amd64-baremetal"
	echo "date (UTC): $(date -u +%FT%TZ)"
	uname -a
	lscpu
	echo "virtualization (systemd-detect-virt): $(systemd-detect-virt 2>/dev/null || true)"
	echo "kernel cmdline: $(cat /proc/cmdline)"
	echo "running as: $(id -un)"
} >"$OUT/machine.txt" 2>&1
[ "$(uname -s)-$(uname -m)" = Linux-x86_64 ] || die "not Linux on x86-64"
[ "$(systemd-detect-virt 2>/dev/null || true)" = none ] || die "virtualization detected"
[ "$(id -u)" = 0 ] || die "not root"
cd "$SRC" || die "no source"
[ "$(git rev-parse HEAD)" = "$SHA" ] || die "wrong commit"
[ -z "$(git status --porcelain)" ] || die "working tree not clean"
echo "preflight: ok" >>"$OUT/machine.txt"
others=""
for d in /sys/devices/system/cpu/cpu[0-9]*; do
	n=${d##*cpu}; [ "$n" = "$CPU" ] && continue
	[ -e "$d/online" ] && [ "$(cat "$d/online")" != 1 ] && continue
	others=${others:+$others,}$n
done
{
	echo "SMT: $(cat /sys/devices/system/cpu/smt/control) (runtime)"
	for u in system.slice user.slice init.scope; do systemctl set-property --runtime "$u" "AllowedCPUs=$others"; done
	moved=0; for f in /proc/irq/*/smp_affinity_list; do echo "$others" >"$f" 2>/dev/null && moved=$((moved + 1)); done
	echo "isolation (runtime): other work on CPUs $others, CPU $CPU reserved, $moved IRQs moved"
	echo "boost: HWCR CpbDis=$(( (0x$(rdmsr -p "$CPU" 0xc0010015) >> 25) & 1 )) on CPU $CPU (runtime, AMD Core Performance Boost disabled)"
} >>"$OUT/machine.txt" 2>&1
export PATH=$BASE/go/bin:$PATH HOME=/root GOCACHE=/var/cache/sila-s8-go GOPATH=/var/cache/sila-s8-gopath
export GOTOOLCHAIN=local GOFLAGS=-mod=readonly
phase "rerun: measuring (boost disabled)"
echo "command: ./scripts/timing_dedicated.sh 1000000 10 $CPU (as root, owner-started rerun on the same server, AMD boost disabled)" >"$OUT/command.txt"
timeout --kill-after=60 5h ./scripts/timing_dedicated.sh 1000000 10 "$CPU" >"$OUT/timing.txt" 2>&1
status=$?
[ "$status" = 124 ] && echo "TIMEOUT: measurement exceeded 5 h" >>"$OUT/timing.txt"
echo "exit status: $status" >>"$OUT/timing.txt"
echo "after the run: HWCR CpbDis=$(( (0x$(rdmsr -p "$CPU" 0xc0010015) >> 25) & 1 )) on CPU $CPU" >>"$OUT/prep.txt"
phase "rerun: evaluating"
if bash "$BASE/check_evidence.sh" "$OUT" amd64-baremetal full "$SHA" >/dev/null 2>&1; then v="done: PASS"; else v="done: NOT PASSED (see evaluation.txt)"; fi
(cd "$OUT" && rm -f SHA256SUMS && sha256sum -- * >SHA256SUMS)
phase "rerun: $v"
