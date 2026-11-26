// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Ahmed Ibrahim

// Diagnostic for S-8 "NOISY" results. NOT evidence for S-8 and not part of
// SILA: the lab copies this file next to secp256k1/timing_test.go in a
// checkout of the approved commit and runs it with SILA_DIAG=1. It reuses
// the official welchT/crop/maxAbsWelch unchanged and reproduces the
// official setup (fixed input variables, tiny vs random secrets, shares,
// counterbalanced halves) to measure, per half:
//   - official harness: test (a,b)/(b,a), control (c,b)/(b,c);
//   - A/A: the SAME secret set in both classes (b,b), twice: any |t| here is
//     harness/machine bias, never a secret dependence;
//   - "branchless" harness: identical, except that choosing the class's
//     input and storing the sample use array indexing instead of
//     class-dependent branches and closures, and both orders are
//     interleaved inside one pass.
//
// One JSON line per measurement goes to $SILA_DIAG_OUT.
package secp256k1

import (
	"encoding/json"
	"math"
	"math/big"
	"math/rand"
	"os"
	"sort"
	"strconv"
	"strings"
	"testing"
	"time"
)

type diagRec struct {
	Op, Variant, Cmp string
	Rep, Half        int
	T                float64    // signed max-|t| over crops (official statistic: each class cropped at ITS OWN percentile)
	TCrop            [4]float64 // t at keep 0.5, 0.75, 0.9, 1
	TPooled          float64    // same, but one crop threshold from the POOLED samples (dudect)
	TPooledCrop      [4]float64
	Kept0, Kept1     [3]int     // samples kept per class at keep 0.5, 0.75, 0.9 (official crop)
	Lim0, Lim1       [3]float64 // each class's own crop threshold (ns) at keep 0.5, 0.75, 0.9
	N0, N1           int
	Mean0, Mean1     float64 // ns, cropped at 0.5 (fast half)
	Med0, Med1       float64
	Slow             int         // samples > 10 x overall median
	Chunks           [10]float64 // overall median per time-ordered tenth (drift)
	ChunkDiff        [10]float64 // class0 - class1 median per tenth
	Start            string
	Secs             float64
}

// pooledCrop applies ONE threshold, the keep-percentile of both classes
// together, to both classes (as dudect does), instead of each class's own.
func pooledCrop(a, b []float64, keep float64) ([]float64, []float64) {
	if keep >= 1 {
		return append([]float64(nil), a...), append([]float64(nil), b...)
	}
	s := append(append([]float64(nil), a...), b...)
	sort.Float64s(s)
	limit := s[int(float64(len(s))*keep)]
	var x, y []float64
	for _, v := range a {
		if v <= limit {
			x = append(x, v)
		}
	}
	for _, v := range b {
		if v <= limit {
			y = append(y, v)
		}
	}
	return x, y
}

// pct is crop's threshold: s[int(n*keep)] of the sorted samples.
func pct(x []float64, keep float64) float64 {
	s := append([]float64(nil), x...)
	sort.Float64s(s)
	return s[int(float64(len(s))*keep)]
}

func median(x []float64) float64 {
	if len(x) == 0 {
		return math.NaN()
	}
	s := append([]float64(nil), x...)
	sort.Float64s(s)
	return s[len(s)/2]
}

func diagStats(op, variant, cmp string, rep, half int, cls []uint8, d []float64, start time.Time) diagRec {
	var a, b []float64
	for i, v := range d {
		if cls[i] == 0 {
			a = append(a, v)
		} else {
			b = append(b, v)
		}
	}
	r := diagRec{Op: op, Variant: variant, Cmp: cmp, Rep: rep, Half: half, N0: len(a), N1: len(b),
		Start: start.UTC().Format(time.RFC3339), Secs: time.Since(start).Seconds()}
	r.T = maxAbsWelch(a, b)
	for i, keep := range []float64{0.5, 0.75, 0.9, 1} {
		r.TCrop[i] = welchT(crop(a, keep), crop(b, keep))
		pa, pb := pooledCrop(a, b, keep)
		r.TPooledCrop[i] = welchT(pa, pb)
		if math.Abs(r.TPooledCrop[i]) > math.Abs(r.TPooled) {
			r.TPooled = r.TPooledCrop[i]
		}
		if i < 3 {
			r.Kept0[i], r.Kept1[i] = len(crop(a, keep)), len(crop(b, keep))
			r.Lim0[i], r.Lim1[i] = pct(a, keep), pct(b, keep)
		}
	}
	ca, cb := crop(a, 0.5), crop(b, 0.5)
	mean := func(x []float64) float64 {
		s := 0.0
		for _, v := range x {
			s += v
		}
		return s / float64(len(x))
	}
	r.Mean0, r.Mean1 = mean(ca), mean(cb)
	r.Med0, r.Med1 = median(a), median(b)
	m := median(d)
	for _, v := range d {
		if v > 10*m {
			r.Slow++
		}
	}
	n := len(d) / 10
	for k := 0; k < 10; k++ {
		r.Chunks[k] = median(d[k*n : (k+1)*n])
		var x, y []float64
		for i := k * n; i < (k+1)*n; i++ {
			if cls[i] == 0 {
				x = append(x, d[i])
			} else {
				y = append(y, d[i])
			}
		}
		r.ChunkDiff[k] = median(x) - median(y)
	}
	return r
}

func TestDiagTiming(t *testing.T) {
	if os.Getenv("SILA_DIAG") != "1" {
		t.Skip("set SILA_DIAG=1")
	}
	samples, reps := 200000, 6
	if v, err := strconv.Atoi(os.Getenv("SILA_DIAG_SAMPLES")); err == nil && v > 0 {
		samples = v
	}
	if v, err := strconv.Atoi(os.Getenv("SILA_DIAG_REPS")); err == nil && v > 0 {
		reps = v
	}
	out, err := os.Create(os.Getenv("SILA_DIAG_OUT"))
	if err != nil {
		t.Fatal(err)
	}
	defer out.Close()
	enc := json.NewEncoder(out)

	// ---- official setup (TestConstantTimeStatistical), unchanged ----
	var in scalar
	key := &PrivateKey{valid: true}
	var sink point
	var sinkS scalar
	var sinkP PublicKey
	digest := [32]byte{7}
	brng := rand.New(rand.NewSource(99))
	var ys [64]fieldElement
	var rhos [256]scalar
	for i := range ys {
		ys[i] = fieldFromRand(brng)
		_ = scalarFromBig(new(big.Int).SetBytes(randBytes(brng)))
	}
	for i := range rhos {
		rhos[i] = scalarFromBig(new(big.Int).Add(big.NewInt(1), new(big.Int).Mod(new(big.Int).SetBytes(randBytes(brng)), new(big.Int).Sub(bigN, big.NewInt(1)))))
	}
	idx := 0
	var in1, in2 scalar
	var in1c, in2c limbs
	var lam fieldElement
	loadScalar := func(k *scalar, kp *PrivateKey) {
		in = *k
		in1 = rhos[(idx+128)&255]
		in2.sub(k, &in1)
		in1c, in2c = in1.canonical(), in2.canonical()
		lam = ys[(idx*7)&63]
		*key = *kp
		idx++
	}
	mkKeys := func(x []scalar) []PrivateKey {
		ks := make([]PrivateKey, len(x))
		for i := range x {
			c := x[i].canonical()
			ks[i].valid = true
			ks[i].setShares(&c)
		}
		return ks
	}
	ops := []struct {
		name string
		run  func()
	}{
		{"timer only", func() {}},
		{"masked inverse", func() { sinkS.invMaskedShares(&in1, &in2, &rhos[idx&255]) }},
		{"masked k·G", func() { sink.scalarBaseMultShares(&in1c, &in2c, &lam, nil) }},
		{"Sign", func() { Sign(key, digest) }},
		{"PublicKey", func() { sinkP, _ = key.PublicKey() }},
	}

	// official sampler: closures with class branches, as sampleClasses + pair
	official := func(x, y []scalar, kx, ky []PrivateKey, run func()) ([]uint8, []float64) {
		rng := rand.New(rand.NewSource(time.Now().UnixNano()))
		cls := make([]uint8, 0, samples)
		d := make([]float64, 0, samples)
		load := func(class, i int) {
			if class == 0 {
				loadScalar(&x[i%256], &kx[i%256])
			} else {
				loadScalar(&y[i%256], &ky[i%256])
			}
		}
		for i := 0; i < samples; i++ {
			class := rng.Intn(2)
			load(class, i)
			start := time.Now()
			run()
			v := float64(time.Since(start).Nanoseconds())
			cls = append(cls, uint8(class))
			d = append(d, v)
		}
		return cls, d
	}
	// branchless sampler: inputs chosen by index, samples stored by index;
	// preallocated, no class-dependent branch or call near the timed region.
	branchless := func(x, y []scalar, kx, ky []PrivateKey, run func()) ([]uint8, []float64) {
		rng := rand.New(rand.NewSource(time.Now().UnixNano()))
		srcS := [2][]scalar{x, y}
		srcK := [2][]PrivateKey{kx, ky}
		cls := make([]uint8, samples)
		d := make([]float64, samples)
		for i := range cls {
			cls[i] = uint8(rng.Intn(2))
		}
		for i := 0; i < samples; i++ {
			c := cls[i]
			loadScalar(&srcS[c][i%256], &srcK[c][i%256])
			start := time.Now()
			run()
			d[i] = float64(time.Since(start).Nanoseconds())
		}
		return cls, d
	}

	only := os.Getenv("SILA_DIAG_OPS")
	seed := time.Now().UnixNano()
	for _, op := range ops {
		if only != "" && !strings.Contains(only, op.name) {
			continue
		}
		for r := 0; r < reps; r++ {
			rng := rand.New(rand.NewSource(seed + int64(r)))
			a, b, c := make([]scalar, 256), make([]scalar, 256), make([]scalar, 256)
			for i := range a {
				a[i] = scalarFromBig(big.NewInt(int64(rng.Intn(255) + 1)))
				b[i] = scalarFromBig(new(big.Int).Mod(new(big.Int).SetBytes(randBytes(rng)), bigN))
				c[i] = scalarFromBig(new(big.Int).Mod(new(big.Int).SetBytes(randBytes(rng)), bigN))
			}
			ka, kb, kc := mkKeys(a), mkKeys(b), mkKeys(c)
			type cmp struct {
				name   string
				x, y   []scalar
				kx, ky []PrivateKey
			}
			cmps := []cmp{
				{"test a,b", a, b, ka, kb}, {"test b,a", b, a, kb, ka},
				{"control c,b", c, b, kc, kb}, {"control b,c", b, c, kb, kc},
				{"AA b,b #1", b, b, kb, kb}, {"AA b,b #2", b, b, kb, kb},
			}
			for _, v := range []struct {
				name string
				f    func(x, y []scalar, kx, ky []PrivateKey, run func()) ([]uint8, []float64)
			}{{"official", official}, {"branchless", branchless}} {
				for h, cm := range cmps {
					st := time.Now()
					cls, d := v.f(cm.x, cm.y, cm.kx, cm.ky, op.run)
					rec := diagStats(op.name, v.name, cm.name, r, h, cls, d, st)
					if err := enc.Encode(rec); err != nil {
						t.Fatal(err)
					}
					t.Logf("%-14s %-10s rep %d %-12s t %7.2f  pooled %7.2f  mean0-mean1 %7.2f ns  slow %d", op.name, v.name, r, cm.name, rec.T, rec.TPooled, rec.Mean0-rec.Mean1, rec.Slow)
				}
			}
		}
	}
	_ = sinkP
	_ = sink
	_ = sinkS
	_ = in
}
