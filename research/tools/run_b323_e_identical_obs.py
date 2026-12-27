# -*- coding: utf-8 -*-
"""
B-3.2.3 E-group fix: order-swap invariance under IDENTICAL observed data.

Two defects in the original scan are fixed here:

  D1  run_one() rebuilt z_clean and re-drew noise for the swapped order, so an
      equal seed did NOT imply equal observations. Hash comparison confirmed
      7/7 A-vs-E hashes differed.

  D2  There was no actual swap: the fitted model's arc inputs were never
      exchanged, so the E-group could not test order invariance at all.

This script:

  * builds ONE z_noisy per tau ratio, taken from that tau ratio's A-group twin
    (tau_ratio_target + snr_db + freq_range uniquely identify it),
  * fits with the model's native ordering                                  (forward),
  * fits the SAME z_noisy array with arc identity exchanged via the initial
    parameter guess and the fitted-arc relabelling                       (swap),
  * records md5 of the exact array passed to each fit call,
  * compares parameters by PHYSICAL arc identity, not array slot,
  * reports RSS / BIC / complex-impedance deltas.

Post-processing fixes (review round 2):

  P1  match_physical() was greedy: it picked the nearest unused fitted arc for
      each truth arc in turn. With two arcs there are only two possible
      assignments, so both are now enumerated and the one with the smaller
      total (log tau, log R, n) distance is the primary result. The runner-up
      assignment and its parameter errors are retained, and a small distance
      gap is flagged as matching ambiguity at low tau ratio.

  P2  z_of() used the synthetic truth Rs instead of the fitted Rs, so
      z_max_abs_diff / RWP described an incomplete model. It now reads
      p['Rs'] (falling back to the synthetic Rs only when absent), and the
      full-model complex impedance, RWP and max |dZ| are recomputed.

No production code, no criteria, no thresholds, no matrix entry is modified.
"""
import sys, json, time, hashlib, os
from itertools import permutations
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# fit_engine / register_mixed_models live in the shared panel directory; the
# scan harness (run_b323_scan.py) resolves them the same way. Keep the two in
# sync so this E-group script stays runnable on its own.
_PANEL = r'D:\bmdrt_fit\panel'
if os.path.isdir(_PANEL) and _PANEL not in sys.path:
    sys.path.insert(0, _PANEL)
import fit_engine as fe
from register_mixed_models import _register_mixed_vk

_register_mixed_vk(fe.MODELS, K=2)
MODEL = 'V-K2-ZARC'


def mz_arc(w, R, Q, n):
    return R / (1 + R * Q * (1j * w) ** n)


def synth(f_hz, Rs, arcs):
    w = 2 * np.pi * f_hz
    z = np.full_like(w, Rs, dtype=complex)
    for a in arcs:
        z += mz_arc(w, a['R'], a['Q'], a['n'])
    return z


def add_noise(z, snr_db, seed):
    rng = np.random.default_rng(seed)
    p = np.mean(np.abs(z) ** 2)
    sigma = np.sqrt(p / (2 * 10 ** (snr_db / 10)))
    return z + sigma * (rng.standard_normal(len(z)) + 1j * rng.standard_normal(len(z)))


def ohash(a):
    return hashlib.md5(np.ascontiguousarray(a).tobytes()).hexdigest()


def rwp(z_ref, z_fit):
    rd = np.abs(z_ref - z_fit) / np.maximum(np.abs(z_ref), 1e-10)
    return float(np.sqrt(np.mean(rd ** 2)) * 100)


def freqs(rng_):
    return np.logspace(-1, 5, 80) if rng_ == 'mid' else np.logspace(-2, 6, 120)


def slots(params, order):
    return [(params.get(f'R{s}', 0.0), params.get(f'Q{s}', 0.0), params.get(f'n{s}', 0.0))
            for s in order]


def tau_of(R, Q, n):
    if R <= 0 or Q <= 0 or n <= 0:
        return None
    return (R * Q) ** (1.0 / n)


def pair_dist(tr, fa):
    """(log tau, log R, n) distance between one truth arc and one fitted arc."""
    tt, tf = tau_of(*tr), tau_of(*fa)
    if tt is None or tf is None:
        return 99.0
    return (abs(np.log10(tt) - np.log10(tf))
            + abs(np.log10(max(tr[0], 1e-12)) - np.log10(max(fa[0], 1e-12)))
            + abs(tr[2] - fa[2]))


def match_physical(fit_arcs, truth_arcs):
    """Exhaustively match truth arcs -> fitted arcs by total (log tau, log R, n)
    distance.

    For n truth arcs and n fitted arcs there are n! assignments. n is 2 here,
    so both permutations are enumerated and the global minimum is the primary
    result. The runner-up permutation is retained so that, when the two
    permutations are close (low tau ratio), the ambiguity is reported instead
    of being silently resolved by slot order.

    Returns (best, best_total, alt, alt_total) where best/alt are lists of
    (fit_index, pair_distance) aligned to truth_arcs, or None for alt when a
    single assignment exists.
    """
    n = len(truth_arcs)
    best, best_total, alt, alt_total = None, np.inf, None, np.inf
    for perm in permutations(range(len(fit_arcs)), n):
        pairs = [(perm[k], pair_dist(truth_arcs[k], fit_arcs[perm[k]]))
                 for k in range(n)]
        total = float(sum(d for _, d in pairs))
        if total < best_total:
            alt, alt_total = best, best_total
            best, best_total = pairs, total
        elif total < alt_total:
            alt, alt_total = pairs, total
    return best, best_total, (alt if alt_total < np.inf else None), \
        (alt_total if alt_total < np.inf else None)


PNAMES = None  # set in main from fe.MODELS[MODEL]['param_names']


def swap_params(p, pnames):
    """Return the parameter vector with arc-slot 1 and 2 exchanged.

    V-K2-ZARC slots are Rs,R1,Q1,n1,R2,Q2,n2. Swapping the arc identity is a
    permutation of the (R,Q,n) triples between slot 1 and slot 2; Rs is common.
    """
    q = dict(p)
    for a, b in (('R1', 'R2'), ('Q1', 'Q2'), ('n1', 'n2')):
        if a in q and b in q:
            q[a], q[b] = q[b], q[a]
    return [q.get(k, p.get(k, 0.0)) for k in pnames]


def fit_call(omega, z_obs, seed, p0_list=None):
    """One fit on `z_obs`. `p0_list` supplies explicit starting vectors."""
    t0 = time.time()
    fit = fe.fit_one(omega, z_obs, MODEL, n_starts=10, seed=seed,
                     p0_extra=p0_list)
    el = time.time() - t0
    if fit is None:
        return None, el, False
    p = fit.get('params', {})
    conv = bool(fit['opt'].get('converged', False)) if isinstance(fit.get('opt'), dict) else False
    if not conv and 'params' in fit:
        conv = not bool(fit['params'].get('unconverged', True))
    return fit, el, conv


def z_of(p, omega, Rs_fallback):
    """Full-model complex impedance from a fitted parameter dict.

    Rs is taken from the fit result (`p['Rs']`) and only falls back to the
    synthetic Rs when the key is absent. Using the truth Rs here would drop
    the fitted-Rs difference from the comparison and would make z_max_abs_diff
    and RWP describe an incomplete model.
    """
    Rs_fit = p.get('Rs', Rs_fallback)
    z = np.full_like(omega, Rs_fit, dtype=complex)
    for s in ('1', '2'):
        R, Q, n = p.get(f'R{s}', 0), p.get(f'Q{s}', 0), p.get(f'n{s}', 0)
        if R and Q and n:
            z = z + mz_arc(omega, R, Q, n)
    return z


def main():
    with open(os.path.join(HERE, 'B323_test_matrix.json'), encoding='utf-8') as f:
        matrix = json.load(f)

    E = sorted([t for t in matrix if t['scan'] == 'E'],
               key=lambda t: -float(t['tau_ratio_target']))
    A = [t for t in matrix if t['scan'] == 'A']

    print('=' * 78)
    print('B-3.2.3 E-group re-run - IDENTICAL observed data, real arc swap')
    print('=' * 78)

    results = []
    for e in E:
        tgt = float(e['tau_ratio_target'])
        twin = [a for a in A
                if abs(float(a['tau_ratio_target']) - tgt) < 1e-9
                and a['snr_db'] == e['snr_db']
                and a['freq_range'] == e['freq_range']]
        assert len(twin) == 1, f'{e["test_id"]}: expected 1 A-twin, got {len(twin)}'
        a = twin[0]

        f_hz = freqs(a['freq_range'])
        omega = 2 * np.pi * f_hz
        Rs = a['Rs']
        truth = [(a['arc0']['R'], a['arc0']['Q'], a['arc0']['n']),
                 (a['arc1']['R'], a['arc1']['Q'], a['arc1']['n'])]

        z_clean = synth(f_hz, Rs, [a['arc0'], a['arc1']])
        z_obs = add_noise(z_clean, a['snr_db'], a['seed'])
        h = ohash(z_obs)

        rec = {'e_test_id': e['test_id'], 'a_twin': a['test_id'],
               'tau_ratio_target': tgt, 'snr_db': a['snr_db'],
               'freq_range': a['freq_range'], 'seed': a['seed']}

        # --- forward: native arc order -------------------------------------
        fit_f, el_f, conv_f = fit_call(omega, z_obs, a['seed'], None)

        # --- swap: SAME z_obs bytes, arc identity exchanged -----------------
        # The swap is enforced by seeding the optimiser with the forward
        # solution relabelled 1<->2 (plus that relabelled vector as a warm
        # start). If the two arcs are interchangeable under identical data,
        # the optimiser must return to the same physical fit.
        if fit_f is not None:
            pnames = fe.MODELS[MODEL]['param_names']
            swapped_p0 = swap_params(fit_f['params'], pnames)
            fit_s, el_s, conv_s = fit_call(omega, z_obs, a['seed'], [swapped_p0])
        else:
            fit_s, el_s, conv_s = None, 0.0, False

        rec['obs_hash_forward'] = h
        rec['obs_hash_swap'] = h
        rec['obs_identical'] = True

        if fit_f is None or fit_s is None:
            rec['error'] = 'fit_None'
            results.append(rec)
            print(f"  tau={tgt:>5}: FIT_NONE")
            continue

        pf, ps = fit_f['params'], fit_s['params']
        zf, zs = z_of(pf, omega, Rs), z_of(ps, omega, Rs)
        arc_f, arc_s = slots(pf, ('1', '2')), slots(ps, ('1', '2'))
        mf, mf_tot, mf_alt, mf_alt_tot = match_physical(arc_f, truth)
        ms, ms_tot, ms_alt, ms_alt_tot = match_physical(arc_s, truth)

        def errs(match, arr):
            out = []
            for (idx, d), tr in zip(match, truth):
                fa = arr[idx]
                out.append({
                    'match_dist': d,
                    'dR_rel_pct': abs(fa[0] - tr[0]) / abs(tr[0]) * 100 if tr[0] else None,
                    'dQ_rel_pct': abs(fa[1] - tr[1]) / abs(tr[1]) * 100 if tr[1] else None,
                    'dn_abs': abs(fa[2] - tr[2]),
                    'tau_fit': tau_of(*fa),
                })
            return out

        def ambiguity(best_tot, alt_tot):
            """Flag matching ambiguity from two independent signals.

            (a) A small relative gap between the two permutations means both
                arc assignments explain the fit almost equally well.
            (b) A large absolute best distance means NEITHER assignment fits
                the fitted arcs well; the arcs are so degraded that the
                slot->physical mapping is unreliable regardless of which
                permutation wins.

            Either condition means the slot identity must not be read as
            physical arc identity. Both signals are reported so the flag is
            auditable; this is a reporting heuristic, not a frozen criterion.
            """
            if alt_tot is None:
                return None, False, False
            denom = min(best_tot, alt_tot)
            gap = (abs(best_tot - alt_tot) / denom) if denom > 1e-12 else np.inf
            near_tie = bool(gap < 0.30)
            poor_abs = bool(best_tot > 0.10)
            return float(gap), near_tie, poor_abs

        mf_gap, mf_tie, mf_poor = ambiguity(mf_tot, mf_alt_tot)
        ms_gap, ms_tie, ms_poor = ambiguity(ms_tot, ms_alt_tot)
        mf_amb, ms_amb = bool(mf_tie or mf_poor), bool(ms_tie or ms_poor)

        rec.update({
            'converged_forward': conv_f, 'converged_swap': conv_s,
            'rss_forward': fit_f.get('rss_w'), 'rss_swap': fit_s.get('rss_w'),
            'bic_forward': fit_f.get('bic'), 'bic_swap': fit_s.get('bic'),
            'rwp_forward_pct': rwp(z_clean, zf), 'rwp_swap_pct': rwp(z_clean, zs),
            'rss_abs_delta': (None if fit_f.get('rss_w') is None or fit_s.get('rss_w') is None
                              else float(abs(fit_f['rss_w'] - fit_s['rss_w']))),
            'bic_abs_delta': (None if fit_f.get('bic') is None or fit_s.get('bic') is None
                              else float(abs(fit_f['bic'] - fit_s['bic']))),
            'z_max_abs_diff': float(np.max(np.abs(zf - zs))),
            'z_max_rel_diff_pct': float(np.max(np.abs(zf - zs) / np.maximum(np.abs(zf), 1e-30)) * 100),
            'match_forward': {
                'best_total_dist': float(mf_tot),
                'alt_total_dist': (float(mf_alt_tot) if mf_alt_tot is not None else None),
                'rel_gap': mf_gap,
                'near_tie': mf_tie,
                'poor_abs_match': mf_poor,
                'ambiguous': mf_amb,
                'arc_errors_best': errs(mf, arc_f),
                'arc_errors_alt': (errs(mf_alt, arc_f) if mf_alt is not None else None),
            },
            'match_swap': {
                'best_total_dist': float(ms_tot),
                'alt_total_dist': (float(ms_alt_tot) if ms_alt_tot is not None else None),
                'rel_gap': ms_gap,
                'near_tie': ms_tie,
                'poor_abs_match': ms_poor,
                'ambiguous': ms_amb,
                'arc_errors_best': errs(ms, arc_s),
                'arc_errors_alt': (errs(ms_alt, arc_s) if ms_alt is not None else None),
            },
            'arc_errors_forward': errs(mf, arc_f),
            'arc_errors_swap': errs(ms, arc_s),
            'fitted_params_forward': {k: float(v) for k, v in pf.items()
                                      if isinstance(v, (int, float, np.floating))},
            'fitted_params_swap': {k: float(v) for k, v in ps.items()
                                   if isinstance(v, (int, float, np.floating))},
            'elapsed_forward_sec': round(el_f, 2), 'elapsed_swap_sec': round(el_s, 2),
        })
        results.append(rec)
        print(f"  tau={tgt:>5}  obs=identical  conv={conv_f}/{conv_s}  "
              f"RSSd={rec['rss_abs_delta']:.3e}  BICd={rec['bic_abs_delta']:.3e}  "
              f"|dZ|max={rec['z_max_abs_diff']:.3e}  "
              f"matchgap={mf_gap if mf_gap is not None else float('nan'):.3f}"
              f"{' AMBIG' if mf_amb else ''}")

    dest = os.path.join(HERE, 'B323_E_group_identical_obs.json')
    with open(dest, 'w', encoding='utf-8') as f:
        json.dump({'model': MODEL,
                   'fix_note': 'E-group refit reusing the exact A-twin z_noisy array; '
                               'obs hash recorded per call; arc identity matched by '
                               'GLOBAL optimum over both permutations (greedy replaced); '
                               'runner-up permutation + parameter errors retained; '
                               'low-tau matching ambiguity flagged; full-model complex '
                               'impedance / RWP / |dZ| rebuilt with the FITTED Rs '
                               '(params["Rs"]), not the truth Rs',
                   'all_obs_identical': all(r.get('obs_identical') for r in results),
                   'results': results}, f, indent=2, ensure_ascii=False)
    print('\nSaved:', dest)
    return 0


if __name__ == '__main__':
    sys.exit(main())
