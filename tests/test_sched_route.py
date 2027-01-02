# -*- coding: utf-8 -*-
"""P3：BMDRT_SCHED 接入 fit_route（off / shadow / on）与 AUTO_SCHED 令牌。"""
import os
import sys
from pathlib import Path

import numpy as np

os.environ.setdefault('BMDRT_FIT_CACHE_DIR', '')

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / 'app' / 'panel', ROOT / 'app'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import fit_engine as fe          # noqa: E402
import fit_models as fm          # noqa: E402
import fit_route as fr           # noqa: E402
import fit_sched as fs           # noqa: E402


def _curve(model, f, **ov):
    w = 2 * np.pi * f
    md = fm.MODELS[model]
    pn = list(md['param_names'])
    zref = 5 + 100 / (1 + 1j * w * 1e-2)
    p = np.array(md['init'](w, zref), float)
    d = dict(zip(pn, p))
    d.update(ov)
    return md['z'](w, np.array([d[k] for k in pn]))


def _spec():
    f = np.logspace(-1, 5, 41)
    rng = np.random.default_rng(7)
    z = _curve('V-K1-ZARC', f, Rs=5.0, R1=100.0, Q1=1e-4, n1=0.9)
    z = z * (1 + 0.0015 * (rng.standard_normal(f.size)
                           + 1j * rng.standard_normal(f.size)))
    return f, z


def test_sched_mode_env_and_token():
    os.environ.pop('BMDRT_SCHED', None)
    assert fs.sched_mode() == 'off'
    os.environ['BMDRT_SCHED'] = 'bogus'
    try:
        assert fs.sched_mode() == 'off'                 # 非法值按 off
    finally:
        os.environ.pop('BMDRT_SCHED', None)
    assert fs.has_auto_sched_token(['AUTO_SCHED'])
    assert fs.has_auto_sched_token('auto_sched')
    assert not fs.has_auto_sched_token(['AUTO'])
    assert not fs.has_auto_sched_token(None)
    assert fr._pure_auto_request(['AUTO'])
    assert not fr._pure_auto_request(['AUTO', 'P'])


def test_sched_route_off_shadow_on():
    f, z = _spec()
    n_starts = 2
    os.environ.pop('BMDRT_SCHED', None)
    r0 = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO'], auto=True,
                         n_starts=n_starts)
    rt0 = dict(r0['dec'].get('route') or {})
    assert rt0 and 'shadow_sched' not in rt0

    # shadow：AUTO 照常跑完 + 追加影子；只多 route['shadow_sched']
    os.environ['BMDRT_SCHED'] = 'shadow'
    try:
        r1 = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO'], auto=True,
                             n_starts=n_starts)
    finally:
        os.environ.pop('BMDRT_SCHED', None)
    rt1 = dict(r1['dec'].get('route') or {})
    sh = rt1.pop('shadow_sched', None) or {}
    assert sh.get('mode') == 'shadow' and sh.get('chosen'), sh
    # 生产结果逐位不变（chosen/state/fits 的 BIC/其余 route 字段）
    assert r1['chosen'] == r0['chosen']
    assert r1['dec'].get('state') == r0['dec'].get('state')
    assert ({k: v.get('bic') for k, v in r1['fits'].items()}
            == {k: v.get('bic') for k, v in r0['fits'].items()})
    # 除缓存计数（第二次跑同一谱会命中上一次的内存缓存）外 route 逐字段不变
    assert set(rt1) == set(rt0), (set(rt1) ^ set(rt0))
    for k in rt0:
        if k in ('actual_fits', 'cache_hits'):
            continue
        assert rt1.get(k) == rt0.get(k), k
    assert sh.get('same_chosen') == (sh.get('chosen') == r0['chosen'])
    assert sh.get('l1_pool')
    _exp = ('l0+l1+l2' if ((sh.get('l2') or {}).get('probed'))
            else 'l0+l1')
    assert (sh.get('coverage') or {}).get('stage') == _exp
    assert (sh.get('coverage') or {}).get('claim')

    # on：恰好 ['AUTO'] → 直走调度器；route 标 policy='sched'
    os.environ['BMDRT_SCHED'] = 'on'
    try:
        r2 = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO'], auto=True,
                             n_starts=n_starts)
    finally:
        os.environ.pop('BMDRT_SCHED', None)
    rt2 = r2['dec'].get('route') or {}
    assert rt2.get('policy') == 'sched' and rt2.get('sched_mode') == 'on'
    _exp2 = ('l0+l1+l2' if (((rt2.get('sched') or {}).get('l2') or {})
                             .get('probed')) else 'l0+l1')
    assert (r2.get('coverage') or {}).get('stage') == _exp2
    assert r2['chosen'] in set(rt2['sched']['l1_pool'])
    assert rt2.get('final_selected') == r2['chosen']
    assert '调度路由' in (r2['dec'].get('reason') or '')
    # 影子与 on 是同一个调度器 → 结论逐位一致
    assert (sh.get('chosen'), sh.get('bic')) == (rt2['sched']['chosen'],
                                                 rt2['sched']['bic'])

    # AUTO_SCHED 令牌：任何 env 下直走调度器（默认 off 也走）；用桩验分派，不重复跑拟合
    assert 'BMDRT_SCHED' not in os.environ
    hit = []
    orig_sched = fs.fit_spectrum_sched

    def _stub_sched(*a, **k):
        hit.append((a, k))
        return dict(sentinel='sched', chosen='S', dec={}, fits={})

    fs.fit_spectrum_sched = _stub_sched
    try:
        r3 = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO_SCHED'],
                             auto=True, n_starts=n_starts)
    finally:
        fs.fit_spectrum_sched = orig_sched
    assert r3.get('sentinel') == 'sched' and hit
    assert hit[0][1].get('n_starts') == n_starts

    # on 模式下带额外族令牌：不走调度器，仍落回原指纹路由
    os.environ['BMDRT_SCHED'] = 'on'
    calls = []
    orig_impl = fr._fit_spectrum_auto_impl

    def _stub_impl(*a, **k):
        calls.append(1)
        return dict(sentinel='route', dec={})

    fr._fit_spectrum_auto_impl = _stub_impl
    fs.fit_spectrum_sched = _stub_sched
    try:
        r4 = fe.fit_spectrum(f, z.real, z.imag, models=['AUTO', 'P'],
                             auto=True, n_starts=n_starts)
    finally:
        fr._fit_spectrum_auto_impl = orig_impl
        fs.fit_spectrum_sched = orig_sched
        os.environ.pop('BMDRT_SCHED', None)
    assert r4.get('sentinel') == 'route' and calls


def test_sched_call_kwargs_progress_split():
    """P3 进度 2：on 透传 progress（L0/L1 分段），shadow 不传（不能改已完成进度）。"""
    cb = lambda *a, **k: None  # noqa: E731
    kw = dict(n_starts=2, auto=True, progress=cb, engine='ls')
    on_kw = fr._sched_call_kwargs(kw, with_progress=True)
    sh_kw = fr._sched_call_kwargs(kw, with_progress=False)
    assert on_kw.get('progress') is cb and 'progress' not in sh_kw
    assert 'engine' not in on_kw and on_kw.get('n_starts') == 2
    # 默认（旧调用）不传 progress
    assert 'progress' not in fr._sched_call_kwargs(kw)
