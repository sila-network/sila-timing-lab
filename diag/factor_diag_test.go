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
	"time"
)

// TestFactorDiag is a lab diagnostic, never S-8 evidence. AMD64 diagnostic 1
// (2026-11-28) showed a label bias of the official harness in ONE
// measurement at a fixed position of the sequence (PublicKey control first
// half, pooled t about -9 in all 6 runs), not tied to secret values or to
// the key arrays. This run measures the official structure (test a,b then
// b,a; control c,b then b,c) with each harness factor changed alone:
//
//	D  official: one array per class with a branch on the class, result
//	   slices grown by append, fixed measurement order
//	A  result buffers allocated before sampling (no growth, no allocation
//	   while sampling), otherwise official
//	B  both classes in ONE array at random slots, selected by index
//	   (no branch on the class), otherwise official
//	C  A + B + random order of the two measurements of a comparison
//
// The variant order is rotated in every repetition, so a position effect
// cannot stay on one variant. Environment: N, R, OPS.
func TestFactorDiag(t *testing.T) {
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
	// Sampler with buffers allocated before sampling; the result index is
	// selected without a branch on the class.
	samplePre := func(n int, load func(class, i int), run func()) (a, b []float64) {
		rng := rand.New(rand.NewSource(time.Now().UnixNano()))
		var buf [2][]float64
		buf[0], buf[1] = make([]float64, n), make([]float64, n)
		var cnt [2]int
		for i := 0; i < n; i++ {
			class := rng.Intn(2)
			load(class, i)
			start := time.Now()
			run()
			d := float64(time.Since(start).Nanoseconds())
			buf[class][cnt[class]] = d
			cnt[class]++
		}
		return buf[0][:cnt[0]], buf[1][:cnt[1]]
	}
	measure := func(pre bool, load func(int, int), run func()) float64 {
		var a, b []float64
		if pre {
			a, b = samplePre(samples, load, run)
		} else {
			a, b = sampleClasses(samples, load, run)
		}
		return maxAbsWelchPooled(a, b)
	}
	names := []string{"Sign", "PublicKey"}
	if v := os.Getenv("OPS"); v != "" {
		names = strings.Split(v, ",")
	}
	for _, name := range names {
		run := ops[name]
		for r := 0; r < reps; r++ {
			rng := rand.New(rand.NewSource(int64(7000*r + len(name))))
			a, b, c := make([]scalar, 256), make([]scalar, 256), make([]scalar, 256)
			for i := range a {
				a[i] = scalarFromBig(big.NewInt(int64(rng.Intn(255) + 1)))
				b[i] = scalarFromBig(new(big.Int).Mod(new(big.Int).SetBytes(randBytes(rng)), bigN))
				c[i] = scalarFromBig(new(big.Int).Mod(new(big.Int).SetBytes(randBytes(rng)), bigN))
			}
			ka, kb, kc := mk(a), mk(b), mk(c)
			sep := func(kx, ky []PrivateKey) func(int, int) {
				return func(class, i int) {
					if class == 0 {
						*key = kx[i%256]
					} else {
						*key = ky[i%256]
					}
				}
			}
			inter := func(kx, ky []PrivateKey) func(int, int) {
				ks := make([]PrivateKey, 512)
				slot := make([]int, 512)
				perm := rng.Perm(512)
				for i := 0; i < 256; i++ {
					ks[perm[2*i]], ks[perm[2*i+1]] = kx[i], ky[i]
					slot[2*i], slot[2*i+1] = perm[2*i], perm[2*i+1]
				}
				return func(class, i int) { *key = ks[slot[2*(i%256)+class]] }
			}
			type variant struct {
				tag              string
				pre, il, shuffle bool
			}
			vs := []variant{{"D", false, false, false}, {"A", true, false, false}, {"B", false, true, false}, {"C", true, true, true}}
			res := map[string]string{}
			for k := 0; k < len(vs); k++ {
				v := vs[(k+r)%len(vs)]
				loader := sep
				if v.il {
					loader = inter
				}
				cmp := func(kx, ky []PrivateKey) (h, p1, p2 float64) {
					swap := v.shuffle && rng.Intn(2) == 1
					l1, l2 := loader(kx, ky), loader(ky, kx)
					if swap {
						p2 = measure(v.pre, l2, run)
						p1 = measure(v.pre, l1, run)
					} else {
						p1 = measure(v.pre, l1, run)
						p2 = measure(v.pre, l2, run)
					}
					return (p1 - p2) / 2, p1, p2
				}
				th, t1, t2 := cmp(ka, kb)
				ch, c1, c2 := cmp(kc, kb)
				res[v.tag] = fmt.Sprintf(" %s(pos %d) test h %+6.2f (%+6.2f %+6.2f) ctl h %+6.2f (%+6.2f %+6.2f) |", v.tag, k, th, t1, t2, ch, c1, c2)
			}
			t.Logf("%-9s rep %d |%s%s%s%s", name, r, res["D"], res["A"], res["B"], res["C"])
		}
	}
	_ = sinkP
}
