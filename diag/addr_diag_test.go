// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Ahmed Ibrahim

package secp256k1

import (
	"fmt"
	"math/big"
	"math/rand"
	"os"
	"strconv"
	"strings"
	"testing"
)

// TestAddrDiag is a lab diagnostic, never S-8 evidence. It explains the
// AMD64 run 4 finding: the PublicKey random-vs-random control was positive
// in all 10 runs, and Sign's production statistic was mostly negative.
//
// Each comparison is measured as in the official harness: two measurements
// (classes x,y then y,x) with the pooled-crop statistic p1, p2. The half
// difference h = (p1 - p2)/2 cancels a position bias only when it is the
// SAME in both measurements; the position part s = (p1 + p2)/2 is logged too.
//
//	AA      b vs b (same array, same values): any h is pure harness effect
//	same    copy-of-b vs b (same values, other array): address only
//	ctl     c vs b, separate arrays (the official control)
//	ctlrev  the same, with the two measurements in reverse order: a
//	        time drift of the position bias flips the sign of h, a real
//	        difference between c and b does not
//	both    c vs b, both arrays read on every sample (same footprint)
//	test    a (tiny secrets) vs b (the official test)
//	inter   a vs b stored interleaved in one array
//
// Environment: N samples per measurement, R repetitions, OPS (Sign,PublicKey).
func TestAddrDiag(t *testing.T) {
	samples, _ := strconv.Atoi(os.Getenv("N"))
	reps, _ := strconv.Atoi(os.Getenv("R"))
	if samples <= 0 || reps <= 0 {
		t.Skip("set N and R")
	}
	key := &PrivateKey{valid: true}
	var sinkP PublicKey
	digest := [32]byte{7}
	ops := map[string]func(){
		"Sign":      func() { Sign(key, digest) },
		"PublicKey": func() { sinkP, _ = key.PublicKey() },
	}
	mk := func(x []scalar) []PrivateKey {
		ks := make([]PrivateKey, len(x))
		for i := range x {
			c := x[i].canonical()
			ks[i].valid = true
			ks[i].setShares(&c)
		}
		return ks
	}
	var sink uint64
	names := []string{"Sign", "PublicKey"}
	if v := os.Getenv("OPS"); v != "" {
		names = strings.Split(v, ",")
	}
	for _, name := range names {
		run := ops[name]
		for r := 0; r < reps; r++ {
			rng := rand.New(rand.NewSource(int64(1000*r + len(name))))
			a, b, c := make([]scalar, 256), make([]scalar, 256), make([]scalar, 256)
			for i := range a {
				a[i] = scalarFromBig(big.NewInt(int64(rng.Intn(255) + 1)))
				b[i] = scalarFromBig(new(big.Int).Mod(new(big.Int).SetBytes(randBytes(rng)), bigN))
				c[i] = scalarFromBig(new(big.Int).Mod(new(big.Int).SetBytes(randBytes(rng)), bigN))
			}
			ka, kb, kc := mk(a), mk(b), mk(c)
			kbCopy := make([]PrivateKey, 256)
			copy(kbCopy, kb)
			inter := make([]PrivateKey, 512) // a at even, b at odd indexes
			for i := 0; i < 256; i++ {
				inter[2*i], inter[2*i+1] = ka[i], kb[i]
			}
			sep := func(kx, ky []PrivateKey) func(int, int) {
				return func(class, i int) {
					if class == 0 {
						*key = kx[i%256]
					} else {
						*key = ky[i%256]
					}
				}
			}
			both := func(kx, ky []PrivateKey) func(int, int) {
				return func(class, i int) {
					x, y := kx[i%256], ky[i%256]
					sink ^= x.c1[0] ^ y.c1[0]
					if class == 0 {
						*key = x
					} else {
						*key = y
					}
				}
			}
			il := func(first int) func(int, int) {
				return func(class, i int) { *key = inter[2*(i%256)+(class^first)] }
			}
			type res struct{ h, s, p1, p2 float64 }
			pair := func(l1, l2 func(int, int)) res {
				_, p1 := measureClassesBoth(samples, l1, run)
				_, p2 := measureClassesBoth(samples, l2, run)
				return res{(p1 - p2) / 2, (p1 + p2) / 2, p1, p2}
			}
			line := fmt.Sprintf("%-9s rep %d |", name, r)
			add := func(tag string, x res) {
				line += fmt.Sprintf(" %s h %+6.2f s %+6.2f (%+6.2f %+6.2f) |", tag, x.h, x.s, x.p1, x.p2)
			}
			add("AA", pair(sep(kb, kb), sep(kb, kb)))
			add("same", pair(sep(kbCopy, kb), sep(kb, kbCopy)))
			add("ctl", pair(sep(kc, kb), sep(kb, kc)))
			rev := pair(sep(kb, kc), sep(kc, kb)) // reverse order; h negated to compare with ctl
			rev.h = -rev.h
			add("ctlrev", rev)
			add("both", pair(both(kc, kb), both(kb, kc)))
			add("test", pair(sep(ka, kb), sep(kb, ka)))
			add("inter", pair(il(0), il(1)))
			t.Log(line)
		}
	}
	_ = sinkP
	_ = sink
}
