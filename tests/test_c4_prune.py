# -*- coding: utf-8 -*-
"""Q13：C4 剪枝阈值 / strict 语义（BMDRT_PRUNE_CORR / BMDRT_PRUNE_STRICT）。

2026-12-31 落默认：PRUNE_CORR=0.9995、strict=True（只剪严格更高 K）；
env 可回滚旧口径（BMDRT_PRUNE_CORR=0.995 BMDRT_PRUNE_STRICT=0）。
"""
import os
import sys
from pathlib import Path

import numpy as np

os.environ.setdefault('BMDRT_FIT_CACHE_DIR', '')

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / 'app' / 'panel', ROOT / 'app'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

_ENVS = ('BMDRT_PRUNE_CORR', 'BMDRT_PRUNE_STRICT')


def _clean_env():
    for k in _ENVS:
        os.environ.pop(k, None)


def test_c4_env_helpers():
    """默认 0.9995 + strict；env 可回滚旧口径；非法值回默认。"""
    import fit_pipeline as fp
    old = {k: os.environ.get(k) for k in _ENVS}
    try:
        _clean_env()
        assert fp.PRUNE_CORR == 0.9995
        assert fp._prune_corr() == fp.PRUNE_CORR
        assert fp._prune_strict() is True
        # 回滚开关
        os.environ['BMDRT_PRUNE_CORR'] = '0.995'
        os.environ['BMDRT_PRUNE_STRICT'] = '0'
        assert fp._prune_corr() == 0.995
        assert fp._prune_strict() is False
        # 非法值回默认
        os.environ['BMDRT_PRUNE_CORR'] = 'bad'
        os.environ['BMDRT_PRUNE_STRICT'] = 'maybe'
        assert fp._prune_corr() == fp.PRUNE_CORR
        assert fp._prune_strict() is True
        os.environ['BMDRT_PRUNE_STRICT'] = 'off'
        assert fp._prune_strict() is False
        # 语义：旧口径同 K 也剪；strict 只剪严格更高 K
        sa = {'g': (2, 0.9991, 'V-K2-ZARC')}
        assert fp._c4_skip_hit(2, 'g', sa, False) is True
        assert fp._c4_skip_hit(2, 'g', sa, True) is False
        assert fp._c4_skip_hit(3, 'g', sa, True) is True
        assert fp._c4_skip_hit(3, 'h', sa, True) is False
        assert fp._c4_skip_hit(4, 'g', {}, True) is False
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_c4_threshold_and_strict_in_pipeline():
    """集成：默认 0.9995+strict；0.9991 不触发剪枝、同 K 的 -L 变体不被剪；
    env 回滚后恢复旧口径。"""
    import fit_pipeline as fp
    import fit_models as fm

    f = np.logspace(-1, 5, 21)
    z = np.full_like(f, 10.0 + 0j)
    calls = []
    st = {'mc': 0.9991}
    orig = fp.fit_one_cached

    def stub(w, zz, m, **kw):
        calls.append(m)
        p = np.zeros(len(fm.MODELS[m]['param_names']), float)
        return dict(model=m, params={'x': 1.0}, p=p, rmse=1.0, bic=-10.0,
                    zmodel=None, rwp=1.0, rwp_w=1.0, acf=0.0,
                    frac_best=1.0, max_corr=st['mc'], q_bound=False,
                    rs_at_lo=False, opt={})

    fp.fit_one_cached = stub
    old = {k: os.environ.get(k) for k in _ENVS}
    try:
        _clean_env()
        # 默认（0.9995）：0.9991 < 0.9995，K3 照跑
        calls.clear()
        r = fp.fit_spectrum(f, z.real, z.imag,
                            models=['V-K2-ZARC', 'V-K3-ZARC'],
                            n_starts=1, auto=False, auto_L=False)
        assert 'V-K3-ZARC' in calls, calls
        assert not r['fits']['V-K3-ZARC'].get('skipped')

        # 回滚阈值 0.995：K2 的 0.9991 触发拦截，K3 不再拟合
        os.environ['BMDRT_PRUNE_CORR'] = '0.995'
        calls.clear()
        r = fp.fit_spectrum(f, z.real, z.imag,
                            models=['V-K2-ZARC', 'V-K3-ZARC'],
                            n_starts=1, auto=False, auto_L=False)
        assert 'V-K2-ZARC' in calls and 'V-K3-ZARC' not in calls, calls
        assert r['fits']['V-K3-ZARC'].get('skipped') is True

        # 默认 strict：0.9997 触发后，同 K 的 -L 变体不被剪；K3 才被剪
        _clean_env()
        st['mc'] = 0.9997
        calls.clear()
        r = fp.fit_spectrum(f, z.real, z.imag,
                            models=['V-K2-ZARC', 'V-K2-ZARC-L', 'V-K3-ZARC'],
                            n_starts=1, auto=False, auto_L=False)
        assert 'V-K2-ZARC-L' in calls, calls
        assert not r['fits']['V-K2-ZARC-L'].get('skipped')
        assert r['fits']['V-K3-ZARC'].get('skipped') is True

        # 回滚 strict=0（旧口径 kk>=2）：同 K 的 -L 也被剪
        os.environ['BMDRT_PRUNE_STRICT'] = '0'
        calls.clear()
        r = fp.fit_spectrum(f, z.real, z.imag,
                            models=['V-K2-ZARC', 'V-K2-ZARC-L'],
                            n_starts=1, auto=False, auto_L=False)
        assert r['fits']['V-K2-ZARC-L'].get('skipped') is True
        assert 'V-K2-ZARC-L' not in calls, calls
    finally:
        fp.fit_one_cached = orig
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
