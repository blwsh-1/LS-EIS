# -*- coding: utf-8 -*-
"""Rs 高频参考偏差门（>25% 硬剔）影响评估（只读研究，不改默认行为）。

背景：fit_decide.decide 用 rs_hf=median(Re z[-3:]) 当参考，模型 Rs 与它偏差
>25% 就硬剔整个候选。强感抗高频端 Re z 被 ωL 抬高时 rs_hf 偏大，正确模型
（如含串联 L 的 V-K1-ZARC-L）会被整池剔掉——9 条 PPT 合成谱里的 #8 即此例。

方法（零额外拟合成本）：
  对 9 条 PPT 复杂谱（与 D:/bmdrt_fit/tools/_ppt9.py 同参数/同噪声种子），
  每条只跑一次 fit_spectrum(models=['V'])，拿到全部候选 fits 后，用**同一份
  fits** 调两次 decide：
    A. 基线：RS_DEV_HARD=25（现状）
    B. 降级：RS_DEV_HARD=1e9（Rs 偏差只告警、不硬剔）
  比较 chosen / rwp_w / state 变化，并列出被 Rs 门拦下但其余门都放行的候选。

输出：research/reports/rs_gate_impact_2026-12-20.json
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

import fit_engine as fe                    # noqa: E402
import fit_decide as fd                    # noqa: E402
from circuit_builder import build_circuit  # noqa: E402
from fit_models import FALLBACK, _fallback_for, _k_of, expand_models  # noqa: E402

NOISE = 0.003
SEED = 20261212
OUT = ROOT / 'research' / 'reports' / 'rs_gate_impact_2026-12-20.json'


def q_of(R, fp, n):
    return 1.0 / (R * (2 * np.pi * fp) ** n)


def l_of(R, f_cross):
    return R / (2 * np.pi * f_cross)


CASES = [
    dict(name='1 单容抗弧（p2）', spec='R+(Q|R)', fwin=(1e-2, 1e5),
         params=dict(Rs=10.0, R1=300.0, Q1=q_of(300, 10, 0.88), n1=0.88)),
    dict(name='2 弧+高频感抗弧（p5）', spec='R+(Q|R)+(Q|(R+L))', fwin=(1e-2, 1e5),
         params=dict(Rs=10.0, R1=250.0, Q1=q_of(250, 3, 0.90), n1=0.90,
                     R2=12.0, Q2=q_of(12, 8e3, 0.85), n2=0.85,
                     L1=l_of(12, 8e4))),
    dict(name='3 三弧+高频感抗（p10）', spec='R+(Q|R)+(Q|R)+(Q|(R+L))',
         fwin=(1e-2, 1e5),
         params=dict(Rs=8.0, R1=80.0, Q1=q_of(80, 5e3, 0.95), n1=0.95,
                     R2=150.0, Q2=q_of(150, 60, 0.92), n2=0.92,
                     R3=400.0, Q3=q_of(400, 0.8, 0.88), n3=0.88,
                     L1=l_of(10, 5e4))),
    dict(name='4 圆弧不全（p13）', spec='R+(Q|R)', fwin=(1.0, 1e5),
         params=dict(Rs=10.0, R1=600.0, Q1=q_of(600, 0.02, 0.90), n1=0.90)),
    dict(name='5 对勾型（p15）', spec='R+(Q|R)+(Q|(R+L))', fwin=(1e-2, 1e5),
         params=dict(Rs=10.0, R1=300.0, Q1=q_of(300, 5, 0.92), n1=0.92,
                     R2=40.0, Q2=q_of(40, 400, 0.90), n2=0.90,
                     L1=l_of(40, 4e3))),
    dict(name='6 类直线（p20）', spec='R+W', fwin=(1e-2, 1e5),
         params=dict(Rs=20.0, sigma1=60.0)),
    dict(name='7 奇异容抗弧（p24）', spec='R+(Q|R)+(Q|R)', fwin=(1e-2, 1e5),
         params=dict(Rs=10.0, R1=250.0, Q1=q_of(250, 30, 0.42), n1=0.42,
                     R2=300.0, Q2=q_of(300, 2, 0.40), n2=0.40)),
    dict(name='8 奇异感抗弧（p35）', spec='R+L+(Q|R)', fwin=(1e-2, 1e6),
         params=dict(Rs=10.0, L1=2e-4, R1=350.0, Q1=q_of(350, 20, 0.90),
                     n1=0.90)),
    dict(name='9 复杂螺旋（p42）', spec='R+(Q|R)+(Q|R)+(Q|(R+L))',
         fwin=(1e-2, 1e6),
         params=dict(Rs=8.0, R1=60.0, Q1=q_of(60, 2e4, 0.96), n1=0.96,
                     R2=120.0, Q2=q_of(120, 2e3, 0.92), n2=0.92,
                     R3=300.0, Q3=q_of(300, 30, 0.90), n3=0.90,
                     L1=l_of(20, 1e5))),
]


def synth(spec, params, fwin):
    md = build_circuit(spec)
    p = np.array([float(params[n]) for n in md['param_names']], float)
    f = np.logspace(np.log10(fwin[0]), np.log10(fwin[1]), 61)
    z = md['z'](2 * np.pi * f, p)
    rng = np.random.default_rng(SEED)
    z = z * (1 + NOISE * (rng.standard_normal(z.shape)
                          + 1j * rng.standard_normal(z.shape)))
    return f, z


def _fallback():
    base = expand_models(['V'])
    fb = _fallback_for(base)
    if fb == FALLBACK and all(m.startswith('V-K') for m in base):
        fb = min(base, key=lambda m: (_k_of(m) or 99, len(m)))
    return fb


def _chosen_rwp(fits, m):
    if not m or m not in fits:
        return None
    v = fits[m].get('rwp_w')
    return None if v is None else round(float(v), 4)


def _decide(fits, z, f, f_peak, fb):
    return fd.decide(fits, z, f_peak=f_peak, fallback=fb, f=f,
                     allow_extrapolate=False, style='bmdrt')


def run():
    fb = _fallback()
    rows = []
    for c in CASES:
        f, z = synth(c['spec'], c['params'], c['fwin'])
        t0 = time.time()
        out = fe.fit_spectrum(f, z.real, z.imag, models=['V'], auto=True)
        secs = time.time() - t0
        fits, zz, fp = out['fits'], out['z'], out['f_peak']
        base = out['dec']
        gates0 = base.get('gates') or {}
        # 被 Rs 门拦下、且其它硬门没有拦的候选
        rs_only = []
        for m, dg in gates0.items():
            hard = list(dg.get('hard') or [])
            if any('Rs 偏差' in h for h in hard):
                others = [h for h in hard if 'Rs 偏差' not in h]
                rs_only.append(dict(model=m, rs_hard=[h for h in hard
                                                      if 'Rs 偏差' in h],
                                    other_hard=others,
                                    rwp_w=_chosen_rwp(fits, m),
                                    bic=round(float(fits[m]['bic']), 2)))
        rs_only.sort(key=lambda d: (d['bic'] if d['bic'] is not None else 1e99))
        # 降级：同一份 fits 重新判决（只改 Rs 硬门阈值）
        old = fd.RS_DEV_HARD
        fd.RS_DEV_HARD = 1e9
        try:
            dec_b = _decide(fits, zz, out['f'], fp, fb)
        finally:
            fd.RS_DEV_HARD = old
        ch0, ch1 = base.get('chosen'), dec_b.get('chosen')
        r0, r1 = _chosen_rwp(fits, ch0), _chosen_rwp(fits, ch1)
        row = dict(
            name=c['name'], spec=c['spec'], fwin=c['fwin'], secs=round(secs, 1),
            base=dict(chosen=ch0, rwp_w=r0, state=base.get('state'),
                      adopt=base.get('adopt')),
            relaxed=dict(chosen=ch1, rwp_w=r1, state=dec_b.get('state'),
                         adopt=dec_b.get('adopt')),
            changed=(ch0 != ch1),
            rs_blocked=rs_only,
        )
        rows.append(row)
        flag = 'CHANGED' if ch0 != ch1 else 'same'
        print(f"[{flag}] {c['name']}: base={ch0} rwp={r0} -> relaxed={ch1} "
              f"rwp={r1} (rs_blocked={len(rs_only)}, {secs:.1f}s)", flush=True)
        for d in rs_only[:4]:
            print('        rs-blocked:', d['model'], 'rwp=', d['rwp_w'],
                  'other_hard=', d['other_hard'][:2], flush=True)
    payload = dict(generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                   noise=NOISE, seed=SEED, n_cases=len(CASES), rows=rows)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print('wrote', OUT)


if __name__ == '__main__':
    run()
