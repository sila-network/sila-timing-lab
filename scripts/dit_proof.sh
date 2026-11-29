#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ahmed Ibrahim
#
# Shows, on the arm64 machine itself, that the secret operations of the
# measured SILA commit run with PSTATE.DIT set (Issue #4, Gate A: "documenting
# that DIT is actually enabled for the secret operations"):
#
#  1. Go's own tests TestWithDataIndependentTiming and TestDITPanic, run
#     with the job's checksum-verified toolchain, read PSTATE.DIT inside
#     crypto/subtle.WithDataIndependentTiming on this CPU. Both must PASS.
#     They SKIP on a CPU without FEAT_DIT, and a SKIP fails this check.
#  2. The SILA source at the measured commit routes the secret work through
#     that function. withDIT calls crypto/subtle.WithDataIndependentTiming;
#     Sign (ecdsa.go) and PublicKey (privatekey.go) call withDIT.
#
#   dit_proof.sh <SILA source directory> <output file>
#
# Exits 0 only if both parts hold. It changes no setting and measures nothing.
set -uo pipefail
src=$1 out=$2
{
	echo "== DIT proof"
	go version
	echo "FEAT_DIT (sysctl): $(sysctl -n hw.optional.arm.FEAT_DIT 2>/dev/null || echo unknown)"
	echo "dit flag (/proc/cpuinfo): $(grep -qsw dit /proc/cpuinfo && echo yes || echo no)"
	echo "-- 1. Go's DIT tests on this CPU"
	(cd "$src" && go test -count=1 -v -run '^(TestWithDataIndependentTiming|TestDITPanic)$' crypto/subtle)
	echo "go test exit status: $?"
	echo "-- 2. secret work inside withDIT at $(git -C "$src" rev-parse HEAD)"
	grep -Hn 'subtle\.WithDataIndependentTiming(f)' "$src/secp256k1/dit_go124.go"
	grep -Hn 'withDIT(func' "$src/secp256k1/ecdsa.go" "$src/secp256k1/privatekey.go"
} >"$out" 2>&1
cat "$out"

problems=()
grep -q -- '^--- PASS: TestWithDataIndependentTiming' "$out" || problems+=("TestWithDataIndependentTiming did not pass")
grep -q -- '^--- PASS: TestDITPanic' "$out" || problems+=("TestDITPanic did not pass")
grep -q -- '--- SKIP' "$out" && problems+=("a DIT test was skipped (no FEAT_DIT)")
grep -q '^go test exit status: 0$' "$out" || problems+=("go test crypto/subtle failed")
grep -qE 'dit_go124\.go:[0-9]+:.*subtle\.WithDataIndependentTiming\(f\)' "$out" || problems+=("withDIT does not call crypto/subtle")
grep -qE 'ecdsa\.go:[0-9]+:.*withDIT\(func' "$out" || problems+=("Sign does not run inside withDIT")
grep -qE 'privatekey\.go:[0-9]+:.*withDIT\(func' "$out" || problems+=("PublicKey does not run inside withDIT")
if [ ${#problems[@]} -eq 0 ]; then
	echo "DIT proof: ok" | tee -a "$out"
else
	printf 'DIT proof FAILED: %s\n' "${problems[@]}" | tee -a "$out"
	exit 1
fi
