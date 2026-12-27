# -*- coding: utf-8 -*-
"""
B-3.2.4 L2 end-to-end tests: real fit_spectrum -> decide chain.

Scope (frozen checklist):
  D1a  decide({}) behaviour                (C: record)
  D1b  all-non-finite BIC -> chosen=None   (F)
  D1c  NaN sort risk                        (R: record)
  D2a  fit_one exception isolation          (F: scheduling layer)
  D2b  prune/skip placeholder               (F: observe skipped entries)
  D3   all candidates fail -> chosen=None   (F)
  D4b  empty pool / NONE branch             (F)
  C5   ZARC->RC reduction writeback scope   (F: allowed writeback, check integrity)
  E1-E4 end-to-end spectra                  (C: record only, no business assertion)

Constraints:
  * No production code / threshold / criterion change.
  * Synthetic spectra MANUFACTURE test conditions; they do NOT prescribe
    outcomes. E-group only records chosen/reason/adopt/gates/ranking.
  * Not a full regression: only a handful of representative spectra.
"""
import sys, json, os, time, traceback
import numpy as np

sys.path.insert(0, r'D:\bmdrt_fit\panel')
sys.path.insert(0, r'D:\bmdrt_fit')
import fit_engine as fe
from register_mixed_models import _register_mixed_vk
_register_mixed_vk(fe.MODELS, K=2)

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = []


def rec(item, cls, name, ok, detail):
    RESULTS.append(dict(item=item, cls=cls, name=name,
                        status=('PASS' if ok else 'FAIL') if ok is not None else 'RECORD',
                        detail=detail))


def mz_arc(w, R, Q, n):
    return R / (1 + R*Q*(1j*w)**n)


def synth(f, Rs, arc0, arc1=None):
    w = 2*np.pi*f
    z = np.full_like(w, Rs, dtype=complex)
    z += mz_arc(w, arc0['R'], arc0['Q'], arc0['n'])
    if arc1 is not None:
        z += mz_arc(w, arc1['R'], arc1['Q'], arc1['n'])
    return z


def add_noise(z, snr_db, seed):
    rng = np.random.default_rng(seed)
    p = np.mean(np.abs(z)**2)
    s = np.sqrt(p/(2*10**(snr_db/10)))
    return z + s*(rng.standard_normal(len(z)) + 1j*rng.standard_normal(len(z)))


def run_fit(f, zn, models, n_starts=6):
    return fe.fit_spectrum(f, zn.real, zn.imag, models=models,
                           n_starts=n_starts, auto_L=False)


# ---------------------------------------------------------------------------
# D2a: fit_one exception isolation (monkeypatch fit_one to raise for one model)
# ---------------------------------------------------------------------------
def test_D2a_exception_isolation():
    f = np.logspace(-1, 5, 80)
    z = synth(f, 10.0, {'R': 100, 'Q': 6e-4, 'n': 0.95}, {'R': 200, 'Q': 5e-4, 'n': 0.9})
    zn = add_noise(z, 60, 9000)
    orig = fe.fit_one
    def patched(w, zz, model, **kw):
        if model == 'V-K1-ZARC':
            raise RuntimeError('injected fit failure')
        return orig(w, zz, model, **kw)
    fe.fit_one = patched
    try:
        out = fe.fit_spectrum(f, zn.real, zn.imag,
                              models=['V-K1-ZARC', 'V-K2-ZARC'], n_starts=4, auto_L=False)
    finally:
        fe.fit_one = orig
    bad = out['fits'].get('V-K1-ZARC', {})
    good = out['fits'].get('V-K2-ZARC', {})
    ok = (bad.get('bic') == float('inf') and 'error' in bad
          and good.get('bic') is not None and np.isfinite(good.get('bic')))
    rec('D2a', 'F', 'fit_one 抛异常 -> 填 inf 占位且其余候选继续', ok,
        f"bad.bic={bad.get('bic')} bad.error={str(bad.get('error'))[:40]} "
        f"good.bic={good.get('bic')} chosen={out['chosen']}")


# ---------------------------------------------------------------------------
# D2b: prune/skip placeholder (observe skipped entries if present)
# ---------------------------------------------------------------------------
def test_D2b_prune():
    f = np.logspace(-1, 5, 80)
    z = synth(f, 10.0, {'R': 100, 'Q': 6e-4, 'n': 0.95}, {'R': 200, 'Q': 5e-4, 'n': 0.9})
    zn = add_noise(z, 60, 9000)
    out = fe.fit_spectrum(f, zn.real, zn.imag,
                          models=['V-K1-ZARC', 'V-K2-ZARC', 'V-K3-ZARC', 'V-K4-ZARC'],
                          n_starts=4, auto_L=False)
    skipped = {m: d for m, d in out['fits'].items() if d.get('skipped')}
    # F assertion: at least one expected pruned candidate exists, skipped=True,
    # skip_reason non-empty, and the placeholder carries the scheduling fields
    # the caller relies on (bic/rwp_w = inf, params dict, zmodel None).
    if not skipped:
        rec('D2b', 'F', '剪枝/前瞻跳过 -> skipped 占位', False,
            f"no skipped entries (env may not trigger prune); fits={list(out['fits'])}")
    else:
        detail_ok = True
        for m, d in skipped.items():
            if not (d.get('skipped') is True
                    and isinstance(d.get('skip_reason'), str)
                    and d.get('skip_reason').strip()
                    and d.get('bic') == float('inf')
                    and d.get('rwp_w') == float('inf')
                    and isinstance(d.get('params'), dict)
                    and d.get('zmodel') is None):
                detail_ok = False
        ok = detail_ok and (len(skipped) >= 1)
        rec('D2b', 'F', '剪枝/前瞻跳过 -> skipped 占位（断言结构完整）', ok,
            f"skipped={ {m: d.get('skip_reason')[:30] for m, d in skipped.items()} } "
            f"n_skipped={len(skipped)} detail_ok={detail_ok}")


# ---------------------------------------------------------------------------
# D3: all candidates fail -> chosen=None
# ---------------------------------------------------------------------------
def test_D3_all_fail():
    # inject failure into all models
    f = np.logspace(-1, 5, 80)
    z = synth(f, 10.0, {'R': 100, 'Q': 6e-4, 'n': 0.95}, {'R': 200, 'Q': 5e-4, 'n': 0.9})
    zn = add_noise(z, 60, 9000)
    orig = fe.fit_one
    def patched(*a, **kw):
        raise RuntimeError('all fail')
    fe.fit_one = patched
    try:
        out = fe.fit_spectrum(f, zn.real, zn.imag,
                              models=['V-K1-ZARC', 'V-K2-ZARC'], n_starts=4, auto_L=False)
    finally:
        fe.fit_one = orig
    ok = (out['chosen'] is None)
    rec('D3', 'F', '全候选失败 -> chosen=None', ok,
        f"chosen={out['chosen']} reason={out['dec']['reason'][:70]}")


# ---------------------------------------------------------------------------
# C5: ZARC->RC reduction writeback scope
# ---------------------------------------------------------------------------
def test_C5_reduction_writeback():
    # Directly exercise the ZARC->RC hook (decide calls it, but decide's own CPE
    # hard gate removes n>0.99 ZARC candidates before the hook can fire, so the
    # hook is the right unit to test writeback). This is the ALLOWED writeback
    # path: on acceptance it writes fits[rc_target]; we check scope + baseline.
    #
    # Review fix: the previous fixture had ONLY V-K1-ZARC, so the "no unrelated
    # candidate overwritten" set was empty and its assertion was vacuously true.
    # We now add a REAL unrelated candidate (V-K2-ZARC) with its own params/bic/
    # model/zmodel and assert it is byte-for-byte unchanged after the reduction.
    #
    # Review fix 2: an `is` check only proves the OBJECT was not replaced; it
    # cannot detect in-place mutation of a NumPy array. We therefore take an
    # INDEPENDENT COPY of the zmodel array before the reduction and compare
    # contents (element-wise) afterwards, in addition to the identity check.
    from zarc_rc_reduction_integration import try_zarc_to_rc_reduction
    f = np.logspace(-1, 5, 80)
    w = 2*np.pi*f
    z = 10 + 300/(1 + 300*6e-4*(1j*w)**0.995)
    base_params = {'Rs': 10, 'R1': 300, 'Q1': 6e-4, 'n1': 0.995}
    # an unrelated 2-arc candidate that must not be touched
    unrel_params = {'Rs': 10, 'R1': 80, 'Q1': 3e-4, 'n1': 0.9,
                    'R2': 150, 'Q2': 4e-4, 'n2': 0.92}
    unrel_z = 10 + 80/(1 + 80*3e-4*(1j*w)**0.9) + 150/(1 + 150*4e-4*(1j*w)**0.92)
    fits = {
        'V-K1-ZARC': dict(model='V-K1-ZARC', params=dict(base_params),
                          rss_w=0.01, bic=-1000.0, p=None, rmse=0.5,
                          rwp_w=1.0, rwp=1.0, acf=0.1,
                          opt={'converged': True}, zmodel=z, frac_best=1.0,
                          max_corr=0.5, q_bound=False),
        'V-K2-ZARC': dict(model='V-K2-ZARC', params=dict(unrel_params),
                          rss_w=0.02, bic=-900.0, p=None, rmse=0.7,
                          rwp_w=1.5, rwp=1.5, acf=0.2,
                          opt={'converged': True}, zmodel=unrel_z, frac_best=1.0,
                          max_corr=0.4, q_bound=False),
    }
    keys_before = set(fits.keys())
    base_before = dict(fits['V-K1-ZARC']['params'])
    # snapshot unrelated candidate: params, bic, model, zmodel identity
    unrel_key = 'V-K2-ZARC'
    unrel_before = dict(
        params=dict(fits[unrel_key]['params']),
        bic=fits[unrel_key]['bic'],
        model=fits[unrel_key]['model'],
    )
    unrel_zmodel_obj = fits[unrel_key]['zmodel']
    # independent array snapshot (deep copy) so an in-place write into the
    # original array is still detectable afterwards
    unrel_zmodel_snap = np.array(unrel_zmodel_obj, copy=True)

    r = try_zarc_to_rc_reduction('V-K1-ZARC', fits, f, z)
    keys_after = set(fits.keys())
    added = sorted(keys_after - keys_before)
    base_after = dict(fits['V-K1-ZARC']['params'])
    baseline_intact = (base_before == base_after)

    # unrelated candidate must be untouched: params, bic, model,
    # zmodel object identity AND zmodel array contents vs the snapshot
    ub = fits.get(unrel_key)
    zm_after = None if ub is None else ub.get('zmodel')
    zm_identity = (zm_after is unrel_zmodel_obj)
    zm_equal = False
    zm_shape = None
    if zm_after is not None:
        try:
            a = np.asarray(zm_after)
            zm_shape = list(a.shape)
            zm_equal = bool(a.shape == unrel_zmodel_snap.shape
                            and np.array_equal(a, unrel_zmodel_snap))
        except Exception:
            zm_equal = False
    unrelated_intact = bool(
        ub is not None
        and dict(ub.get('params') or {}) == unrel_before['params']
        and ub.get('bic') == unrel_before['bic']
        and ub.get('model') == unrel_before['model']
        and zm_identity
        and zm_equal)
    unrelated_present = (unrel_key in fits)

    # negative control 1 (scalar path): the same comparison must be able to
    # report "changed". If a mutated snapshot still compared equal, the
    # assertion above would be toothless. ctrl is a shallow copy, so fits
    # itself is not touched.
    ctrl = dict(fits[unrel_key])
    ctrl['bic'] = (ctrl.get('bic') or 0.0) + 1.0
    ctrl_detects = not (dict(ctrl.get('params') or {}) == unrel_before['params']
                        and ctrl.get('bic') == unrel_before['bic'])

    # negative control 2 (array path): prove the content comparison can detect
    # an in-place write. We perturb a COPY of the snapshot, never the snapshot
    # itself and never fits.
    snap_ctrl = unrel_zmodel_snap.copy()
    snap_ctrl.flat[0] = snap_ctrl.flat[0] + 1.0
    ctrl_array_detects = not bool(np.array_equal(snap_ctrl, unrel_zmodel_snap))

    # F assertions on the accepted RC target
    accepted_ok = (r is not None and r.get('accepted') is True)
    target_ok = (r is not None and r.get('target_model') == 'V-K1-RC')
    added_ok = (added == ['V-K1-RC'])

    # added V-K1-RC must match the RC model param contract and be all-finite
    added_valid = True
    added_detail = {}
    for m in added:
        d = fits[m]
        p = d.get('params') or {}
        expected = set(fe.MODELS.get(m, {}).get('param_names') or [])
        got = set(k for k in p if isinstance(p[k], (int, float, np.floating)))
        keys_match = expected.issubset(got)
        vals_finite = all(np.isfinite(float(p[k])) for k in got)
        bic_finite = (d.get('bic') is not None and np.isfinite(d.get('bic', np.nan)))
        model_ok = (d.get('model') == m)
        added_detail[m] = dict(keys_match=bool(keys_match), vals_finite=bool(vals_finite),
                               bic_finite=bool(bic_finite), model_ok=bool(model_ok),
                               params=sorted(got))
        if not (keys_match and vals_finite and bic_finite and model_ok):
            added_valid = False

    ok = (accepted_ok and target_ok and added_ok and added_valid
          and baseline_intact and unrelated_present and unrelated_intact
          and ctrl_detects and ctrl_array_detects)
    rec('C5', 'F', 'ZARC→RC 降维写回范围（accepted/target/新增键/参数键与有限性/'
                   'baseline/真实无关候选 params+bic+model+zmodel 对象身份与数组内容+双负对照）', ok,
        f"accepted={None if r is None else r.get('accepted')} "
        f"target={None if r is None else r.get('target_model')} "
        f"added={added} baseline_intact={baseline_intact} "
        f"unrelated_present={unrelated_present} unrelated_intact={unrelated_intact} "
        f"zm_identity={zm_identity} zm_equal={zm_equal} zm_shape={zm_shape} "
        f"ctrl_detects={ctrl_detects} ctrl_array_detects={ctrl_array_detects} "
        f"added_valid={added_valid} added_detail={added_detail}")


# ---------------------------------------------------------------------------
# E1-E4: end-to-end, record only
# ---------------------------------------------------------------------------
def e_record(item, label, out, f, zn):
    fits = out['fits']
    dec = out['dec']
    # full state snapshot: per-candidate bic/rwp/params/zmodel + gates
    snap = {}
    for m, d in fits.items():
        params = d.get('params') or {}
        pnum = {k: float(v) for k, v in params.items()
                if isinstance(v, (int, float, np.floating))}
        zm = d.get('zmodel')
        zstat = None
        if zm is not None:
            try:
                zarr = np.asarray(zm)
                zstat = dict(n=int(zarr.size),
                             finite=bool(np.isfinite(zarr).all()),
                             abs_min=(float(np.min(np.abs(zarr))) if zarr.size else None),
                             abs_max=(float(np.max(np.abs(zarr))) if zarr.size else None))
            except Exception:
                zstat = dict(n=None, finite=False)
        snap[m] = dict(
            bic=(None if d.get('bic') is None else
                 (float(d['bic']) if np.isfinite(d.get('bic', np.nan)) else 'nonfinite')),
            rwp_w=(None if d.get('rwp_w') is None else float(d['rwp_w'])),
            params=pnum,
            zmodel=zstat,
            skipped=bool(d.get('skipped')),
            skip_reason=d.get('skip_reason'),
        )
    # gates: hard/warn per candidate (this is what the report claims to record)
    gates = {}
    for m, g in (dec.get('gates') or {}).items():
        if isinstance(g, dict):
            gates[m] = dict(hard=g.get('hard'), warn=g.get('warn'))
    ranking = [(r['model'], r['verdict']) for r in dec.get('ranking', [])]
    detail = dict(
        chosen=out['chosen'],
        reason=dec.get('reason', '')[:300],
        adopt=dec.get('adopt'),
        ranking=ranking,
        gates=gates,
        fits=snap,
        n_points=len(f),
        baseline=dict(Rs_hf=out.get('Rs_hf'), Rpol=out.get('Rpol'),
                      f_peak=out.get('f_peak')),
    )
    rec(item, 'C', label, None, json.dumps(detail, ensure_ascii=False))


def test_E1():
    f = np.logspace(-1, 5, 80)
    z = synth(f, 10.0, {'R': 100, 'Q': 9.87e-5, 'n': 0.95}, {'R': 200, 'Q': 5e-4, 'n': 0.9})
    zn = add_noise(z, 60, 9000)
    out = run_fit(f, zn, ['V-K1-ZARC', 'V-K2-ZARC', 'V-K3-ZARC'])
    e_record('E1', '干净双弧 τ≈10, 60dB', out, f, zn)


def test_E2():
    f = np.logspace(-1, 5, 80)
    z = synth(f, 10.0, {'R': 100, 'Q': 5.99e-4, 'n': 0.95}, {'R': 200, 'Q': 5e-4, 'n': 0.9})
    zn = add_noise(z, 60, 25000)
    out = run_fit(f, zn, ['V-K1-ZARC', 'V-K2-ZARC'])
    e_record('E2', '低 τ 比 1.5 双弧, 60dB', out, f, zn)


def test_E3():
    f = np.logspace(-1, 5, 80)
    z = synth(f, 10.0, {'R': 300, 'Q': 6e-4, 'n': 0.95})   # single arc
    zn = add_noise(z, 60, 3333)
    out = run_fit(f, zn, ['V-K1-ZARC', 'V-K2-ZARC'])
    e_record('E3', '单弧谱喂 K1+K2 池, 60dB', out, f, zn)


def test_E4():
    f = np.logspace(-1, 5, 80)
    z = synth(f, 10.0, {'R': 100, 'Q': 1e-4, 'n': 0.95}, {'R': 200, 'Q': 5e-4, 'n': 0.9})
    zn = add_noise(z, 30, 51000)
    out = run_fit(f, zn, ['V-K1-ZARC', 'V-K2-ZARC'])
    e_record('E4', '30dB 高噪双弧', out, f, zn)


# ---------------------------------------------------------------------------
# D4b: server-layer empty-pool / NONE branch through the real _adopt_of,
#      fed from a real fit_spectrum result (call-chain, not unit).
# ---------------------------------------------------------------------------
def test_D4b_server_empty_pool():
    # Run a real fit to get a genuine rec, then verify server._adopt_of on it
    # and on its NONE/empty variants. This is the call-chain counterpart to
    # D4a (which uses bare fixtures). If D4a and D4b were duplicates, the
    # checklist would merge them; here D4b additionally checks the real rec.
    import server
    f = np.logspace(-1, 5, 80)
    z = synth(f, 10.0, {'R': 100, 'Q': 9.87e-5, 'n': 0.95}, {'R': 200, 'Q': 5e-4, 'n': 0.9})
    zn = add_noise(z, 60, 9000)
    out = run_fit(f, zn, ['V-K1-ZARC', 'V-K2-ZARC'])
    fits = out['fits']
    # build a rec shaped like the server stores it
    rec = dict(chosen=out['chosen'], winner=out['dec'].get('winner'),
               f=list(f), z=list(zn.real), zi=list(zn.imag),
               fits=[dict(model=m, rwp_w=d.get('rwp_w'), params=d.get('params'),
                          band=d.get('band')) for m, d in fits.items()],
               zfits={})
    r_real = server._adopt_of(rec)                       # real rec
    r_none = server._adopt_of(dict(rec, chosen='NONE'))  # NONE branch
    r_empty = server._adopt_of(dict(rec, fits=[]))       # empty pool
    ok = (r_none is None and r_empty is None)
    rec_ok = dict(item='D4b', cls='F',
                  name='server._adopt_of 真实 rec / NONE / 空池（调用链）',
                  status=('PASS' if ok else 'FAIL'),
                  detail=f"real_rec_adopt={r_real} NONE={r_none} empty_pool={r_empty} "
                         f"chosen={out['chosen']}")
    RESULTS.append(rec_ok)


# ---------------------------------------------------------------------------
def main():
    tests = [test_D2a_exception_isolation, test_D2b_prune, test_D3_all_fail,
             test_C5_reduction_writeback, test_D4b_server_empty_pool,
             test_E1, test_E2, test_E3, test_E4]
    print('=' * 78)
    print('B-3.2.4 L2 end-to-end tests (real fit_spectrum -> decide)')
    print('=' * 78)
    for t in tests:
        t0 = time.time()
        try:
            t()
        except Exception as e:
            rec(t.__name__, 'F', t.__name__ + ' 异常', False,
                f"{type(e).__name__}: {e}\n{traceback.format_exc()[-300:]}")
        print(f"  {t.__name__}: {time.time()-t0:.1f}s")
    print()
    for r in RESULTS:
        print(f"{r['item']:<4}{r['cls']:<3}{r['status']:<7}{r['name']}")
        if r['status'] in ('FAIL',):
            print('     ', r['detail'])
    f_fail = [r for r in RESULTS if r['cls'] == 'F' and r['status'] == 'FAIL']
    print('\nF-class failures:', len(f_fail))
    dest = os.path.join(HERE, 'B324_L2_e2e_results.json')
    json.dump(RESULTS, open(dest, 'w', encoding='utf-8'), indent=2, ensure_ascii=False)
    print('saved:', dest)
    return 0


if __name__ == '__main__':
    sys.exit(main())
