# S-8 "NOISY" diagnosis (2026-11-26)

Free diagnosis after two NOISY runs on Vultr bare metal (AMD EPYC 4245P,
results/amd64-baremetal-vultr-2026-11-26-run1-NOISY and -run3-boostoff-NOISY).
Nothing here is S-8 evidence (shared GitHub runners); SILA production code,
the 4.5 bound and the 9-of-10 rule are unchanged.

## Cause (proven on identical data)

`crop()` in secp256k1/timing_test.go (approved commit 75939d59) crops each
class at **its own** percentile `s[int(n*keep)]`; `maxAbsWelch` takes the
largest |t| over keep 0.5/0.75/0.9/1. The threshold is then a random,
class-specific quantity that Welch's variance ignores. When the timing
distribution is multimodal or quantised (ties) near a crop level, two
classes drawn from the SAME distribution give |t| far above 4.5, with a
random sign. dudect crops both classes at one threshold from the pooled
samples; with that, the false excursions disappear.

| Evidence | Official (own-percentile crop) | Pooled crop |
|---|---|---|
| Simulation, identical bimodal 50/50, 1,000,000 samples: runs \|t\|>4.5 | 20 %, P(NOISY) 62 % | 0 % |
| Simulation, identical bimodal 75/25, 1,000,000 samples | 10 %, P(NOISY) 26 % | 0 % |
| Simulation, real 10 ns shift / 5 % tail leak (power) | detected 100 % | detected 100 % |
| Go test TestTimingDetectorBimodalNull (identical data) | FAILS, \|t\| = 8.19 | passes |
| GitHub runners amd64 + arm64, same samples, 10 reps x 5 ops x 2 harnesses: halves \|t\|>4.5 | 177 / 1200 | 7 / 1200 |
| … control runs \|t\|>4.5 | 25 | 0 |
| … A/A runs (same secret set in both classes) \|t\|>4.5 | 21 | 0 |
| … NOISY verdicts | 6 of 20 path/harness cells | 0 |

On arm64 runners the timer ticks in ~7-8 ns steps: the two classes' own
thresholds differ by exactly one tick (e.g. 14560 vs 14567 ns) and the kept
shares by up to 4 % (0.7504 vs 0.7847), giving official |t| up to 23 on A/A
data while the pooled |t| stays below 4.5.

Ruled out: AMD boost (run 3 had it disabled and verified, still NOISY);
class-dependent branches/positional bias of the sampler (a branchless
sampler shows the same mechanism: 71 vs 106 official-statistic excursions, 0 pooled for
both); temperature (47-49 C); virtualisation.

Not proven: that every Vultr excursion came from this mechanism (the
official output does not record the crop level). The Vultr pattern
(isolated runs, random sign, production and control together, up to 82)
matches it, and the simulation shows the effect grows with the sample
count (11 % at 200k, 20 % at 1M).

## Fix adopted in SILA (2026-11-28): dual rule, not pooled-only

Validation (diag/validate_pooled.py; outputs results/S8-validate-dual-200k.txt
and -1m.txt) showed that the pooled crop ALONE loses real leaks: a fixed
threshold compresses a shift (at keep 0.5 a normal keeps ~36 % of it).
At 1,000,000 samples: a 1 % / 1000 ns rare leak on heavy-tailed timings is
found in 100 % of runs by the own-percentile statistic and 0 % by pooled;
a 3 ns shift on bimodal timings 80 % vs 30 %. diag/proposed-pooled-crop.patch
is therefore superseded.

sila-core-primitives dev/s8-pooled-crop (test file only) computes both
statistics from the same samples: FAIL if either has all 10 runs beyond 4.5
with one sign (the own-crop artifact has a random sign: P(false FAIL)
<= 5e-11 per path); NOISY on the pooled control only (0 false NOISY in
1,000 runs at 200k and 150 at 1M; old rule up to 54 %). Power is at least
that of the approved statistic in every simulated case.

## Runs

- Diagnosis + simulation: https://github.com/sila-network/sila-timing-lab/actions/runs/45856732024
- Fix check (official fails the new control, patch passes all): https://github.com/sila-network/sila-timing-lab/actions/runs/45859623800
- Code: diag/ on branch dev/s8-diag.
