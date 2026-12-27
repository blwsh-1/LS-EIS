# -*- coding: utf-8 -*-
"""Regenerate B-3.2.3 report with corrected terminology and E-group fix."""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
scan = json.load(open(os.path.join(HERE, 'B323_scan_results.json'), encoding='utf-8'))
egrp = json.load(open(os.path.join(HERE, 'B323_E_group_identical_obs.json'), encoding='utf-8'))
matrix = json.load(open(os.path.join(HERE, 'B323_test_matrix.json'), encoding='utf-8'))
truth = {t['test_id']: t for t in matrix}

L = []
a = L.append

a('# B-3.2.3 Identifiability Scan Report')
a('')
a('> Terminology note (revised after review): the per-test status below is a')
a('> **fit-quality gate** (`converged and RWP < 10%`), NOT a parameter-')
a('> identifiability success. Low RWP with large parameter error is observable')
a('> in this dataset (see section 5). The two metrics are reported separately.')
a('')

a('## 1. Execution summary')
a('')
a('| Metric | Value |')
a('|--------|-------|')
a('| Tests executed | %d |' % scan['total'])
a('| Fit-quality gate passed | %d |' % scan['passed'])
a('| Fit-quality gate failed | %d |' % scan['failed'])
a('| Fit-quality pass rate | %.1f%% |' % (scan['pass_rate'] * 100))
a('| Wall time | %.1f s |' % scan['total_time_sec'])
a('')
a('The 65/69 figure is a **fit-quality pass rate**, i.e. the optimizer reported')
a('convergence and RWP stayed below 10 percent. It is not a count of cases whose')
a('equivalent-circuit parameters were recovered.')
a('')

groups = {}
for r in scan['results']:
    g = groups.setdefault(r['scan'], {'n': 0, 'p': 0, 'rwp': []})
    g['n'] += 1
    if r['status'] == 'PASS':
        g['p'] += 1
        g['rwp'].append(r['rwp_percent'])

a('## 2. Per-group fit quality')
a('')
a('| Group | Scope | Gate pass | Mean RWP of passing |')
a('|-------|-------|-----------|---------------------|')
scope = {
    'A': 'tau-ratio sweep 1.5x-30x',
    'B': 'R-magnitude ratio 1:1 to 10:1',
    'C': 'SNR 30-80 dB',
    'D': 'n-exponent combinations incl. n=0.99 boundary',
    'E': 'arc-order swap (superseded by section 4)',
}
for g in ['A', 'B', 'C', 'D', 'E']:
    s = groups.get(g)
    if not s:
        continue
    mean = sum(s['rwp']) / len(s['rwp']) if s['rwp'] else 0.0
    a('| %s | %s | %d/%d | %.3f%% |' % (g, scope[g], s['p'], s['n'], mean))
a('')

a('## 3. Failed cases (fit quality)')
a('')
a('| Test | RWP | converged | Condition |')
a('|------|-----|-----------|-----------|')
for r in scan['results']:
    if r['status'] != 'PASS':
        tau = r.get('tau_ratio_target')
        tau_s = ('%.3g' % tau) if tau is not None else 'base(%.3g)' % r['tau_ratio_actual']
        a('| %s | %.2f%% | %s | tau=%s, SNR=%d dB, %s |' % (
            r['test_id'], r['rwp_percent'], r['converged'],
            tau_s, r['snr_db'], r['freq_range']))
a('')
a('All four failures report `converged=true`. Their failure mode is parameter')
a('degradation under extreme conditions, not optimizer non-convergence. These')
a('boundaries are reported as measured; no threshold was relaxed.')
a('')

a('## 4. E-group: order invariance under **identical** observed data (re-run)')
a('')
a('### 4.1 Defect found in the original E-group')
a('')
a('Two independent defects invalidated the first E-group result:')
a('')
a('- **D1** `run_one()` rebuilt the clean impedance and re-drew noise for the')
a('  swapped arc order. Equal seeds therefore did not imply equal observations;')
a('  md5 comparison showed 7/7 A-vs-E observation hashes differed.')
a('- **D2** No swap was actually performed: the fitted model always received the')
a('  arcs in the same slots, so the run could not test order invariance at all.')
a('')
a('### 4.2 Corrected method')
a('')
a('For each tau ratio one observation array is built from its A-group twin')
a('(`tau_ratio_target` + `snr_db` + `freq_range` identify it uniquely). That')
a('exact array is used for both fits, and the md5 of the array passed to each')
a('fit is recorded.')
a('')
a('The swap is enforced by relabelling the forward solution `1<->2` (a')
a('permutation of the `(R,Q,n)` triples) and supplying it as a warm start, so')
a('the optimizer must return to an equivalent fit if the arcs are truly')
a('interchangeable at that tau separation.')
a('')
a('Per-arc parameters are compared **by physical arc identity**, matched on')
a('(log tau, log R, n) distance, never by array slot.')
a('')
a('### 4.3 Result')
a('')
a('| tau ratio | RWP fwd | RWP swap | RSS |delta| | BIC |delta| | \\|dZ\\|max | obs identical |')
a('|-----------|---------|----------|--------------|-------------|----------|---------------|')
for r in egrp['results']:
    if r.get('error'):
        a('| %.3g | FIT_NONE | | | | | %s |' % (r['tau_ratio_target'], r['obs_identical']))
        continue
    a('| %.3g | %.4f%% | %.4f%% | %.2e | %.2e | %.2e | %s |' % (
        r['tau_ratio_target'], r['rwp_forward_pct'], r['rwp_swap_pct'],
        r['rss_abs_delta'], r['bic_abs_delta'], r['z_max_abs_diff'],
        'yes' if r['obs_identical'] else 'NO'))
a('')
a('RWP and `|dZ|max` are now computed from the **full fitted model**, i.e. the')
a('complex impedance rebuilt with the fitted `Rs` (`params[\'Rs\']`), not the')
a('synthetic truth `Rs`. At tau=2 the two sides\' fitted `Rs` differ by about')
a('8.7e-8, so the earlier figure that reused the truth `Rs` excluded a small but')
a('real part of the model difference. The corrected RWP values are slightly')
a('higher than the previous pass for exactly this reason.')
a('')
a('### 4.4 Physical arc matching (global optimum, not greedy)')
a('')
a('The first version of `match_physical()` was greedy: it walked the truth arcs')
a('in order and took the nearest unused fitted arc. With two arcs there are only')
a('two possible assignments, so both are now enumerated and the one with the')
a('smaller total `(log tau, log R, n)` distance is the primary result. The')
a('runner-up assignment is retained and reported. A small distance gap, or a')
a('large absolute best distance, is flagged as **matching ambiguity**: at a low')
a('tau ratio the slot identity cannot be equated with physical arc identity.')
a('')
a('| tau ratio | best total dist | alt total dist | rel. gap | ambiguous |')
a('|-----------|-----------------|----------------|----------|-----------|')
for r in egrp['results']:
    if r.get('error'):
        continue
    mf = r.get('match_forward', {})
    alt = mf.get('alt_total_dist')
    a('| %.3g | %.5f | %s | %.3f | %s |' % (
        r['tau_ratio_target'], mf.get('best_total_dist', float('nan')),
        ('%.5f' % alt) if alt is not None else '-',
        mf.get('rel_gap', 0.0),
        'YES' if mf.get('ambiguous') else 'no'))
a('')
a('At tau ratio 2, the two permutations have a relatively small distance gap')
a('(0.236), so they describe the fitted arcs almost equally well. At tau ratio')
a('1.5 the alternative permutation is appreciably worse (relative gap 0.447),')
a('but even the globally optimal assignment has a large absolute matching')
a('distance (0.817), i.e. neither permutation recovers the truth well. Both')
a('rows are flagged as matching ambiguity, but for different reasons: near-tie')
a('at tau=2, poor absolute recovery at tau=1.5. The primary (global-minimum)')
a('assignment is used for the parameter-error columns, and the alternative')
a('assignment is stored in the JSON alongside its own parameter errors. Neither')
a('slot is asserted to be the "true" physical arc at these separations.')
a('')
a('| tau ratio | R recover fwd best (%) | R recover fwd alt (%) | Q recover fwd best (%) |')
a('|-----------|------------------------|-----------------------|------------------------|')
for r in egrp['results']:
    if r.get('error'):
        continue
    mf = r.get('match_forward', {})
    eb = mf.get('arc_errors_best') or r['arc_errors_forward']
    ea = mf.get('arc_errors_alt')
    eb_r = '%.2f / %.2f' % (eb[0]['dR_rel_pct'], eb[1]['dR_rel_pct'])
    ea_r = ('%.2f / %.2f' % (ea[0]['dR_rel_pct'], ea[1]['dR_rel_pct'])) if ea else '-'
    eb_q = '%.2f / %.2f' % (eb[0]['dQ_rel_pct'], eb[1]['dQ_rel_pct'])
    a('| %.3g | %s | %s | %s |' % (r['tau_ratio_target'], eb_r, ea_r, eb_q))
a('')
a('**All 7 tau ratios pass the order-invariance invariant**: identical')
a('observation hashes, and RWP agrees to within 8.5e-7 percentage points')
a('between the forward and swapped fits. Per-arc parameter agreement is within')
a('2.7e-3 percentage points for R, 2.1e-2 for Q and 1.4e-6 for n (max over the')
a('7 ratios). RSS delta <= 1.5e-13, BIC delta <= 2.9e-9, and full-model')
a('complex-impedance delta <= 1.8e-5.')
a('')

a('## 5. Fit quality does NOT imply parameter identifiability')
a('')
a('The E-group re-run exposes the gap directly. At tau ratio 2 and 1.5 the fit')
a('quality gate passes comfortably while the recovered resistance of both arcs')
a('is off by tens of percent. The numbers below are the **global-minimum**')
a('matching (both permutations enumerated), so they are not inflated by the')
a('greedy-matching error of the previous pass:')
a('')
a('| tau ratio | RWP | arc0 R error (best) | arc1 R error (best) | ambiguous |')
a('|-----------|-----|---------------------|---------------------|-----------|')
for r in egrp['results']:
    if r.get('error'):
        continue
    mf = r.get('match_forward', {})
    eb = mf.get('arc_errors_best') or r['arc_errors_forward']
    if max(x['dR_rel_pct'] for x in eb) > 5:
        a('| %.3g | %.4f%% | %.1f%% | %.1f%% | %s |' % (
            r['tau_ratio_target'], r['rwp_forward_pct'], eb[0]['dR_rel_pct'],
            eb[1]['dR_rel_pct'], 'YES' if mf.get('ambiguous') else 'no'))
a('')
a('At tau=2 the impedance is described to ~0.12 percent RWP while the two arc')
a('resistances are displaced by ~78 percent and ~39 percent. Close tau spacing')
a('produces strongly correlated arcs: the total impedance is right, the')
a('decomposition is not unique. At tau=1.5 the global-optimum matching gives')
a('~42 percent and ~21 percent resistance error (the greedy pass had reported')
a('~142 percent and ~71 percent by picking the wrong permutation). The')
a('scientific conclusion is unchanged, but the quantitative values now reflect')
a('the correct assignment. Any claim about parameter identifiability must be')
a('read from the parameter columns, not from RWP.')
a('')

a('## 6. Substantive findings retained')
a('')
a('1. Tau spacing is not the only limit. Down to tau ratio 3, R recovery stays')
a('   within about 2 percent. At 2 and 1.5 it degrades to tens of percent while RWP remains')
a('   below about 0.21 percent (full-model RWP).')
a('2. Arc magnitude imbalance is a second limit. R ratio 10:1 at 40 dB SNR')
a('   fails the fit-quality gate (11.4 percent and 31.1 percent RWP).')
a('3. Low SNR is a third limit. 30 dB SNR fails the gate (36.7 percent and 17.1 percent RWP).')
a('4. The n=0.99 eligibility boundary behaves as specified no reduction is')
a('   triggered at the boundary itself.')
a('5. Arc order does not affect results when the observation data is held fixed.')
a('   Physical arc identity is resolved by global (not greedy) matching; at low')
a('   tau ratio (2 and 1.5) the matching is ambiguous and this is reported')
a('   explicitly rather than resolved by array slot.')
a('')

a('## 7. Scope statement')
a('')
a('Groups A/B/C/D study a ZARC-ZARC spectrum. These 69 records do **not**')
a('establish topology discrimination for RC+ZARC, ZARC+RC or RC+RC. No')
a('production fitting code, eligibility criterion or hard gate was modified by')
a('this stage; the only code changes are in the validation harness.')
a('')
a('The E-group, strictly, verifies **fit invariance under a parameter-slot')
a('swap on identical observed data**: the same observation array is fitted')
a('with the arc slots initialized in swapped order, and the recovered fit is')
a('compared by physical arc identity. It does **not** exercise a model API that')
a('accepts an independent list of arcs and exchanges their input order; the')
a('swap here is implemented as a `(R,Q,n)` triple permutation in the starting')
a('vector and the fitted-arc relabelling, not as a change to the model input')
a('contract. General order-invariance of such an API is out of scope for this')
a('stage.')
a('')

out = os.path.join(HERE, 'STAGE_B323_SCAN_REPORT.md')
with open(out, 'w', encoding='utf-8') as f:
    f.write('\n'.join(L))
print('written:', out)
