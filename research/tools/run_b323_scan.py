# -*- coding: utf-8 -*-
"""
B-3.2.3: Execute 69-test identifiability scan from B323_test_matrix.json
"""
import sys, json, time, hashlib, numpy as np
sys.path.insert(0, r'D:\bmdrt_fit\panel')
import fit_engine as fe
from register_mixed_models import _register_mixed_vk

_register_mixed_vk(fe.MODELS, K=2)

def mz_arc(w, R, Q, n):
    return R / (1 + R * Q * (1j*w)**n)

def synthesize(f_hz, Rs, arcs):
    w = 2*np.pi*f_hz
    z = np.full_like(w, Rs, dtype=complex)
    for a in arcs:
        z += mz_arc(w, a['R'], a['Q'], a['n'])
    return z

def add_noise(z, snr_db, seed):
    rng = np.random.default_rng(seed)
    p = np.mean(np.abs(z)**2)
    sigma = np.sqrt(p / (2 * 10**(snr_db/10)))
    noise = sigma * (rng.standard_normal(len(z)) + 1j * rng.standard_normal(len(z)))
    return z + noise

def compute_rwp(z_true, z_fit):
    rd = np.abs(z_true - z_fit) / np.maximum(np.abs(z_true), 1e-10)
    return float(np.sqrt(np.mean(rd**2)) * 100)

def param_error(truth_vals, fit_vals, keys):
    errs = {}
    for k in keys:
        t, f = truth_vals.get(k, 0), fit_vals.get(k, 0)
        errs[k] = abs(f-t)/abs(t)*100 if abs(t) > 1e-15 else (0.0 if abs(f) < 1e-15 else 999.0)
    return errs

def run_one(entry):
    """Run a single test from the matrix"""
    tid = entry['test_id']
    Rs = entry['Rs']
    arc0, arc1 = entry['arc0'], entry['arc1']
    model = entry.get('model', 'V-K2-ZARC')
    snr = entry['snr_db']
    freq = entry['freq_range']
    seed = entry['seed']
    
    # Frequency array
    if freq == 'mid':
        f_hz = np.logspace(-1, 5, 80)
    else:
        f_hz = np.logspace(-2, 6, 120)
    omega = 2 * np.pi * f_hz
    
    # Synthesize
    z_clean = synthesize(f_hz, Rs, [arc0, arc1])
    z_noisy = add_noise(z_clean, snr, seed)
    
    # Noise hash for verification
    noise_hash = hashlib.md5(z_noisy.tobytes()).hexdigest()[:12]
    
    # Fit
    t0 = time.time()
    fit = fe.fit_one(omega, z_noisy, model, n_starts=10, seed=seed)
    elapsed = time.time() - t0
    
    if fit is None:
        return {'test_id': tid, 'status': 'FAIL', 'reason': 'fit_None', 'elapsed': elapsed, 'noise_hash': noise_hash}
    
    params = fit.get('params', {})
    rss = fit.get('rss_w')
    bic = fit.get('bic')
    
    converged = False
    if 'opt' in fit and isinstance(fit['opt'], dict):
        converged = bool(fit['opt'].get('converged', False))
    if not converged and 'params' in fit:
        converged = not bool(fit['params'].get('unconverged', True))
    
    # RWP
    pnames = fe.MODELS[model]['param_names']
    z_fit = fe.MODELS[model]['z'](omega, np.array([params.get(k, 0) for k in pnames]))
    rwp = compute_rwp(z_clean, z_fit)
    
    # Parameter recovery
    pkeys = ['R', 'Q', 'n'] if 'ZARC' in model and 'RC' not in model else ['R', 'C']
    truth_p = {'R': [arc0['R'], arc1['R']], 'Q': [arc0.get('Q',0), arc1.get('Q',0)], 'n': [arc0.get('n',0), arc1.get('n',0)]}
    
    # Extract fitted arc params (handle both ZARC and mixed models)
    if model == 'V-K2-ZARC':
        fit_p = {'R': [params.get('R1',0), params.get('R2',0)],
                 'Q': [params.get('Q1',0), params.get('Q2',0)],
                 'n': [params.get('n1',0), params.get('n2',0)]}
    elif model == 'V-K2-RC-ZARC':
        fit_p = {'R': [params.get('R1',0), params.get('R2',0)],
                 'C': [params.get('C1',0)],
                 'Q': [params.get('Q2',0)],
                 'n': [params.get('n2',0)]}
    elif model == 'V-K2-ZARC-RC':
        fit_p = {'R': [params.get('R1',0), params.get('R2',0)],
                 'Q': [params.get('Q1',0)],
                 'n': [params.get('n1',0)],
                 'C': [params.get('C2',0)]}
    else:
        fit_p = {}
    
    # Compute errors per arc (for ZARC models)
    arc_errors = []
    if model == 'V-K2-ZARC' and fit_p:
        for i in range(2):
            e = param_error(
                {'R': truth_p['R'][i], 'Q': truth_p['Q'][i], 'n': truth_p['n'][i]},
                {'R': fit_p['R'][i], 'Q': fit_p['Q'][i], 'n': fit_p['n'][i]},
                ['R', 'Q', 'n']
            )
            arc_errors.append(e)
    
    status = 'PASS' if (converged and rwp < 10) else 'FAIL'
    
    return {
        'test_id': tid,
        'scan': entry['scan'],
        'status': status,
        'converged': converged,
        'rwp_percent': rwp,
        'rss': rss,
        'bic': bic,
        'noise_hash': noise_hash,
        'elapsed_sec': round(elapsed, 2),
        'fitted_params': {k: float(v) for k, v in params.items() if isinstance(v, (int, float, np.floating))},
        'arc_errors': arc_errors,
        'is_challenge': entry.get('is_challenge', False),
        'tau_ratio_target': entry.get('tau_ratio_target'),
        'tau_ratio_actual': entry.get('tau_ratio_actual'),
        'snr_db': snr,
        'freq_range': freq,
        'seed': seed,
    }

def main():
    print("=" * 70)
    print("B-3.2.3: Identifiability Scan (69 tests)")
    print("=" * 70)
    
    # Load matrix
    with open(r'D:\bmdrt_fit\panel\B323_test_matrix.json') as f:
        matrix = json.load(f)
    
    print(f"Loaded {len(matrix)} test entries")
    
    results = []
    t_start = time.time()
    
    for i, entry in enumerate(matrix):
        r = run_one(entry)
        results.append(r)
        
        icon = '✅' if r['status'] == 'PASS' else '❌'
        challenge = ' [CHALLENGE]' if r.get('is_challenge') else ''
        print(f"  [{i+1}/{len(matrix)}] {icon} {r['test_id']}{challenge}: "
              f"RWP={r.get('rwp_percent','N/A'):.2f}%, conv={r.get('converged')}, "
              f"elapsed={r.get('elapsed_sec','?')}s")
    
    total_time = time.time() - t_start
    
    # Summary
    print(f"\n{'='*70}")
    print("Summary")
    print(f"{'='*70}")
    
    passed = [r for r in results if r['status'] == 'PASS']
    failed = [r for r in results if r['status'] != 'PASS']
    
    print(f"\n  Total: {len(results)}")
    print(f"  PASS:  {len(passed)} ({100*len(passed)/len(results):.1f}%)")
    print(f"  FAIL:  {len(failed)}")
    print(f"  Time:  {total_time:.1f}s")
    
    if passed:
        rwps = [r['rwp_percent'] for r in passed]
        print(f"\n  RWP: mean={np.mean(rwps):.2f}%, max={np.max(rwps):.2f}%")
    
    # By scan group
    from collections import defaultdict
    by_scan = defaultdict(list)
    for r in results:
        by_scan[r['scan']].append(r)
    
    print(f"\n  By scan group:")
    for scan in ['A', 'B', 'C', 'D', 'E']:
        grp = by_scan.get(scan, [])
        if grp:
            g_pass = sum(1 for r in grp if r['status'] == 'PASS')
            g_rwp = [r['rwp_percent'] for r in grp if r['status'] == 'PASS']
            avg_rwp = np.mean(g_rwp) if g_rwp else 0
            print(f"    {scan}: {g_pass}/{len(grp)} PASS, avg RWP={avg_rwp:.2f}%")
    
    # Challenge cases
    challenges = [r for r in results if r.get('is_challenge')]
    if challenges:
        ch_pass = sum(1 for r in challenges if r['status'] == 'PASS')
        print(f"\n  Challenge cases: {ch_pass}/{len(challenges)} PASS")
        for r in challenges:
            icon = '✅' if r['status'] == 'PASS' else '❌'
            print(f"    {icon} {r['test_id']}: RWP={r.get('rwp_percent','N/A'):.2f}%")
    
    # Save results
    def serialize(obj):
        if isinstance(obj, np.ndarray): return obj.tolist()
        if isinstance(obj, (np.integer, np.floating)): return float(obj)
        if isinstance(obj, dict): return {k: serialize(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)): return [serialize(v) for v in obj]
        return obj
    
    output = {
        'total': len(results),
        'passed': len(passed),
        'failed': len(failed),
        'pass_rate': len(passed)/len(results),
        'total_time_sec': round(total_time, 1),
        'results': results,
    }
    
    out_path = r'D:\bmdrt_fit\panel\B323_scan_results.json'
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(serialize(output), f, indent=2, ensure_ascii=False, default=str)
    
    print(f"\nResults saved to {out_path}")
    return 0

if __name__ == '__main__':
    sys.exit(main())
