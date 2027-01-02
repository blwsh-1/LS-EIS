# -*- coding: utf-8 -*-
"""调度器（fit_sched）测试：L0 预算/截断、晋级规则、L0 可复现、L0→L1 端到端契约。"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fit_models as fm     # noqa: E402
import fit_sched as fs      # noqa: E402


def _zr(tag='V-K1-ZARC', f=None, p=None):
    f = np.logspace(-1, 4, 41) if f is None else f
    md = fm.MODELS[tag]
    q = np.array(p or [10.0, 80.0, 1e-3, 0.88], float)
    return f, md['z'](2 * np.pi * f, q)


def test_l0_seed_and_time_budget():
    s1 = fs.l0_seed('V-K1-ZARC')
    assert s1 == fs.l0_seed('V-K1-ZARC') and s1 != fs.l0_seed('V-K2-ZARC')
    assert 70000 <= s1 < 71000
    assert abs(fs._time_budget(122) - 61.0) < 1e-6      # R1：0.5/点，上限 80
    assert fs._time_budget(30) == 25.0
    assert fs._time_budget(1000) == 80.0
    # 默认值（Q6–Q8 + R1）：3 起点 + 按族 NA=4/P=8 / TOP_N 14 / CAP 20 / cell_min 1
    p0 = fs.params()
    assert p0['l0_starts'] == 3 and p0['top_n'] == 14
    assert p0['cap'] == 20 and p0['cell_min'] == 1
    assert p0['retry_per_fam'] == 2
    assert p0['l0_starts_fam'] == {'NA': 4, 'P': 8}


def _rec(bic, status='converged'):
    return dict(status=status, starts=1, start_src=['drt'], cost=0.1,
                rwp_w=1.0, bic=bic, k=5, at_bound=[], elapsed_s=0.1)


def test_promote_rules():
    bics = {
        'V-K1-ZARC': -1000.0, 'V-K2-ZARC': -998.0, 'V-K3-ZARC': -950.0,
        'V-K1-ZARC-W': -940.0, 'V-K1-ZARC-L': -930.0,
        'N-nested1-W': -900.0, 'T16_bmdrt_nested2': -890.0,
        'P-arcRL': -905.0, 'P-3branch': -880.0, 'P-ads': -870.0,
        'X-QSER-K1-ZARC-W': -860.0, 'X-PALL-K1-ZARC-W': -850.0,
        'X-QSER-K2-ZARC-W': -845.0,
    }
    l0 = {m: _rec(b) for m, b in bics.items()}
    pp = dict(fs.params(), cap=16, family_min=2, top_n=10, slack_bic=10.0)
    prom = fs.promote(l0, sel=['V-K4-ZARC-W'], p=pp)
    pr, rs = prom['promoted'], prom['reasons']
    assert len(pr) <= 16
    assert pr[0] == 'V-K1-ZARC', pr[:3]
    assert 'within_slack' in rs['V-K2-ZARC']
    assert 'family_floor' in rs['V-K1-ZARC']
    # 每族保底 2 个（按族内 bic）
    for m in ('X-QSER-K1-ZARC-W', 'X-PALL-K1-ZARC-W', 'P-arcRL',
              'P-3branch', 'N-nested1-W', 'T16_bmdrt_nested2'):
        assert m in pr, (m, pr)
    # 指纹首轮无条件并入 L1 池（只增不减）
    assert 'V-K4-ZARC-W' in prom['pool']
    assert rs['V-K4-ZARC-W'] == ['fingerprint']
    # 确定性
    assert fs.promote(l0, sel=['V-K4-ZARC-W'], p=pp) == prom
    # CAP 截断：within_slack 最先（2 个 V），再按族轮转保底；cap=5 仍覆盖 4 族
    p3 = dict(fs.params(), cap=5, family_min=2, top_n=10, slack_bic=10.0)
    prom3 = fs.promote(l0, sel=[], p=p3)
    assert len(prom3['promoted']) == 5
    assert {fm.name_family(m) for m in prom3['promoted']} == {
        'V', 'NA', 'P', 'X'}, prom3['promoted']
    assert prom3['promoted'][:2] == ['V-K1-ZARC', 'V-K2-ZARC'], prom3['promoted']
    # Q8 cell_floor：cell 保底只在干净解里选（不带脏解）
    assert 'cell_floor' in rs['V-K1-ZARC']
    # 指纹加分只影响排序（不豁免任何门）：给 sel 的模型加分后它能排到更前
    l0b = {m: _rec(b) for m, b in
           {'V-K1-ZARC': -1000.0, 'P-arcRL': -994.0}.items()}
    base = dict(fs.params(), cap=16, family_min=0, top_n=10, slack_bic=1.0,
                fp_bonus=0.0)
    assert fs.promote(l0b, sel=[], p=base)['promoted'][0] == 'V-K1-ZARC'
    pf = dict(base, fp_bonus=10.0)
    assert fs.promote(l0b, sel=['P-arcRL'], p=pf)['promoted'][0] == 'P-arcRL'


def test_l0_screen_budget_truncation():
    f, z = _zr()
    scr = fs.l0_screen(f, z, models=['V-K1-ZARC', 'V-K2-ZARC'],
                       p=dict(fs.params()), budget_s=1e-9)
    assert scr['truncated'] is True
    assert (scr['truncation'] or {}).get('reason') == 'l0_time_budget'
    assert all(r['status'] == 'timeout' for r in scr['records'].values())


def test_l0_one_records_and_determinism():
    f, z = _zr()
    a = fs.l0_one(f, z, 'V-K1-ZARC')
    b = fs.l0_one(f, z, 'V-K1-ZARC')
    assert a['status'] in ('converged', 'converged_bound'), a['status']
    assert a['bic'] is not None and np.isfinite(a['bic'])
    assert a['rwp_w'] is not None and a['rwp_w'] < 5.0
    assert a['bic'] == b['bic']           # seed 按模型名定址 → 可复现
    # P2.5：L0 开 diag=True，产出与 L1 同源的门控字段（frac_best / max_R_se / cond）
    assert a.get('frac_best') is not None and a.get('max_R_se') is not None
    assert a.get('cond') is not None and isinstance(a.get('pre_hard'), list)
    assert a['pre_hard'] == []          # 干净的一弧数据：硬门应无命中
    bad = fs.l0_one(f, z, 'NO-SUCH-MODEL')
    assert bad['status'] == 'error' and bad['bic'] is None


def test_sched_end_to_end_contract():
    f, z = _zr()
    rng = np.random.default_rng(5)
    z = z * (1 + 0.002 * (rng.standard_normal(f.size)
                          + 1j * rng.standard_normal(f.size)))
    res = fs.fit_spectrum_sched(f, z.real, z.imag, n_starts=2)
    s = res.get('sched') or {}
    cov = res.get('coverage') or {}
    assert s.get('n_l0') == 76
    _l2_probed = (s.get('l2') or {}).get('probed') or 0
    assert cov.get('stage') == ('l0+l1+l2' if _l2_probed else 'l0+l1')
    assert cov.get('universe_n') == 76
    assert 'universe_id' in cov and str(cov['universe_id']).startswith('univ_v0:')
    assert (len(cov['evaluated_models']) + len(cov['not_evaluated_models'])
            == 76)
    # chosen 只能来自 L1 池（L0 不进判决）
    assert res['chosen'] in set(s['l1_pool'])
    assert 'V-K1-ZARC' in s['l1_pool']
    assert res['chosen'] == 'V-K1-ZARC', res['chosen']
    assert cov.get('search_complete') is False
    assert '声明全集共 76 个规范模型' in (cov.get('claim') or '')
    assert s['l0_elapsed_s'] + s['l1_elapsed_s'] <= s['total_s'] + 0.02


def test_promote_prefers_clean_over_low_bic_dirty():
    """pre_hard 非空的低 BIC 过拟合解不得靠 BIC 挤掉干净可采纳候选。"""
    l0 = {
        'V-K1-ZARC': dict(_rec(-1000.0), pre_hard=[]),
        'V-K4-ZARC': dict(_rec(-1300.0), pre_hard=['弧 R 贴下界']),
        'X-PALL-K3-ZARC-W': dict(_rec(-1290.0), pre_hard=['CPE 指数贴界']),
        'X-QSER-K2-ZARC-Ws': dict(_rec(-1070.0), pre_hard=[]),
        'P-arcRL': dict(_rec(-1090.0), pre_hard=[]),
        'N-nested2-R': dict(_rec(-1050.0), pre_hard=[]),
    }
    p = dict(fs.params(), cap=4, family_min=1, top_n=1, slack_bic=10.0,
             fp_bonus=0.0)
    prom = fs.promote(l0, p=p)
    pr = prom['promoted']
    assert 'V-K4-ZARC' not in pr and 'X-PALL-K3-ZARC-W' not in pr, pr
    # within_slack 最先（P-arcRL 是 clean 里 BIC 最优、唯一在 ΔBIC≤10 带内）
    assert pr[0] == 'P-arcRL', pr
    assert set(pr) == {'V-K1-ZARC', 'N-nested2-R', 'P-arcRL',
                       'X-QSER-K2-ZARC-Ws'}, pr


def test_cell_floor_protects_k_cells():
    """Q8：同族低 K 档被高 K 档的极低 BIC 挤掉时，cell_floor 仍各保 1 个。"""
    l0 = {
        'V-K1-ZARC-Ws': dict(_rec(-1000.0), pre_hard=[]),
        'V-K2-ZARC-W': dict(_rec(-1100.0), pre_hard=[]),
        'V-K3-ZARC-Wo': dict(_rec(-1120.0), pre_hard=[]),
        'V-K4-ZARC-W': dict(_rec(-1130.0), pre_hard=[]),
        'X-QSER-K1-ZARC-W': dict(_rec(-1090.0), pre_hard=[]),
        'X-QSER-K2-ZARC-W': dict(_rec(-1110.0), pre_hard=[]),
        'P-arcRL': dict(_rec(-1080.0), pre_hard=[]),
        'N-nested1-W': dict(_rec(-1050.0), pre_hard=[]),
    }
    p = dict(fs.params(), cap=12, family_min=0, top_n=1, slack_bic=5.0,
             fp_bonus=0.0)
    prom = fs.promote(l0, p=p)
    pr, rs = prom['promoted'], prom['reasons']
    assert 'V-K1-ZARC-Ws' in pr and 'cell_floor' in rs['V-K1-ZARC-Ws'], (pr, rs)
    assert 'X-QSER-K1-ZARC-W' in pr, pr
    assert len(pr) == 8, pr            # 8 个 cell 各 1 个（cap 足够）
    # cell_min=0 时退回纯 BIC 排序：K1 被挤掉
    p0 = dict(p, cell_min=0)
    prom0 = fs.promote(l0, p=p0)
    assert 'V-K1-ZARC-Ws' not in prom0['promoted'], prom0['promoted']


def test_seed_by_model_identity_is_pool_independent():
    """Q5：BMDRT_SEED_MODE=model 时同一模型的起点 seed 与池成员无关。"""
    import fit_core as fc
    import fit_engine as fe
    assert fc.seed_mode() in ('model', 'position')
    s = fc.model_seed('V-K1-ZARC')
    assert 5000 <= s < 14000 and s == fc.model_seed('V-K1-ZARC')
    assert s != fc.model_seed('V-K2-ZARC')
    if fc.seed_mode() != 'model':
        return
    f, z = _zr()
    rng = np.random.default_rng(11)
    z = z * (1 + 0.002 * (rng.standard_normal(f.size)
                          + 1j * rng.standard_normal(f.size)))
    a = fe.fit_spectrum(f, z.real, z.imag, models=['V-K1-ZARC'], n_starts=3,
                        auto_L=False, seed_basis=['V-K1-ZARC'])
    b = fe.fit_spectrum(f, z.real, z.imag, models=['V-K1-ZARC', 'P-arcRL'],
                        n_starts=3, auto_L=False,
                        seed_basis=['V-K1-ZARC', 'P-arcRL'])
    fa, fb = a['fits']['V-K1-ZARC'], b['fits']['V-K1-ZARC']
    assert abs(fa['rwp_w'] - fb['rwp_w']) < 1e-12
    assert np.allclose(fa['p'], fb['p'])
    assert (a.get('result_meta') or {}).get('seed_mode') == 'model'


def test_soft_pending_rescue_and_gate_precedence():
    """P2.5：全软门且命中≤2 的脏解走 soft_pending 救回；结构门 / 3 门不算。"""
    l0 = {
        'V-K1-ZARC': dict(_rec(-1000.0), pre_hard=[]),
        'V-K2-ZARC': dict(_rec(-1100.0),
                          pre_hard=['R1 标准误 ±56%（该电阻不可辨识）']),
        'V-K3-ZARC': dict(_rec(-1200.0), pre_hard=['CPE 指数贴界']),
        'V-K4-ZARC': dict(_rec(-1300.0),
                          pre_hard=['R1 标准误 ±80%（该电阻不可辨识）',
                                    '多起点不稳（最优起点占比 0.25）',
                                    '弧尾外推（最慢过程峰位 0.01 Hz < f_min/2）']),
    }
    p = dict(fs.params(), cap=8, family_min=0, top_n=1, slack_bic=10.0,
             cell_min=0, rescue_n=2, rescue_max_flags=2, fp_bonus=0.0)
    prom = fs.promote(l0, p=p)
    pr, rs = prom['promoted'], prom['reasons']
    assert 'V-K2-ZARC' in pr and 'soft_pending' in rs['V-K2-ZARC'], (pr, rs)
    assert 'V-K3-ZARC' not in pr and 'V-K4-ZARC' not in pr, pr
    # rescue_n=0 关闭救回
    p0 = dict(p, rescue_n=0)
    assert 'V-K2-ZARC' not in fs.promote(l0, p=p0)['promoted']


def test_l0_starts_fam_env_and_override():
    """R1：按族 L0 起点默认 NA=4/P=8；env 可覆盖/显式空串可关闭；只影响指定族。"""
    import os
    os.environ.pop('SCHED_L0_STARTS_FAM', None)
    assert fs.params()['l0_starts_fam'] == {'NA': 4, 'P': 8}
    os.environ['SCHED_L0_STARTS_FAM'] = 'NA=6, V=2'
    try:
        assert fs.params()['l0_starts_fam'] == {'NA': 6, 'V': 2}
    finally:
        os.environ.pop('SCHED_L0_STARTS_FAM', None)
    os.environ['SCHED_L0_STARTS_FAM'] = ''
    try:
        assert fs.params()['l0_starts_fam'] == {}       # 显式空串 = 关闭
    finally:
        os.environ.pop('SCHED_L0_STARTS_FAM', None)
    os.environ['SCHED_L0_STARTS_FAM'] = 'NA=4; P=8, bad=x'
    try:
        assert fs.params()['l0_starts_fam'] == {'NA': 4, 'P': 8}
    finally:
        os.environ.pop('SCHED_L0_STARTS_FAM', None)
    # l0_screen 按族传入不同起点数（桩替换 l0_one，只验参数不跑拟合）
    seen = {}
    orig = fs.l0_one

    def stub(f, z, m, p=None, peaks=None, ctx=None):
        seen[m] = int(p['l0_starts'])
        return fs._blank(m, 'converged') | {'bic': -100.0, 'rwp_w': 1.0}

    f, z = _zr()
    fs.l0_one = stub
    try:
        fs.l0_screen(f, z, models=['V-K1-ZARC', 'P-arcRL', 'N-nested1-W'],
                     p=fs.params())
        assert seen == {'V-K1-ZARC': 3, 'P-arcRL': 8, 'N-nested1-W': 4}, seen
    finally:
        fs.l0_one = orig


def test_l0_cache_reuse_and_key_isolation():
    """P3 进度 1：L0 走统一缓存——同参二次命中、改 tol/nfev 换键不复用。"""
    import fit_cache as fc
    fc.reset()
    f, z = _zr()
    p = dict(fs.params(), l0_starts=1)
    a = fs.l0_one(f, z, 'V-K1-ZARC', p=p)
    b = fs.l0_one(f, z, 'V-K1-ZARC', p=p)
    assert a['bic'] is not None and a['bic'] == b['bic']
    assert a.get('cache_hit') is False and b.get('cache_hit') is True, (a.get('cache_hit'), b.get('cache_hit'))
    assert b.get('cache_src') in ('mem', 'disk')
    c = fs.l0_one(f, z, 'V-K1-ZARC', p=dict(p, l0_max_nfev=60))
    assert c.get('cache_hit') is False, '改 max_nfev 必须换键'
    d = fs.l0_one(f, z, 'V-K1-ZARC', p=dict(p, l0_tol=5e-3))
    assert d.get('cache_hit') is False, '改 tol 必须换键'
    # L1 默认口径的缓存键不受新参数影响（fit_one_cached 不传 tol/max_nfev 键不变）
    assert fc.fit_cache_key(f, z, 'V-K1-ZARC', n_starts=2, seed=0) == \
        fc.fit_cache_key(f, z, 'V-K1-ZARC', n_starts=2, seed=0, cfg=None)


def test_sched_progress_split_l0_l1():
    """P3 进度 2：L0 0–45% / L1 45–100%，仍按 progress(frac, model, k, kt) 上报。"""
    import fit_pipeline as fp
    f, z = _zr()
    ev = []
    orig_l0, orig_fit = fs.l0_screen, fp.fit_spectrum

    def stub_l0(f_, z_, models=None, p=None, budget_s=None, progress=None,
                allow_extrapolate=False):
        assert progress is not None
        progress(0.5, 'V-K1-ZARC', 1, 2)
        progress(1.0, 'V-K1-ZARC', 2, 2)
        return dict(records={'V-K1-ZARC': dict(
                    fs._blank('V-K1-ZARC', 'converged'),
                    bic=-100.0, rwp_w=1.0, pre_hard=[], starts=1,
                    start_src=['init'], cost=0.1, k=5, at_bound=[],
                    elapsed_s=0.1, cache_hit=True)},
                    order=['V-K1-ZARC'], sel=['V-K1-ZARC'],
                    truncated=False, truncation=None, n_retried=0)

    def stub_fit(*a, **k):
        pr = k.get('progress')
        if pr is not None:
            pr(0.5, 'V-K1-ZARC', 1, 2)
        return dict(chosen='V-K1-ZARC',
                    fits={'V-K1-ZARC': {'bic': -100.0, 'rwp_w': 1.0}},
                    dec={'state': 'A', 'gates': {}})

    fs.l0_screen, fp.fit_spectrum = stub_l0, stub_fit
    try:
        r = fs.fit_spectrum_sched(f, z.real, z.imag,
                                  progress=lambda fr, m='', k=0, kt=0:
                                  ev.append((round(float(fr), 3), m, k, kt)))
    finally:
        fs.l0_screen, fp.fit_spectrum = orig_l0, orig_fit
    assert [e[0] for e in ev] == [0.225, 0.45, 0.725], ev
    assert ev[0][1] == 'V-K1-ZARC' and ev[2][3] == 2
    assert r['sched'].get('n_l0_cache_hits') == 1
