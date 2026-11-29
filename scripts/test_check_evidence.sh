#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
#
# Self-test of check_evidence.sh on SYNTHETIC outputs (not measurements):
# only a complete 1,000,000 x 10 run with four "verdict: pass" lines, quiet
# controls, the right SHA, a clean tree, Go >= 1.24, FEAT_DIT (arm64), no
# virtualization and exit status 0 may be accepted. Everything else must be
# rejected.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
sha=d12685360fc59afff0fa683d9429e0c9db889e14
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
fails=0

make() { # make <dir> <machine> <verdict for Sign> <exit> <extra sed>
	local d="$tmp/$1"; mkdir -p "$d"
	local goos=darwin/arm64 dit="FEAT_DIT: 1"
	case "$2" in
	amd64-baremetal) goos=linux/amd64 dit="" ;;
	arm64-baremetal) goos=linux/arm64 dit="FEAT_DIT: yes (enabled by Sign and PublicKey with Go >= 1.24)" ;;
	esac
	{
		echo "machine label: $2"
		echo "preflight: ok"
		echo "kern.hv_vmm_present: 0"
		echo "virtualization (systemd-detect-virt): none"
		[ "$2" = arm64-baremetal ] && echo "arm64 frequency: fixed at 3400000 kHz and verified (10 busy samples within 2 %, runtime only)"
	} >"$d/machine.txt"
	{
		echo "commit: $sha"; echo "working tree: clean"
		echo "go version go1.25.14 $goos"; [ -n "$dit" ] && echo "$dit"
		for p in "masked inverse" "masked k·G" "Sign" "PublicKey"; do
			v=pass; [ "$p" = Sign ] && v=$3
			printf '    timing_test.go:286: %-22s [production] t [0.1 ...]; control t [0.2 ...] (bound 4.5, 10 runs)\n' "$p"
			printf '    timing_test.go:307: %-22s verdict: %s\n' "$p" "$v"
		done
		[ "$4" = 0 ] && echo "ok  	github.com/sila-network/sila-core-primitives/secp256k1	3600.0s" || echo "FAIL"
		echo "exit status: $4"
	} >"$d/timing.txt"
	{
		echo "--- PASS: TestWithDataIndependentTiming (0.00s)"
		echo "--- PASS: TestDITPanic (0.00s)"
		echo "-- 2. secret work inside withDIT at $sha"
		echo "DIT proof: ok"
	} >"$d/dit.txt"
	[ -n "${5:-}" ] && sed -i.bak "$5" "$d/timing.txt" "$d/machine.txt" "$d/dit.txt"
	echo "$d"
}
expect() { # expect <accept|reject> <name> <dir> <machine> <mode>
	if bash "$here/check_evidence.sh" "$3" "$4" "$5" "$sha" >/dev/null; then got=accept; else got=reject; fi
	if [ "$got" = "$1" ]; then echo "ok   $2"; else echo "BAD  $2 (got $got)"; fails=$((fails + 1)); fi
}

expect accept "complete passing arm64 run"        "$(make a arm64-mac pass 0)" arm64-mac full
expect accept "complete passing amd64 run"        "$(make b amd64-baremetal pass 0)" amd64-baremetal full
expect reject "Sign FAIL"                         "$(make c arm64-mac 'FAIL (secret-dependent timing difference)' 1)" arm64-mac full
expect reject "Sign NOISY"                        "$(make d arm64-mac 'NOISY (control beyond the bound; the result does not count)' 1)" arm64-mac full
expect reject "Sign INCONCLUSIVE"                 "$(make e arm64-mac 'INCONCLUSIVE (test and control both beyond the bound; repeat after preparation)' 0)" arm64-mac full
expect reject "TRIAL (fewer samples)"             "$(make f arm64-mac 'TRIAL (below the required 1,000,000 samples x 10 runs; does not count)' 0)" arm64-mac full
expect reject "preflight mode never counts"       "$(make g arm64-mac pass 0)" arm64-mac preflight
expect reject "non-zero exit status"              "$(make h arm64-mac pass 1)" arm64-mac full
expect reject "wrong commit"                      "$(make i arm64-mac pass 0 's/^commit: .*/commit: 0f62f6900000000000000000000000000000000/')" arm64-mac full
expect reject "modified working tree"             "$(make j arm64-mac pass 0 's/^working tree: clean/working tree: MODIFIED/')" arm64-mac full
expect reject "Go 1.23 (no DIT)"                  "$(make k arm64-mac pass 0 's/go1\.25\.14/go1.23.12/')" arm64-mac full
expect reject "FEAT_DIT missing"                  "$(make l arm64-mac pass 0 's/^FEAT_DIT: 1/FEAT_DIT: 0/')" arm64-mac full
expect reject "virtual machine (macOS)"           "$(make m arm64-mac pass 0 's/kern.hv_vmm_present: 0/kern.hv_vmm_present: 1/')" arm64-mac full
expect reject "virtual machine (Linux)"           "$(make n amd64-baremetal pass 0 's/systemd-detect-virt): none/systemd-detect-virt): kvm/')" amd64-baremetal full
expect reject "a production path missing"         "$(make o arm64-mac pass 0 '/PublicKey/d')" arm64-mac full
expect reject "preflight failed"                  "$(make p arm64-mac pass 0 's/^preflight: ok/PREFLIGHT FAILED: x/')" arm64-mac full
expect reject "DIT proof missing (arm64)"         "$(d=$(make x1 arm64-mac pass 0); rm "$d/dit.txt"; echo "$d")" arm64-mac full
expect reject "DIT proof failed (arm64)"          "$(make x2 arm64-mac pass 0 's/^DIT proof: ok/DIT proof FAILED: x/')" arm64-mac full
expect reject "DIT test skipped (arm64)"          "$(make x3 arm64-mac pass 0 's/^--- PASS: TestWithDataIndependentTiming/--- SKIP: TestWithDataIndependentTiming/')" arm64-mac full
expect reject "DIT proof for another commit"      "$(make x4 arm64-mac pass 0 's/withDIT at .*/withDIT at 75939d59602318e8eb3561b150cf0944035a03b5/')" arm64-mac full
expect reject "empty output"                      "$(d=$tmp/q; mkdir -p $d; : >$d/timing.txt; echo 'preflight: ok' >$d/machine.txt; echo $d)" arm64-mac full
# Output format of the dual-rule harness (sila-core-primitives afea896, PR #7):
# pooled and own-crop statistics on one line, an optional note line.
NEWFMT='s/\[production\] t \[0.1 ...\]; control t \[0.2 ...\]/[production] pooled t [0.1 ...]; control t [0.2 ...]; own-crop t [0.3 ...]; own-crop ctl [9.9 -8.8 ...]/'
NOTE='/Sign  *verdict:/i\    timing_test.go:383: Sign                   note: own-crop ctl beyond the bound in 3 of 10 runs (not used for NOISY; blocks an own-crop FAIL)'
expect accept "new format: complete passing amd64 run"            "$(make r amd64-baremetal pass 0 "$NEWFMT")" amd64-baremetal full
expect accept "new format: pass with an own-crop ctl note"         "$(make s amd64-baremetal pass 0 "$NEWFMT;$NOTE")" amd64-baremetal full
expect reject "new format: own-crop INCONCLUSIVE"                 "$(make t2 amd64-baremetal 'INCONCLUSIVE (own-crop test and own-crop control both beyond the bound; repeat after preparation)' 0 "$NEWFMT")" amd64-baremetal full
expect reject "new format: Sign FAIL"                             "$(make u amd64-baremetal 'FAIL (secret-dependent timing difference)' 1 "$NEWFMT")" amd64-baremetal full
expect reject "new format: Sign NOISY"                            "$(make v amd64-baremetal 'NOISY (control beyond the bound; the result does not count)' 1 "$NEWFMT")" amd64-baremetal full
expect reject "new format: old approved commit 75939d59"          "$(make w amd64-baremetal pass 0 "$NEWFMT;s/^commit: .*/commit: 75939d59602318e8eb3561b150cf0944035a03b5/")" amd64-baremetal full
# arm64 bare metal (Linux, e.g. Vultr GH200 / Neoverse V2)
B=arm64-baremetal
expect accept "complete passing arm64-baremetal run"      "$(make y1 $B pass 0)" $B full
expect accept "arm64-baremetal without cpufreq (recorded)" "$(make y2 $B pass 0 's/^arm64 frequency: .*/arm64 frequency: no cpufreq interface (firmware-managed); the noise controls decide/')" $B full
expect reject "arm64-baremetal: virtual machine"          "$(make y3 $B pass 0 's/systemd-detect-virt): none/systemd-detect-virt): kvm/')" $B full
expect reject "arm64-baremetal: FEAT_DIT not reported"    "$(make y4 $B pass 0 '/^FEAT_DIT: /d')" $B full
expect reject "arm64-baremetal: FEAT_DIT no"              "$(make y5 $B pass 0 's/^FEAT_DIT: yes.*/FEAT_DIT: no/')" $B full
expect reject "arm64-baremetal: a linux/amd64 build"      "$(make y6 $B pass 0 's|linux/arm64|linux/amd64|')" $B full
expect reject "arm64-baremetal: frequency not recorded"   "$(make y7 $B pass 0 '/^arm64 frequency: /d')" $B full
expect reject "arm64-baremetal: DIT proof missing"        "$(d=$(make y8 $B pass 0); rm "$d/dit.txt"; echo "$d")" $B full
expect reject "arm64-baremetal: DIT proof failed"         "$(make y9 $B pass 0 's/^DIT proof: ok/DIT proof FAILED: x/')" $B full
expect reject "arm64-baremetal: DIT test skipped"         "$(make ya $B pass 0 's/^--- PASS: TestDITPanic/--- SKIP: TestDITPanic/')" $B full
expect reject "arm64-baremetal: DIT proof for another SHA" "$(make yb $B pass 0 's/withDIT at .*/withDIT at 75939d59602318e8eb3561b150cf0944035a03b5/')" $B full
expect reject "arm64-baremetal: Sign FAIL"                "$(make yc $B 'FAIL (secret-dependent timing difference)' 1)" $B full
expect reject "arm64-baremetal: preflight mode"           "$(make yd $B pass 0)" $B preflight
# A run is only accepted under the label it was made for.
expect reject "arm64-baremetal run checked as amd64"      "$(make ye $B pass 0)" amd64-baremetal full
expect reject "amd64 run checked as arm64-baremetal"      "$(make yf amd64-baremetal pass 0)" $B full
expect reject "amd64-baremetal: a linux/arm64 build"      "$(make yg amd64-baremetal pass 0 's|linux/amd64|linux/arm64|;s/^machine label: .*/machine label: amd64-baremetal/')" amd64-baremetal full
expect reject "unknown machine label"                     "$(make yh amd64-baremetal pass 0)" x86-vm full
echo "failures: $fails"
[ "$fails" -eq 0 ]
