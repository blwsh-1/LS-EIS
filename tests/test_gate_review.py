# -*- coding: utf-8 -*-
"""Q8：review_required 硬门定向复核与三态输出测试。"""
import copy
import os
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / 'app' / 'panel', ROOT / 'app', ROOT / 'tests'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import fit_decide as fd
import fit_pipeline as fp


def _fit(m, bic, rwp, p=None):
    p = np.asarray([1.0, 2.0] if p is None else p, float)
    return dict(model=m, p=p, params={'Rs': float(p[0])}, bic=float(bic),
                rwp_w=float(rwp), zmodel=np.ones(5, dtype=complex),
                opt={'n_starts': 8, 'converged': True})


def test_reviewable_hard_split():
    rev, blk = fd.reviewable_hard_split([
        '多起点不稳（最优起点占比 0.25）',
        '优化未收敛（status=0 nfev=800：max）｜起点未收敛 2/8',
        'R1 标准误 ±57%（该电阻不可辨识）',
    ])
    assert len(rev) == 3 and not blk
    _r, blk2 = fd.reviewable_hard_split([
        'Q 贴界（对数空间）', 'Rs 偏差 +30% >25%',
        '多弧 τ 间距 0.2 dec 重合退化', 'C4 剪枝：V-K2 的 max_corr=0.9997'])
    assert len(blk2) == 4 and not _r


def test_gate_review_select_triggers_and_three_states():
    fits = {
        'V-K1-ZARC': _fit('V-K1-ZARC', 100.0, 1.0),
        'P-best-gate': _fit('P-best-gate', 90.0, 0.9),          # BIC 最低可采纳
        'P-cand1': _fit('P-cand1', 70.0, 0.80),                  # 明显更优 + 多起点不稳
        'P-cand2': _fit('P-cand2', 88.0, 0.89),                  # 只优 2 BIC/1%，不够触发
        'P-cand3': _fit('P-cand3', 50.0, 0.70),                  # BIC 全局最优但贴界不可复核
    }
    gates = {
        'V-K1-ZARC': {'hard': []},
        'P-best-gate': {'hard': []},
        'P-cand1': {'hard': ['多起点不稳（最优起点占比 0.25）']},
        'P-cand2': {'hard': ['R1 标准误 ±60%（该电阻不可辨识）']},
        'P-cand3': {'hard': ['R1 标准误 ±70%（该电阻不可辨识）',
                           'Q 贴界（对数空间）']},
    }
    dec = dict(chosen='V-K1-ZARC', gates=gates)
    sel = fd.gate_review_select(fits, dec)
    assert sel['best_fit']['model'] == 'P-cand3'
    assert sel['best_admissible']['model'] == 'P-best-gate'
    assert sel['reference_model'] == 'P-best-gate'
    assert [c['model'] for c in sel['candidates']] == ['P-cand1']
    c = sel['candidates'][0]
    assert 'bic_gain' in c['triggers'] and 'rwp_gain' in c['triggers']
    assert c['dbic_gain'] == 20.0
    assert 'P-cand3' in sel['skipped_nonreviewable']


def test_gate_review_select_no_admissible_and_dedup():
    fits = {
        'A': _fit('A', 10.0, 1.0),
        'B': _fit('B', 12.0, 1.1),
    }
    fits['B']['gate_review'] = dict(model='B', outcome='still_rejected',
                                    before={'bic': 12.0})
    gates = {'A': {'hard': ['R1 标准误 ±80%（该电阻不可辨识）']},
             'B': {'hard': ['多起点不稳（最优起点占比 0.2）']}}
    sel = fd.gate_review_select(fits, dict(chosen=None, gates=gates))
    assert sel['best_admissible'] is None
    assert sel['best_fit']['model'] == 'A'
    # B 已复核过 → 跳过；只剩 A，触发标签 no_admissible
    assert [c['model'] for c in sel['candidates']] == ['A']
    assert sel['candidates'][0]['triggers'] == ['no_admissible']


def test_run_gate_review_rescue_and_still_rejected(monkeypatch=None):
    f = np.logspace(0, 3, 5)
    w = 2 * np.pi * f
    z = np.ones_like(f, dtype=complex) * (10 + 5j)
    r_orig = _fit('P-cand', 50.0, 0.8)
    r_other = _fit('V-base', 90.0, 1.0)
    fits = {'P-cand': r_orig, 'V-base': r_other}
    gates = {'P-cand': {'hard': ['多起点不稳（最优起点占比 0.25）']},
             'V-base': {'hard': []}}
    dec0 = dict(chosen='V-base', reason='BIC 最优且通过可用门',
                winner='P-cand', gates=gates, style='bmdrt')

    import fit_decide
    orig_fit_one_cached = fp.fit_one_cached
    orig_cgate = fit_decide.candidate_gate
    orig_decide = fit_decide.decide
    calls = []

    r_new = _fit('P-cand', 48.0, 0.79, p=[1.5, 2.5])

    def fake_cached(w_, z_, m, **kw):
        calls.append((m, kw.get('n_starts'), kw.get('seed')))
        return copy.deepcopy(r_new)

    try:
        # 1) 复核通过 → 替换并重跑 decide
        fp.fit_one_cached = fake_cached
        fit_decide.candidate_gate = lambda m, dg, ctx: (
            {'hard': [], 'warn': []} if m == 'P-cand' and dg is not r_orig
            else orig_cgate(m, dg, ctx))

        def fake_decide(fits_, *a, **k):
            ok = [m for m in fits_
                  if not fit_decide.candidate_gate(m, fits_[m], {'usurp': {}, 'f_lo': None, 'f_hi': None, 'f': None, 'z': None, 'arc_closed': True, 'allow_extrapolate': False, 'win_shadow': False, 'rs_hf': 10.0, 'rs_ref_bad': False})['hard']]
            ch = min(ok, key=lambda m: fits_[m]['bic'])
            return dict(chosen=ch, reason='ok', winner='P-cand',
                        gates={m: {'hard': []} for m in fits_})

        fit_decide.decide = fake_decide
        fits1, dec1 = fp._run_gate_review(f, fits, w, z, dec0)
        assert calls and calls[0][1] >= 16
        assert fits1['P-cand'].get('gate_reviewed') is True
        assert fits1['P-cand']['gate_review']['outcome'] == 'rescued'
        assert dec1['gate_review']['n_rescued'] == 1
        assert dec1['gate_review']['review_candidate'] == 'P-cand'
        assert dec1['gate_review']['best_fit']['model'] == 'P-cand'
        assert dec1['gates']['P-cand']['review']['outcome'] == 'rescued'

        # 2) 复核仍未过 → 不替换原解；二次调用不重复拟合
        calls.clear()
        fits_a = {'P-cand': copy.deepcopy(r_orig), 'V-base': copy.deepcopy(r_other)}
        fit_decide.candidate_gate = lambda m, dg, ctx: (
            {'hard': ['多起点不稳（最优起点占比 0.1）'], 'warn': []})
        fits2, dec2 = fp._run_gate_review(f, fits_a, w, z, copy.deepcopy(dec0))
        assert len(calls) == 1
        assert np.allclose(fits2['P-cand']['p'], r_orig['p'])
        assert fits2['P-cand']['gate_review']['outcome'] == 'still_rejected'
        # 模拟 prefit 跨批次复用：再次跑 _run_gate_review 不再调 fit_one_cached
        fits3, dec3 = fp._run_gate_review(f, fits2, w, z, copy.deepcopy(dec0))
        assert len(calls) == 1
        assert dec3['gate_review']['n_reviewed'] == 1
        assert dec3['gate_review']['n_rescued'] == 0
    finally:
        fp.fit_one_cached = orig_fit_one_cached
        fit_decide.candidate_gate = orig_cgate
        fit_decide.decide = orig_decide


def test_gate_review_pipeline_switch_and_fields():
    f = np.logspace(0, 4, 21)
    w = 2 * np.pi * f
    import fit_models as fm
    md = fm.MODELS['V-K1-ZARC']
    pn = list(md['param_names'])
    p0 = dict(zip(pn, [5.0, 100.0, 1e-4, 0.9]))
    z = md['z'](w, np.array([p0[k] for k in pn], float))
    rng = np.random.default_rng(11)
    z = z * (1 + 0.005 * (rng.standard_normal(f.size)
                          + 1j * rng.standard_normal(f.size)))
    models = ['V-K1-ZARC', 'V-K2-ZARC']
    old_env = os.environ.get('BMDRT_GATE_REVIEW')
    old_cache = os.environ.get('BMDRT_FIT_CACHE_DIR')
    os.environ['BMDRT_FIT_CACHE_DIR'] = ''
    try:
        os.environ.pop('BMDRT_GATE_REVIEW', None)
        r1 = fp.fit_spectrum(f, z.real, z.imag, models=models, auto=True,
                             auto_L=False)
        gr = (r1.get('dec') or {}).get('gate_review')
        assert isinstance(gr, dict), '默认开启应输出 dec.gate_review'
        for k in ('best_fit', 'best_admissible', 'review_candidate',
                  'chosen', 'candidates'):
            assert k in gr
        os.environ['BMDRT_GATE_REVIEW'] = '0'
        r0 = fp.fit_spectrum(f, z.real, z.imag, models=models, auto=True,
                             auto_L=False)
        assert 'gate_review' not in (r0.get('dec') or {})
        assert r0.get('chosen') == r1.get('chosen')
    finally:
        if old_env is None:
            os.environ.pop('BMDRT_GATE_REVIEW', None)
        else:
            os.environ['BMDRT_GATE_REVIEW'] = old_env
        if old_cache is None:
            os.environ.pop('BMDRT_FIT_CACHE_DIR', None)
        else:
            os.environ['BMDRT_FIT_CACHE_DIR'] = old_cache


def test_gate_review_per_spectrum_budget_cap():
    fits = {
        'done1': _fit('done1', 5.0, 0.5),
        'done2': _fit('done2', 6.0, 0.5),
        'c1': _fit('c1', 10.0, 0.4),
        'c2': _fit('c2', 11.0, 0.4),
        'base': _fit('base', 20.0, 1.0),
    }
    fits['done1']['gate_review'] = {'model': 'done1', 'outcome': 'still_rejected'}
    fits['done2']['gate_review'] = {'model': 'done2', 'outcome': 'still_rejected'}
    gates = {'done1': {'hard': ['R1 标准误 ±80%']},
             'done2': {'hard': ['R1 标准误 ±80%']},
             'c1': {'hard': ['R1 标准误 ±80%']},
             'c2': {'hard': ['R1 标准误 ±80%']},
             'base': {'hard': []}}
    sel = fd.gate_review_select(fits, dict(chosen='base', gates=gates))
    # 已复核 2 个 → 整谱上限 3 只剩 1 个预算
    assert sel['already_reviewed'] == 2
    assert [c['model'] for c in sel['candidates']] == ['c1']
    fits['c1']['gate_review'] = {'model': 'c1', 'outcome': 'still_rejected'}
    sel2 = fd.gate_review_select(fits, dict(chosen='base', gates=gates))
    assert sel2['candidates'] == []
