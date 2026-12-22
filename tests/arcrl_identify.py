# -*- coding: utf-8 -*-
"""弧内 RL 识别能力验证（手动探针，不随 run_all 自动跑）。

对 9 类复杂谱形中「弧内 RL」形态（真值 R+(Q|R)+(Q|(R+L)) / 三弧版）合成谱，
把 L 调到 R/(2πL)=fc 低于弧峰 fp（0.25/0.5 倍），用 V+NA+P 混合池拟合，
看 P-arcRL / P-3arcRL 能否被选中，并对照：
  · fc/fp = 1.0（L 偏小，无可辨识回环 → 预期普通 V-K2-ZARC）；
  · 无 L 对照（不能误选 P-arcRL）；
  · oracle = 真值电路 CUSTOM 拟合的 rwp 下限。

用法（仓库根目录）：
    runtime/python.exe tests/arcrl_identify.py
结果写 tests/arcrl_identify_results.json，逐步落盘（每例之后 flush）。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

import fit_engine as fe                      # noqa: E402
from circuit_builder import build_circuit    # noqa: E402

NOISE = 0.003
SEED = 20261212
NPTS = 61
OUT = Path(__file__).resolve().parent / 'arcrl_identify_results.json'


def q_of(R, fp, n):
    return 1.0 / (R * (2 * np.pi * fp) ** n)


def l_of(R, fc):
    return R / (2 * np.pi * fc)


def synth(spec, params, fwin):
    md = build_circuit(spec)
    pv = [float(params[k]) for k in md['param_names']]
    f = np.logspace(np.log10(fwin[0]), np.log10(fwin[1]), NPTS)
    w = 2 * np.pi * f
    z = md['z'](w, pv)
    rng = np.random.default_rng(SEED)
    z = z * (1 + NOISE * (rng.standard_normal(z.shape)
                          + 1j * rng.standard_normal(z.shape)))
    return f, z, md, pv


def oracle_rwp(spec, f, z):
    w = 2 * np.pi * f
    had = 'CUSTOM' in fe.MODELS
    old = fe.MODELS.get('CUSTOM')
    try:
        fe.MODELS['CUSTOM'] = build_circuit(spec)
        oc = fe.fit_one(w, z, 'CUSTOM', n_starts=8, seed=5)
        return float(fe._resid_quality(oc['zmodel'], z)[1])
    finally:
        if had:
            fe.MODELS['CUSTOM'] = old
        else:
            fe.MODELS.pop('CUSTOM', None)


def case_two_arc(rs, R1, fp1, n1, R2, fp2, n2, fc, label):
    """R+(Q|R)+(Q|(R+L))，第二弧带支路内 RL；fc=R2/(2πL)。"""
    spec = 'R+(Q|R)+(Q|(R+L))'
    p = dict(Rs=rs, R1=R1, Q1=q_of(R1, fp1, n1), n1=n1,
             R2=R2, Q2=q_of(R2, fp2, n2), n2=n2, L1=l_of(R2, fc))
    return label, spec, p, (1e-2, 1e5)


def main():
    cases = []
    # #5 对勾型（2 弧）：fc/fp = 1.0 / 0.5 / 0.25
    for frac in (1.0, 0.5, 0.25):
        cases.append(case_two_arc(
            10.0, 300.0, 5.0, 0.92, 40.0, 400.0, 0.90, 400.0 * frac,
            f'case5_2arc_fc{frac:g}fp'))
    # 无 L 负对照（同两条弧）
    cases.append((
        'case5_noRL_negctl', 'R+(Q|R)+(Q|R)',
        dict(Rs=10.0, R1=300.0, Q1=q_of(300, 5, 0.92), n1=0.92,
             R2=40.0, Q2=q_of(40, 400, 0.90), n2=0.90),
        (1e-2, 1e5)))
    # #2 高频弧（12 Ω, 8 kHz）
    cases.append(case_two_arc(
        10.0, 250.0, 3.0, 0.90, 12.0, 8000.0, 0.85, 8000.0 * 0.25,
        'case2_2arc_fc0.25fp'))
    # #9 三弧（RL 放在高频弧 60 Ω, 20 kHz）
    spec3 = 'R+(Q|R)+(Q|R)+(Q|(R+L))'
    p3 = dict(Rs=8.0,
              R1=120.0, Q1=q_of(120, 2e3, 0.92), n1=0.92,
              R2=300.0, Q2=q_of(300, 30, 0.90), n2=0.90,
              R3=60.0, Q3=q_of(60, 2e4, 0.96), n3=0.96,
              L1=l_of(60, 2e4 * 0.25))
    cases.append(('case9_3arcRL_fc0.25fp', spec3, p3, (1e-2, 1e6)))

    pool = ['V', 'NA', 'P']
    out = []
    for label, spec, params, fwin in cases:
        f, z, md, pv = synth(spec, params, fwin)
        t0 = time.time()
        res = fe.fit_spectrum(f, z.real, z.imag, models=pool, auto=True)
        dt = time.time() - t0
        fits = res.get('fits') or {}
        ch = res.get('chosen')
        chr = fits.get(ch) or {}

        def rwp(m):
            v = (fits.get(m) or {}).get('rwp_w')
            return None if v is None else round(float(v), 4)

        rank = sorted(
            [(m, d.get('bic'), d.get('rwp_w')) for m, d in fits.items()
             if d.get('bic') is not None],
            key=lambda t: t[1])[:6]
        rank_txt = [(m, round(float(b), 1),
                     None if r is None else round(float(r), 3))
                    for m, b, r in rank]
        orc = oracle_rwp(spec, f, z)
        row = dict(label=label, spec=spec, f_peak=params.get('fp'),
                   true_L=params.get('L1'), chosen=ch,
                   chosen_rwp_w=rwp(ch), oracle_rwp=round(orc, 4),
                   chosen_bic=(None if chr.get('bic') is None
                               else round(float(chr['bic']), 1)),
                   chosen_params=chr.get('params'),
                   max_im_z=round(float(np.max(z.imag)), 2),
                   f_max_im=round(float(f[int(np.argmax(z.imag))]), 2),
                   top6=rank_txt, secs=round(dt, 1),
                   reason=str((res.get('dec') or {}).get('reason'))[:220])
        out.append(row)
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                       encoding='utf-8')
        print(f'== {label}  chosen={ch}  rwp={rwp(ch)}  oracle={orc:.4f}  '
              f'maxImZ={row["max_im_z"]:.2f}  {dt:.1f}s', flush=True)
        print('   rank:', rank_txt, flush=True)
        if isinstance(chr.get('params'), dict):
            pp = {k: round(v, 5) if isinstance(v, float) else v
                  for k, v in chr['params'].items()}
            print('   params:', pp, flush=True)
        print('   reason:', row['reason'], flush=True)


if __name__ == '__main__':
    main()
