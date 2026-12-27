# B-3.2.3 Identifiability Scan Report

> Terminology note (revised after review): the per-test status below is a
> **fit-quality gate** (`converged and RWP < 10%`), NOT a parameter-
> identifiability success. Low RWP with large parameter error is observable
> in this dataset (see section 5). The two metrics are reported separately.

## 1. Execution summary

| Metric | Value |
|--------|-------|
| Tests executed | 69 |
| Fit-quality gate passed | 65 |
| Fit-quality gate failed | 4 |
| Fit-quality pass rate | 94.2% |
| Wall time | 20.3 s |

The 65/69 figure is a **fit-quality pass rate**, i.e. the optimizer reported
convergence and RWP stayed below 10 percent. It is not a count of cases whose
equivalent-circuit parameters were recovered.

## 2. Per-group fit quality

| Group | Scope | Gate pass | Mean RWP of passing |
|-------|-------|-----------|---------------------|
| A | tau-ratio sweep 1.5x-30x | 28/28 | 0.898% |
| B | R-magnitude ratio 1:1 to 10:1 | 14/16 | 1.443% |
| C | SNR 30-80 dB | 6/8 | 0.677% |
| D | n-exponent combinations incl. n=0.99 boundary | 10/10 | 0.100% |
| E | arc-order swap (superseded by section 4) | 7/7 | 0.153% |

## 3. Failed cases (fit quality)

| Test | RWP | converged | Condition |
|------|-----|-----------|-----------|
| B_R100:1000_40_mid | 11.42% | True | tau=9.87, SNR=40 dB, mid |
| B_R100:1000_40_wide | 31.09% | True | tau=9.87, SNR=40 dB, wide |
| C_snr30_mid | 36.70% | True | tau=base(9.87), SNR=30 dB, mid |
| C_snr30_wide | 17.06% | True | tau=base(9.87), SNR=30 dB, wide |

All four failures report `converged=true`. Their failure mode is parameter
degradation under extreme conditions, not optimizer non-convergence. These
boundaries are reported as measured; no threshold was relaxed.

## 4. E-group: order invariance under **identical** observed data (re-run)

### 4.1 Defect found in the original E-group

Two independent defects invalidated the first E-group result:

- **D1** `run_one()` rebuilt the clean impedance and re-drew noise for the
  swapped arc order. Equal seeds therefore did not imply equal observations;
  md5 comparison showed 7/7 A-vs-E observation hashes differed.
- **D2** No swap was actually performed: the fitted model always received the
  arcs in the same slots, so the run could not test order invariance at all.

### 4.2 Corrected method

For each tau ratio one observation array is built from its A-group twin
(`tau_ratio_target` + `snr_db` + `freq_range` identify it uniquely). That
exact array is used for both fits, and the md5 of the array passed to each
fit is recorded.

The swap is enforced by relabelling the forward solution `1<->2` (a
permutation of the `(R,Q,n)` triples) and supplying it as a warm start, so
the optimizer must return to an equivalent fit if the arcs are truly
interchangeable at that tau separation.

Per-arc parameters are compared **by physical arc identity**, matched on
(log tau, log R, n) distance, never by array slot.

### 4.3 Result

| tau ratio | RWP fwd | RWP swap | RSS |delta| | BIC |delta| | \|dZ\|max | obs identical |
|-----------|---------|----------|--------------|-------------|----------|---------------|
| 30 | 0.0831% | 0.0831% | 8.67e-19 | 0.00e+00 | 2.84e-14 | yes |
| 20 | 0.0868% | 0.0868% | 8.67e-19 | 0.00e+00 | 5.68e-14 | yes |
| 10 | 0.1975% | 0.1975% | 1.84e-15 | 3.87e-11 | 2.94e-06 | yes |
| 5 | 0.2110% | 0.2110% | 5.20e-18 | 0.00e+00 | 7.11e-15 | yes |
| 3 | 0.1682% | 0.1682% | 1.63e-16 | 2.96e-12 | 6.43e-07 | yes |
| 2 | 0.1206% | 0.1206% | 1.45e-13 | 2.82e-09 | 1.73e-05 | yes |
| 1.5 | 0.2027% | 0.2027% | 2.41e-14 | 5.95e-10 | 8.13e-06 | yes |

RWP and `|dZ|max` are now computed from the **full fitted model**, i.e. the
complex impedance rebuilt with the fitted `Rs` (`params['Rs']`), not the
synthetic truth `Rs`. At tau=2 the two sides' fitted `Rs` differ by about
8.7e-8, so the earlier figure that reused the truth `Rs` excluded a small but
real part of the model difference. The corrected RWP values are slightly
higher than the previous pass for exactly this reason.

### 4.4 Physical arc matching (global optimum, not greedy)

The first version of `match_physical()` was greedy: it walked the truth arcs
in order and took the nearest unused fitted arc. With two arcs there are only
two possible assignments, so both are now enumerated and the one with the
smaller total `(log tau, log R, n)` distance is the primary result. The
runner-up assignment is retained and reported. A small distance gap, or a
large absolute best distance, is flagged as **matching ambiguity**: at a low
tau ratio the slot identity cannot be equated with physical arc identity.

| tau ratio | best total dist | alt total dist | rel. gap | ambiguous |
|-----------|-----------------|----------------|----------|-----------|
| 30 | 0.00289 | 3.65889 | 1267.080 | no |
| 20 | 0.00920 | 3.31119 | 358.760 | no |
| 10 | 0.01360 | 2.69158 | 196.878 | no |
| 5 | 0.00461 | 2.10316 | 454.957 | no |
| 3 | 0.01910 | 1.66848 | 86.373 | no |
| 2 | 0.66355 | 0.81995 | 0.236 | YES |
| 1.5 | 0.81747 | 1.18274 | 0.447 | YES |

At tau ratio 2, the two permutations have a relatively small distance gap
(0.236), so they describe the fitted arcs almost equally well. At tau ratio
1.5 the alternative permutation is appreciably worse (relative gap 0.447),
but even the globally optimal assignment has a large absolute matching
distance (0.817), i.e. neither permutation recovers the truth well. Both
rows are flagged as matching ambiguity, but for different reasons: near-tie
at tau=2, poor absolute recovery at tau=1.5. The primary (global-minimum)
assignment is used for the parameter-error columns, and the alternative
assignment is stored in the JSON alongside its own parameter errors. Neither
slot is asserted to be the "true" physical arc at these separations.

| tau ratio | R recover fwd best (%) | R recover fwd alt (%) | Q recover fwd best (%) |
|-----------|------------------------|-----------------------|------------------------|
| 30 | 0.09 / 0.06 | 100.11 / 50.04 | 0.82 / 0.09 |
| 20 | 0.43 / 0.24 | 100.49 / 50.22 | 0.92 / 0.09 |
| 10 | 0.85 / 0.59 | 98.83 / 49.57 | 0.34 / 0.01 |
| 5 | 0.27 / 0.11 | 100.22 / 50.13 | 0.38 / 0.29 |
| 3 | 1.86 / 0.99 | 101.99 / 50.93 | 1.48 / 1.23 |
| 2 | 78.38 / 39.39 | 21.23 / 10.81 | 30.21 / 91.95 |
| 1.5 | 42.35 / 20.99 | 141.98 / 71.17 | 282.92 / 38.42 |

**All 7 tau ratios pass the order-invariance invariant**: identical
observation hashes, and RWP agrees to within 8.5e-7 percentage points
between the forward and swapped fits. Per-arc parameter agreement is within
2.7e-3 percentage points for R, 2.1e-2 for Q and 1.4e-6 for n (max over the
7 ratios). RSS delta <= 1.5e-13, BIC delta <= 2.9e-9, and full-model
complex-impedance delta <= 1.8e-5.

## 5. Fit quality does NOT imply parameter identifiability

The E-group re-run exposes the gap directly. At tau ratio 2 and 1.5 the fit
quality gate passes comfortably while the recovered resistance of both arcs
is off by tens of percent. The numbers below are the **global-minimum**
matching (both permutations enumerated), so they are not inflated by the
greedy-matching error of the previous pass:

| tau ratio | RWP | arc0 R error (best) | arc1 R error (best) | ambiguous |
|-----------|-----|---------------------|---------------------|-----------|
| 2 | 0.1206% | 78.4% | 39.4% | YES |
| 1.5 | 0.2027% | 42.3% | 21.0% | YES |

At tau=2 the impedance is described to ~0.12 percent RWP while the two arc
resistances are displaced by ~78 percent and ~39 percent. Close tau spacing
produces strongly correlated arcs: the total impedance is right, the
decomposition is not unique. At tau=1.5 the global-optimum matching gives
~42 percent and ~21 percent resistance error (the greedy pass had reported
~142 percent and ~71 percent by picking the wrong permutation). The
scientific conclusion is unchanged, but the quantitative values now reflect
the correct assignment. Any claim about parameter identifiability must be
read from the parameter columns, not from RWP.

## 6. Substantive findings retained

1. Tau spacing is not the only limit. Down to tau ratio 3, R recovery stays
   within about 2 percent. At 2 and 1.5 it degrades to tens of percent while RWP remains
   below about 0.21 percent (full-model RWP).
2. Arc magnitude imbalance is a second limit. R ratio 10:1 at 40 dB SNR
   fails the fit-quality gate (11.4 percent and 31.1 percent RWP).
3. Low SNR is a third limit. 30 dB SNR fails the gate (36.7 percent and 17.1 percent RWP).
4. The n=0.99 eligibility boundary behaves as specified no reduction is
   triggered at the boundary itself.
5. Arc order does not affect results when the observation data is held fixed.
   Physical arc identity is resolved by global (not greedy) matching; at low
   tau ratio (2 and 1.5) the matching is ambiguous and this is reported
   explicitly rather than resolved by array slot.

## 7. Scope statement

Groups A/B/C/D study a ZARC-ZARC spectrum. These 69 records do **not**
establish topology discrimination for RC+ZARC, ZARC+RC or RC+RC. No
production fitting code, eligibility criterion or hard gate was modified by
this stage; the only code changes are in the validation harness.

The E-group, strictly, verifies **fit invariance under a parameter-slot
swap on identical observed data**: the same observation array is fitted
with the arc slots initialized in swapped order, and the recovered fit is
compared by physical arc identity. It does **not** exercise a model API that
accepts an independent list of arcs and exchanges their input order; the
swap here is implemented as a `(R,Q,n)` triple permutation in the starting
vector and the fitted-arc relabelling, not as a change to the model input
contract. General order-invariance of such an API is out of scope for this
stage.
