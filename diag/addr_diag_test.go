// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Ahmed Ibrahim

package secp256k1

import (
	"math/big"
	"math/rand"
	"os"
	"strconv"
	"strings"
	"testing"
)

// Diagnostic, not part of SILA. It separates a value dependence from a
// harness address effect in the S-8 Sign and PublicKey paths.
// Loader "sep": the key is copied from the class's own array, as in the
// official harness. Loader "both": both arrays' entries are read on every
// sample (same cache footprint for both classes), then the chosen one is
// copied. Comparisons, each counterbalanced (pooled crop):
//   test   a (tiny secrets) vs b (random)
//   ctl    c (random) vs b (random)
//   same   b vs a copy of b in another array (identical values)
//   inter  a vs b stored interleaved in ONE array (same address region)
func TestAddrDiag2(t *testing.T) {
	samples, _ := strconv.Atoi(os.Getenv("N"))
	reps, _ := strconv.Atoi(os.Getenv("R"))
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
	only := os.Getenv("OPS")
	for _, name := range []string{"Sign", "PublicKey"} {
		if only != "" && !strings.Contains(only, name) {
			continue
		}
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
			il := func(first int) func(int, int) { // interleaved single array
				return func(class, i int) {
					*key = inter[2*(i%256)+(class^first)]
				}
			}
			half := func(l1, l2 func(int, int)) float64 {
				_, p1 := measureClassesBoth(samples, l1, run)
				_, p2 := measureClassesBoth(samples, l2, run)
				return (p1 - p2) / 2
			}
			t.Logf("%-9s rep %d | sep: test %+6.2f ctl %+6.2f same %+6.2f | both: test %+6.2f ctl %+6.2f same %+6.2f | inter: test %+6.2f",
				name, r,
				half(sep(ka, kb), sep(kb, ka)), half(sep(kc, kb), sep(kb, kc)), half(sep(kbCopy, kb), sep(kb, kbCopy)),
				half(both(ka, kb), both(kb, ka)), half(both(kc, kb), both(kb, kc)), half(both(kbCopy, kb), both(kb, kbCopy)),
				half(il(0), il(1)))
		}
	}
	_ = sinkP
	_ = sink
}
