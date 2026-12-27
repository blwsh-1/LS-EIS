# -*- coding: utf-8 -*-
"""
B-3.2.4 L1 unit-level tests for the frozen decision layer.

Targets: decide() / adopt_gate() / _fallback_for() / _adopt_of()

Design constraints (from review):
  * No production code, threshold, criterion or default is modified.
  * Tests are fixtures over hand-built `fits` dicts; they do NOT trigger the
    ZARC->RC refit hook inside decide(). That hook only fires when the chosen
    model is V-K*-ZARC with n>0.99; every ZARC fixture here keeps n<0.99, and
    the hard-gate fixtures use M3_arc_W (non V-K prefix -> Phase 0 returns None).
  * Results are labelled F (frozen, must match current behaviour), C
    (characteristic, record only), R (risk, report only), U (undefined).
  * A failing F item is recorded as an acceptance failure; it is NOT fixed.

Output: prints a table and writes B324_L1_unit_results.json.
"""
import sys, json, os, traceback
import numpy as np

sys.path.insert(0, r'D:\bmdrt_fit\panel')
sys.path.insert(0, r'D:\bmdrt_fit')
import fit_engine as fe

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# fixture helpers
# ---------------------------------------------------------------------------
def mk_fit(model, bic, rmse, params, rwp_w=1.0, **kw):
    """Build a complete `fits[model]` entry with sane defaults."""
    d = dict(model=model, bic=float(bic), rmse=float(rmse), params=dict(params),
             rwp_w=float(rwp_w), rwp=float(rwp_w), acf=0.1, p=None,
             opt={'converged': True}, zmodel=None, frac_best=1.0,
             max_corr=0.5, q_bound=False, rs_at_lo=False, arc_at_lo=[],
             rel_se={}, cond_number=100.0, ci_outside=[], corr_top=None,
             band=None)
    d.update(kw)
    return d


def z_of(f):
    w = 2 * np.pi * f
    return 10.0 + 100.0 / (1 + 1j*w*100.0*6e-4) + 200.0 / (1 + 1j*w*200.0*5e-4)


def f_grid(kind='mid'):
    return np.logspace(-1, 5, 80) if kind == 'mid' else np.logspace(-2, 6, 120)


RESULTS = []


def record(item, cls, name, ok, detail):
    """cls in F/C/R/U. For C/R/U ok is None (not a pass/fail)."""
    RESULTS.append(dict(item=item, cls=cls, name=name,
                        status=('PASS' if ok else 'FAIL') if ok is not None else 'RECORD',
                        detail=detail))


def hard_of(dec, model):
    return (dec.get('gates', {}).get(model) or {}).get('hard', [])


def has(hard, needle):
    return any(needle in h for h in hard)


# ---------------------------------------------------------------------------
# A. decide() hard gates
# ---------------------------------------------------------------------------
def test_A1_frac_best():
    f = f_grid(); z = z_of(f)
    # custom=False model (M3_arc_W) with frac_best<0.5 -> hard
    fits = {'M3_arc_W': mk_fit('M3_arc_W', 100, 0.5,
                               {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9, 'sigma': 50},
                               frac_best=0.3)}
    dec = fe.decide(fits, z, f=f, f_peak=f[np.argmax(-z.imag)], fallback='M3_arc_W')
    ok = has(hard_of(dec, 'M3_arc_W'), '多起点不稳')
    record('A1', 'F', 'frac_best<0.5 -> hard (custom=False)', ok,
           f"hard={hard_of(dec,'M3_arc_W')}")

    # custom=True model (V-K2-ZARC, n<0.99) with frac_best<0.5 -> warn only
    fits2 = {'V-K2-ZARC': mk_fit('V-K2-ZARC', 100, 0.5,
                                 {'Rs': 10, 'R1': 100, 'Q1': 6e-4, 'n1': 0.9,
                                  'R2': 200, 'Q2': 5e-4, 'n2': 0.95},
                                 frac_best=0.3)}
    dec2 = fe.decide(fits2, z, f=f, f_peak=f[np.argmax(-z.imag)],
                     fallback='V-K2-ZARC')
    warn = (dec2.get('gates', {}).get('V-K2-ZARC') or {}).get('warn', [])
    ok2 = (not has(hard_of(dec2, 'V-K2-ZARC'), '多起点不稳')) and any('多起点' in w for w in warn)
    record('A1', 'F', 'frac_best<0.5 -> warn only (custom=True)', ok2,
           f"hard={hard_of(dec2,'V-K2-ZARC')} warn={warn}")


def test_A2_rel_se():
    f = f_grid(); z = z_of(f)
    fits = {'M3_arc_W': mk_fit('M3_arc_W', 100, 0.5,
                               {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9, 'sigma': 50},
                               rel_se={'Rct': 0.6})}
    dec = fe.decide(fits, z, f=f, f_peak=f[np.argmax(-z.imag)], fallback='M3_arc_W')
    ok = has(hard_of(dec, 'M3_arc_W'), '标准误')
    record('A2', 'F', 'rel_se[R*]>0.5 -> hard', ok, f"hard={hard_of(dec,'M3_arc_W')}")

    # >0.2 and <=0.5 -> warn
    fits2 = {'M3_arc_W': mk_fit('M3_arc_W', 100, 0.5,
                                {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9, 'sigma': 50},
                                rel_se={'Rct': 0.3})}
    dec2 = fe.decide(fits2, z, f=f, f_peak=f[np.argmax(-z.imag)], fallback='M3_arc_W')
    warn = (dec2.get('gates', {}).get('M3_arc_W') or {}).get('warn', [])
    ok2 = (not has(hard_of(dec2, 'M3_arc_W'), '标准误')) and any('标准误' in w for w in warn)
    record('A2', 'F', '0.2<rel_se[R*]<=0.5 -> warn', ok2, f"warn={warn}")


def test_A3_cpe():
    f = f_grid(); z = z_of(f)
    # n=0.99 out of (0.32,0.98) -> hard
    fits = {'M3_arc_W': mk_fit('M3_arc_W', 100, 0.5,
                               {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.99, 'sigma': 50})}
    dec = fe.decide(fits, z, f=f, f_peak=f[np.argmax(-z.imag)], fallback='M3_arc_W')
    ok = has(hard_of(dec, 'M3_arc_W'), 'CPE')
    record('A3', 'F', 'n=0.99 贴界 -> hard', ok, f"hard={hard_of(dec,'M3_arc_W')}")


def test_A4_q_bound():
    f = f_grid(); z = z_of(f)
    fits = {'M3_arc_W': mk_fit('M3_arc_W', 100, 0.5,
                               {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9, 'sigma': 50},
                               q_bound=True)}
    dec = fe.decide(fits, z, f=f, f_peak=f[np.argmax(-z.imag)], fallback='M3_arc_W')
    ok = has(hard_of(dec, 'M3_arc_W'), 'Q 贴界')
    record('A4', 'F', 'q_bound=True -> hard', ok, f"hard={hard_of(dec,'M3_arc_W')}")


def test_A5_arc_at_lo():
    f = f_grid(); z = z_of(f)
    fits = {'V-K2-ZARC': mk_fit('V-K2-ZARC', 100, 0.5,
                                {'Rs': 10, 'R1': 100, 'Q1': 6e-4, 'n1': 0.9,
                                 'R2': 200, 'Q2': 5e-4, 'n2': 0.95},
                                arc_at_lo=['R1'])}
    dec = fe.decide(fits, z, f=f, f_peak=f[np.argmax(-z.imag)], fallback='V-K2-ZARC')
    ok = has(hard_of(dec, 'V-K2-ZARC'), '贴下界')
    record('A5', 'F', 'arc_at_lo 非空 -> hard', ok, f"hard={hard_of(dec,'V-K2-ZARC')}")


def test_A6_tau_sep():
    f = f_grid(); z = z_of(f)
    # two arcs with nearly identical tau -> tau_sep<0.5
    R1, Q1, n1 = 100.0, 6e-4, 0.9
    R2, Q2, n2 = 100.0, 6.2e-4, 0.9
    fits = {'V-K2-ZARC': mk_fit('V-K2-ZARC', 100, 0.5,
                                {'Rs': 10, 'R1': R1, 'Q1': Q1, 'n1': n1,
                                 'R2': R2, 'Q2': Q2, 'n2': n2})}
    dec = fe.decide(fits, z, f=f, f_peak=f[np.argmax(-z.imag)], fallback='V-K2-ZARC')
    ok = has(hard_of(dec, 'V-K2-ZARC'), 'τ 间距')
    record('A6', 'F', 'tau_sep<0.5dec -> hard', ok, f"hard={hard_of(dec,'V-K2-ZARC')}")


def test_A7_rs_dev():
    f = f_grid(); z = z_of(f)
    # rs_hf default = median(z.real[-3:]) ~ 10; Rs=20 -> +100% > 25% -> hard
    fits = {'M3_arc_W': mk_fit('M3_arc_W', 100, 0.5,
                               {'Rs': 20, 'Rct': 300, 'Q': 3e-4, 'n': 0.9, 'sigma': 50})}
    dec = fe.decide(fits, z, f=f, f_peak=f[np.argmax(-z.imag)], fallback='M3_arc_W')
    ok = has(hard_of(dec, 'M3_arc_W'), 'Rs 偏差')
    record('A7', 'F', 'abs(rs_dev)>25% -> hard', ok, f"hard={hard_of(dec,'M3_arc_W')}")


def test_A8_arc_tail():
    f = f_grid(); z = z_of(f)
    # V-K1-ZARC (n<0.99, no reduction). _slow_tau reads Q1.
    # tau=(R*Q)^(1/n); R=1000,Q=1e-2,n=0.9 -> tau~12.9 -> f_a=0.0123 Hz
    # f_peak=0.05 -> arc_closed False; f_lo=0.1 -> f_lo/2=0.05; 0.0123<0.05 -> hard
    R, Q, n = 1000.0, 1e-2, 0.9
    tau = (R*Q)**(1/n)
    fits = {'V-K1-ZARC': mk_fit('V-K1-ZARC', 100, 0.5,
                                {'Rs': 10, 'R1': R, 'Q1': Q, 'n1': n})}
    dec = fe.decide(fits, z, f=f, f_peak=0.05, fallback='V-K1-ZARC',
                    allow_extrapolate=False)
    ok = has(hard_of(dec, 'V-K1-ZARC'), '弧尾外推')
    record('A8', 'F', '未闭合+慢峰<f_lo/2 -> hard', ok,
           f"tau={tau:.2e} hard={hard_of(dec,'V-K1-ZARC')}")


def test_A9_all_rejected():
    f = f_grid(); z = z_of(f)
    fits = {'M3_arc_W': mk_fit('M3_arc_W', 100, 0.5,
                               {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9, 'sigma': 50},
                               q_bound=True),
            'M1_Rs_RctCPE': mk_fit('M1_Rs_RctCPE', 110, 0.6,
                                   {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.99},
                                   q_bound=True)}
    dec = fe.decide(fits, z, f=f, f_peak=f[np.argmax(-z.imag)], fallback='M3_arc_W')
    ok = (dec['chosen'] is None) and ('无候选通过' in dec['reason'])
    record('A9', 'F', '全候选 hard -> chosen=None + reason', ok,
           f"chosen={dec['chosen']} reason={dec['reason'][:60]}")


# ---------------------------------------------------------------------------
# B. adopt_gate
# ---------------------------------------------------------------------------
def test_B1_adopt_ratio():
    # cur far above max(1.5*best, best+0.8) -> gate='rwp'
    ad = fe.adopt_gate('A', {'A': 3.0, 'B': 1.0})
    ok = (ad is not None and ad.get('gate') == 'rwp')
    record('B1', 'F', 'cur>max(1.5best,best+0.8) -> gate=rwp', ok, f"adopt={ad}")

    # boundary: cur == max(...) -> not triggered (returns None)
    # best=1.0 -> max(1.5, 1.8)=1.8 ; cur=1.8 -> None
    ad2 = fe.adopt_gate('A', {'A': 1.8, 'B': 1.0})
    ok2 = (ad2 is None)
    record('B1', 'F', 'cur==max(...) 边界不触发', ok2, f"adopt={ad2}")


def test_B2_mid_flank():
    # full-spectrum near tie (cur<=max(1.5*best,best+0.8)) but mid much worse
    # A rwp=1.3, B rwp=0.9 -> best=0.9, max(1.35,1.7)=1.7; cur=1.3<=1.7 ok
    # cur-rw=0.4 >= FRONT_RWP_DELTA(0.3); mid ratio 2.5/1.0=2.5>=1.8; gap 1.5>=0.5
    band = {'A': {'mid': 2.5}, 'B': {'mid': 1.0}}
    ad = fe.adopt_gate('A', {'A': 1.3, 'B': 0.9}, band_by_model=band)
    ok = (ad is not None and ad.get('gate') == 'mid')
    record('B2', 'F', '中段侧翼 -> gate=mid', ok, f"adopt={ad}")


def test_B3_adopt_none_semantics():
    # U: None can mean acceptable OR insufficient input. Record both.
    # (a) within threshold, no mid flank -> None
    ad_a = fe.adopt_gate('A', {'A': 1.0, 'B': 1.0})
    # (b) chosen not in pool -> cur=inf -> None (insufficient)
    ad_b = fe.adopt_gate('A', {'B': 1.0})
    # (c) chosen=None -> None
    ad_c = fe.adopt_gate(None, {'A': 1.0})
    record('B3', 'U', 'adopt=None 二义（可采纳/输入不足）', None,
           f"within={ad_a} not_in_pool={ad_b} chosen_None={ad_c}")


# ---------------------------------------------------------------------------
# C. _fallback_for
# ---------------------------------------------------------------------------
def test_C_fallback():
    ms = ['V-K1-ZARC', 'M3_arc_W', 'V-K2-ZARC']
    fb = fe._fallback_for(ms)
    record('C1', 'F', '含 M3_arc_W -> 返回 M3_arc_W', fb == 'M3_arc_W', f"fb={fb}")

    na = list(fe.NA_ALL)
    fb2 = fe._fallback_for(na)
    record('C2', 'F', '全 n/a 族 -> T15 或池首',
           fb2 == 'T15_bmdrt_adr' or fb2 == na[0], f"fb={fb2}")

    vk = ['V-K2-ZARC', 'V-K1-ZARC', 'V-K3-ZARC']
    fb3 = fe._fallback_for(vk)
    # min by (K or 99, len) -> V-K1-ZARC (K=1)
    record('C3', 'F', '无 M3 -> min((K or 99, len(name)))',
           fb3 == 'V-K1-ZARC', f"fb={fb3}")


def test_C4_decide_fallback_fallback():
    """Prove the FALLBACK-constant fallback branch actually runs.

    Design: two candidates, M1_Rs_RctCPE (better BIC) and M3_arc_W (worse).
    Pass fallback='NONEXISTENT' so decide() must fall back to FALLBACK constant
    (M3_arc_W). If the fallback branch executes, M3_arc_W's verdict is '回退';
    if it did NOT execute (fallback stayed NONEXISTENT), M3_arc_W would be
    '基本无支持' by BIC. So asserting verdict=='回退' distinguishes the branch.
    Control (fallback='M1_Rs_RctCPE') confirms M3 is NOT '回退' in that case.
    """
    f = f_grid(); z = z_of(f)
    def mk2(model, bic, rwp_w, params):
        return mk_fit(model, bic, 0.5, params, rwp_w=rwp_w)
    fits = {'M1_Rs_RctCPE': mk2('M1_Rs_RctCPE', 100.0, 1.0,
                                {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9}),
            'M3_arc_W': mk2('M3_arc_W', 130.0, 2.0,
                            {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9, 'sigma': 50})}
    dec = fe.decide(fits, z, f=f, f_peak=f[np.argmax(-z.imag)],
                    fallback='NONEXISTENT_MODEL')
    v = {r['model']: r['verdict'] for r in dec['ranking']}
    # fallback branch must have fired: M3_arc_W (== FALLBACK) shows '回退'
    ok = (dec['chosen'] == 'M1_Rs_RctCPE') and (v.get('M3_arc_W', '') == '回退')
    # control: when fallback is a real non-M3 model, M3 must NOT be '回退'
    dec2 = fe.decide(fits, z, f=f, f_peak=f[np.argmax(-z.imag)],
                     fallback='M1_Rs_RctCPE')
    v2 = {r['model']: r['verdict'] for r in dec2['ranking']}
    ctrl_ok = (v2.get('M3_arc_W', '') != '回退')
    record('C4', 'F', 'decide 内 fallback 不在 fits -> 回落 FALLBACK（分支可辨识）',
           ok and ctrl_ok,
           f"fallback=NONEXISTENT -> M3 verdict={v.get('M3_arc_W')!r} (期望 回退); "
           f"control fallback=M1 -> M3 verdict={v2.get('M3_arc_W')!r} (期望 !=回退)")


# ---------------------------------------------------------------------------
# B4 / D4a: _adopt_of (server layer) — REAL production function
# ---------------------------------------------------------------------------
# server.py imports matplotlib at module load; matplotlib is now installed, so
# we import the real module and call server._adopt_of directly. No mirror.
def _load_server():
    import server
    return server


def test_B4_adopt_of_vs_decide():
    """decide 不兜底；_adopt_of 全未收敛时兜底回全池。分别验证，不要求一致。
    直接调用生产 server._adopt_of。"""
    server = _load_server()
    f = f_grid(); z = z_of(f)
    def unconv(m, bic, p, rwp_w=5.0):
        d = mk_fit(m, bic, 0.5, p, rwp_w=rwp_w)
        d['params']['unconverged'] = True
        return d
    fits = {
        'M3_arc_W': unconv('M3_arc_W', 100, {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9, 'sigma': 50}, rwp_w=5.0),
        'M1_Rs_RctCPE': unconv('M1_Rs_RctCPE', 110, {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9}, rwp_w=1.0),
    }
    dec = fe.decide(fits, z, f=f, f_peak=f[np.argmax(-z.imag)], fallback='M3_arc_W')
    decide_adopt = dec.get('adopt')   # all unconverged -> adopt_pool empty -> None
    rec = dict(chosen=dec['chosen'],
               fits=[dict(model=m, rwp_w=d['rwp_w'], params=d['params'], band=None)
                     for m, d in fits.items()],
               f=list(f), z=list(z.real), zi=list(z.imag), zfits={})
    adopt_of = server._adopt_of(rec)  # real function; falls back to full pool
    # decide: None (no fallback). _adopt_of: full pool -> chosen rwp 5.0 vs best 1.0
    # -> 5.0 > max(1.5,1.8)=1.8 -> gate='rwp'
    ok = (decide_adopt is None) and (adopt_of is not None and adopt_of.get('gate') == 'rwp')
    record('B4', 'F', 'decide 不兜底(全未收敛->None) / _adopt_of 兜底回全池（生产函数直调）', ok,
           f"decide_adopt={decide_adopt} | server._adopt_of={adopt_of}")


def test_D4a_adopt_of_empty_none():
    server = _load_server()
    r1 = server._adopt_of(None)
    r2 = server._adopt_of(dict(chosen='NONE', fits=[], f=[], z=[], zi=[], zfits={}))
    r3 = server._adopt_of(dict(chosen='M3_arc_W', fits=[], f=[], z=[], zi=[], zfits={}))
    ok = (r1 is None and r2 is None and r3 is None)
    record('D4a', 'F', '_adopt_of 空rec/NONE/空fits -> None 不抛（生产函数直调）', ok,
           f"None={r1} NONE={r2} emptyfits={r3}")


# ---------------------------------------------------------------------------
# D. exceptions / empty
# ---------------------------------------------------------------------------
def test_D1a_empty_fits():
    f = f_grid(); z = z_of(f)
    try:
        dec = fe.decide({}, z, f=f)
        record('D1a', 'C', 'decide({}) 行为', None,
               f"no exception, chosen={dec.get('chosen')}")
    except Exception as e:
        record('D1a', 'C', 'decide({}) 抛异常（记录类型，不要求理想）', None,
               f"{type(e).__name__}: {e}")


def test_D1b_all_nonfinite_bic():
    f = f_grid(); z = z_of(f)
    fits = {'M3_arc_W': mk_fit('M3_arc_W', float('inf'), 0.5,
                               {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9, 'sigma': 50}),
            'M1_Rs_RctCPE': mk_fit('M1_Rs_RctCPE', float('nan'), 0.6,
                                   {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9})}
    try:
        dec = fe.decide(fits, z, f=f, f_peak=f[np.argmax(-z.imag)],
                        fallback='M3_arc_W')
        ok = dec['chosen'] is None
        record('D1b', 'F', '全 BIC 非有限 -> chosen=None', ok,
               f"chosen={dec['chosen']}")
    except Exception as e:
        record('D1b', 'F', '全 BIC 非有限 -> chosen=None', False,
               f"exception {type(e).__name__}: {e}")


def test_D1c_nan_sort():
    """R: NaN in order sorting; record, do not assert ranking."""
    f = f_grid(); z = z_of(f)
    def run(order_keys):
        fits = {}
        vals = {'A': 100.0, 'B': float('nan'), 'C': 120.0, 'D': float('inf')}
        for m in order_keys:
            fits[m] = mk_fit(m, vals[m], 0.5,
                             {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9, 'sigma': 50}
                             if m.startswith('M') else {'Rs': 10, 'R1': 100, 'Q1': 6e-4,
                                                        'n1': 0.9, 'R2': 200, 'Q2': 5e-4, 'n2': 0.95})
        # use M1/M3 names to avoid V-K n>0.99 reduction
        return fe.decide(fits, z, f=f, f_peak=f[np.argmax(-z.imag)], fallback='M3_arc_W')
    # Build with M1_Rs_RctCPE / M3_arc_W / M4_arc_Wo / T02_RC
    names = ['M1_Rs_RctCPE', 'M3_arc_W', 'M4_arc_Wo', 'T02_RC']
    bics = {'M1_Rs_RctCPE': 100.0, 'M3_arc_W': float('nan'),
            'M4_arc_Wo': 120.0, 'T02_RC': float('inf')}
    def build(seq):
        fits = {}
        for m in seq:
            p = {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9, 'sigma': 50} if m in ('M3_arc_W',) else \
                {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9, 'sigma': 50, 'tau_d': 10} if m == 'M4_arc_Wo' else \
                {'Rs': 10, 'Rct': 300, 'Q': 3e-4, 'n': 0.9}
            fits[m] = mk_fit(m, bics[m], 0.5, p)
        return fits
    seq1 = ['M1_Rs_RctCPE', 'M3_arc_W', 'M4_arc_Wo', 'T02_RC']
    seq2 = ['T02_RC', 'M4_arc_Wo', 'M3_arc_W', 'M1_Rs_RctCPE']
    d1 = fe.decide(build(seq1), z, f=f, f_peak=f[np.argmax(-z.imag)], fallback='M3_arc_W')
    d2 = fe.decide(build(seq2), z, f=f, f_peak=f[np.argmax(-z.imag)], fallback='M3_arc_W')
    order1 = [r['model'] for r in d1['ranking']]
    order2 = [r['model'] for r in d2['ranking']]
    record('D1c', 'R', 'NaN 参与 order 排序（记录插入顺序影响）', None,
           f"seq1_order={order1} chosen1={d1['chosen']} | seq2_order={order2} chosen2={d2['chosen']}")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main():
    tests = [test_A1_frac_best, test_A2_rel_se, test_A3_cpe, test_A4_q_bound,
             test_A5_arc_at_lo, test_A6_tau_sep, test_A7_rs_dev, test_A8_arc_tail,
             test_A9_all_rejected, test_B1_adopt_ratio, test_B2_mid_flank,
             test_B3_adopt_none_semantics, test_C_fallback,
             test_C4_decide_fallback_fallback,
             test_B4_adopt_of_vs_decide, test_D4a_adopt_of_empty_none,
             test_D1a_empty_fits,
             test_D1b_all_nonfinite_bic, test_D1c_nan_sort]
    print('=' * 78)
    print('B-3.2.4 L1 unit tests (frozen decision layer)')
    print('=' * 78)
    for t in tests:
        try:
            t()
        except Exception as e:
            record(t.__name__, 'F', t.__name__ + ' 异常', False,
                   f"{type(e).__name__}: {e}\n{traceback.format_exc()[-300:]}")
    # summary
    print(f"{'item':<5}{'cls':<4}{'status':<8}name")
    for r in RESULTS:
        print(f"{r['item']:<5}{r['cls']:<4}{r['status']:<8}{r['name']}")
        if r['status'] == 'FAIL':
            print(f"      detail: {r['detail']}")
    f_fail = [r for r in RESULTS if r['cls'] == 'F' and r['status'] == 'FAIL']
    print('\nF-class failures:', len(f_fail))
    dest = os.path.join(HERE, 'B324_L1_unit_results.json')
    json.dump(RESULTS, open(dest, 'w', encoding='utf-8'), indent=2, ensure_ascii=False)
    print('saved:', dest)
    return 0


if __name__ == '__main__':
    sys.exit(main())
