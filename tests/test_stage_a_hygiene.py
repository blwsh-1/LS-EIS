# -*- coding: utf-8 -*-
"""Stage A 注册卫生（2026-12-27）测试。

覆盖（均不改变 AUTO 默认判决；X 仍不在 AUTO 池）：
1. X 普通弧 Q 下界与 V 族 Track 1 同口径：默认 tau_lo/r_max；
   BMDRT_V_Q_ENV_EXP=0.3 可回旧口径；
2. X-RSER-K1-ZARC-{W,Ws,Wo} 与 N-nested1-{W,Ws,Wo} 同电路：注册元数据
   equivalent_of 指向 N 规范名；候选池 extra 去重归一，不重复计数；
3. X 族 chosen 也受替代/多起点保护（frac_best<0.5 且非 X 近亲 ΔBIC<50
   → state B，surrogate.family='X'）；ΔBIC 足够大时不误伤；
4. X 族 chosen + 独立证据提示低频窗口不足（-Im 峰贴 f_min）→ state B，
   x_window_risk=True；无独立证据时保持原判；
5. X 显示标签不再声称「弧内扩散」机理，改为「特殊连接」数学结构表述。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'app' / 'panel'), str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import fit_decide as fd
import fit_models as fm
import fit_route as fr


def test_x_q_lower_bound_synced_with_v():
    md = fm.MODELS['X-PALL-K2-ZARC-W']   # K=2：Q1 是普通弧，特殊弧 Q2 不受此约束
    f = np.logspace(0, 5, 61)
    z = np.full_like(f, 200.0 + 0j)
    w = 2 * np.pi * f
    w_max = float(np.max(w))
    zmax = float(np.max(np.abs(z)))
    r_max = 10.0 * zmax
    tau_lo = 1.0 / w_max / 10.0
    old = os.environ.get('BMDRT_V_Q_ENV_EXP')
    try:
        os.environ.pop('BMDRT_V_Q_ENV_EXP', None)
        lo, hi = md['bounds'](w, z)
        q_lo = dict(zip(md['param_names'], lo))['Q1']
        assert np.isclose(q_lo, tau_lo / r_max, rtol=1e-9), (q_lo, tau_lo / r_max)
        os.environ['BMDRT_V_Q_ENV_EXP'] = '0.3'
        lo0, hi0 = md['bounds'](w, z)
        q_lo0 = dict(zip(md['param_names'], lo0))['Q1']
        assert np.isclose(q_lo0, tau_lo ** 0.3 / r_max, rtol=1e-9), q_lo0
        assert q_lo0 > q_lo * 1e3, (q_lo0, q_lo)
    finally:
        if old is None:
            os.environ.pop('BMDRT_V_Q_ENV_EXP', None)
        else:
            os.environ['BMDRT_V_Q_ENV_EXP'] = old


def test_x_duplicate_alias_registration_and_pool_dedupe():
    for d in ('W', 'Ws', 'Wo'):
        al = f'X-RSER-K1-ZARC-{d}'
        cn = f'N-nested1-{d}'
        md = fm.MODELS[al]
        assert md.get('equivalent_of') == cn, (al, md.get('equivalent_of'))
        assert fm.canonical_model_name(al) == cn
        assert fm.is_duplicate_alias(al) and not fm.is_duplicate_alias(cn)
    # 非 K1 RSER 不是重复（K2 有普通 ZARC 前置弧）
    assert not fm.MODELS['X-RSER-K2-ZARC-W'].get('equivalent_of')
    assert fm.canonical_model_name('V-K1-ZARC') == 'V-K1-ZARC'
    # 36 个 X 注册不变，别名只 3 个
    xs = [m for m in fm.MODELS if m.startswith('X-')]
    assert len(xs) == 36, len(xs)
    assert sum(1 for m in xs if fm.is_duplicate_alias(m)) == 3
    # 候选池 extra 含别名 → 归一到 N 规范名且只出现一次
    pool, b1, b2 = fr.escalation_batches(extra=['X-RSER-K1-ZARC-W'])
    assert 'X-RSER-K1-ZARC-W' not in pool and 'X-RSER-K1-ZARC-W' not in b1
    assert pool.count('N-nested1-W') == 1, pool
    assert 'N-nested1-W' in b1 and 'N-nested1-W' not in b2
    pool2 = fr.escalation_pool(extra=['X-RSER-K1-ZARC-Ws'])
    assert 'X-RSER-K1-ZARC-Ws' not in pool2
    assert pool2.count('N-nested1-Ws') == 1, pool2


def _row(m, bic, verdict='可用'):
    return dict(model=m, value=bic, metric='BIC', verdict=verdict)


def _x_dec(fb=0.25, alt='N-nested1-W', bic_ch=-1237.0, bic_alt=-1225.0):
    return dict(
        chosen='X-QSER-K1-ZARC-W', winner='X-QSER-K1-ZARC-W',
        ranking=[_row('X-QSER-K1-ZARC-W', bic_ch, '采纳'),
                 _row(alt, bic_alt, '候选')],
        gates={'X-QSER-K1-ZARC-W': dict(hard=[], frac_best=fb),
               alt: dict(hard=[], frac_best=1.0)})


def test_x_surrogate_guard_demotes_a():
    old = os.environ.pop('BMDRT_P_SURROGATE_GUARD', None)
    try:
        r = fd.result_state(_x_dec())
        assert r['state'] == 'B', r
        s = r['surrogate']
        assert s and s['family'] == 'X' and s['alt'] == 'N-nested1-W', s
        assert 'X 族特殊连接拟合' in r['state_note'], r['state_note']
        assert '最佳非 X 可用候选' in r['state_note']
        assert '反应机理' in r['state_note']
        assert r['x_window_risk'] is False
        # ΔBIC 差距 ≥50（chosen 明显更好）不触发 surrogate
        r2 = fd.result_state(_x_dec(bic_alt=-1170.0))   # 差 67 ≥ 50
        assert r2['state'] == 'A', r2
        assert r2['surrogate'] is None
        assert '唯一可采纳' in r2['state_note']
    finally:
        if old is None:
            os.environ.pop('BMDRT_P_SURROGATE_GUARD', None)
        else:
            os.environ['BMDRT_P_SURROGATE_GUARD'] = old


def test_x_window_guard_demotes_a():
    # 构造 -Im Z 峰值贴最低频点的谱（window_evidence insufficient=True）
    f = np.logspace(-1, 5, 30)
    y = np.concatenate([[10.0], np.linspace(5.0, 0.1, 29)])
    zre = np.linspace(100.0, 10.0, 30)
    z = zre - 1j * y
    dec = dict(
        chosen='X-QSER-K1-ZARC-W', winner='X-QSER-K1-ZARC-W',
        ranking=[_row('X-QSER-K1-ZARC-W', -1237.0, '采纳')],
        gates={'X-QSER-K1-ZARC-W': dict(hard=[], frac_best=1.0)})
    r0 = fd.result_state(dec)
    assert r0['state'] == 'A', r0          # 无独立 f/z 证据不降级
    assert r0['x_window_risk'] is False
    r1 = fd.result_state(dec, f, z)
    assert r1['state'] == 'B', r1
    assert r1['x_window_risk'] is True
    assert '低频窗口不足' in r1['state_note'], r1['state_note']
    assert '反应机理' in r1['state_note']
    # 同样的谱若 chosen 是 P 族：窗口 guard 不作用于 P
    dec_p = dict(
        chosen='P-arcRL', winner='P-arcRL',
        ranking=[_row('P-arcRL', -1200.0, '采纳')],
        gates={'P-arcRL': dict(hard=[], frac_best=1.0)})
    rp = fd.result_state(dec_p, f, z)
    assert rp['state'] == 'A', rp
    assert rp['x_window_risk'] is False


def test_x_label_is_structural_not_mechanism():
    lab = fm.FAMILY_LABELS['X']
    assert '弧内扩散' not in lab, lab
    assert '特殊连接' in lab, lab
    assert fm.FAMILY_CN['X'] == 'X 特殊连接（数学结构）'
    js = (_ROOT / 'app' / 'panel' / 'panel.js').read_text(encoding='utf-8')
    assert "X 特殊连接结构（数学连接形式，不是反应机理）" in js
    assert 'equivalent_of' in js and '去重' in js
