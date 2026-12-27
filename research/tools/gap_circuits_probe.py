# -*- coding: utf-8 -*-
"""缺口电路覆盖探针（离线研究，2026-12-20）。

对 PPT 转写中「库内没有同构模型」的 7 条电路各生成 1 条合成谱（0.3% 噪声），
用当前混合池 V+NA+P（33 模型）拟合，记录 chosen / state / rwp_w 与噪声底的
比值，用来量化「库缺口」是否真的导致拟合质量明显下降，为是否补库提供依据。

不修改生产代码与模型库。
输出：research/synth_bank/gap_probe_20261220.json
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

from circuit_builder import build_circuit  # noqa: E402
import fit_engine as fe                    # noqa: E402
import fit_models as fm                    # noqa: E402

OUT = ROOT / 'research' / 'synth_bank' / 'gap_probe_20261220.json'
FMIN, FMAX = 0.1, 1e5
NOISE = 0.003
SEED0 = 20261220


def _q(R, fp, n):
    return 1.0 / (R * (2 * np.pi * fp) ** n)


def _c(R, fp):
    return 1.0 / (2 * np.pi * fp * R)


def _l(R, fc):
    return R / (2 * np.pi * fc)


def _w_amp(amp_freq, freq):
    """W 阻抗幅值 |Z|=sigma/sqrt(2πf)（Z=sigma/sqrt(jω)）。"""
    return amp_freq * np.sqrt(2 * np.pi * freq)


# (key, id, spec, desc, params)  —— 参数按 build_circuit 的 param_names 给出
CASES = [
    ('p18b', 'G01_p18b', 'R+(Q|(R+W+(Q|R)))',
     '涂层模型：Qf∥(Rf+W+(Qdl∥Rct))，W 串在中间',
     dict(Rs=10.0, R1=200.0, n1=0.92, Q1=_q(200, 20, 0.92),
          sigma1=_w_amp(120, FMIN), R2=80.0, n2=0.88, Q2=_q(80, 2000, 0.88))),
    ('p32', 'G02_p32', 'R|(R+(C|R))',
     '钝化小孔腐蚀：Rf∥(R0+(Ca∥Ra))',
     dict(Rs=100.0, R1=30.0, C1=_c(300, 20), R2=300.0)),
    ('p33', 'G03_p33', 'R+(C|R)+(R|W)',
     '文献带数值电路：R1+(R2∥C3)+(R4∥W)',
     dict(Rs=100.0, C1=0.8e-6, R1=200.0, R2=500.0, sigma1=2500.0)),
    ('p44a', 'G04_p44a', 'R+((C|R)|(C|R))+(C|R)+W',
     '双弧互相并联 + 吸附弧 + W',
     dict(Rs=10.0, C1=_c(200, 10), R1=200.0, C2=_c(80, 500), R2=80.0,
          C3=_c(150, 3000), R3=150.0, sigma1=_w_amp(120, FMIN))),
    ('p44b', 'G05_p44b', 'R+(((C|R)|(C|R))+(C|R))|(L|R)',
     '主干弧网络 ∥ (L∥RL)',
     dict(Rs=10.0, C1=_c(200, 10), R1=200.0, C2=_c(80, 500), R2=80.0,
          C3=_c(150, 3000), R3=150.0, L1=_l(100, 3), R4=100.0)),
    ('p39', 'G06_p39', 'R+(Q|(R+(L|R)))',
     '弧内并联 RL：R+(Q|(R+(L∥R)))',
     dict(Rs=10.0, Q1=_q(80, 30, 0.9), n1=0.9, R1=80.0,
          L1=_l(60, 10), R2=60.0)),
    ('p40', 'G07_p40', 'R+(Q|(R+(R|L)+(C|R)))',
     '弧内并联 RL + 并联 RC',
     dict(Rs=10.0, Q1=_q(200, 10, 0.9), n1=0.9, R1=200.0,
          R2=80.0, L1=_l(80, 3), C1=_c(100, 3000), R3=100.0)),
    # ---- 2026-12-20 扩到 20 条唯一缺口：第三/四轮转写新增 13 条 ----
    ('p25', 'G08_p25', 'R+(Q|(R+L))',
     '单弧 + 弧内串联 L（P-arcRL 最小形态）',
     dict(Rs=10.0, Q1=_q(200, 20, 0.9), n1=0.9, R1=200.0, L1=_l(200, 5))),
    ('p41', 'G09_p41', 'R+(Q|R)+(Q|R)+(L|R)',
     '末端 L∥R 并联支路',
     dict(Rs=10.0, Q1=_q(200, 10, 0.92), n1=0.92, R1=200.0,
          Q2=_q(80, 500, 0.88), n2=0.88, R2=80.0, L1=_l(60, 100), R3=60.0)),
    ('p45a', 'G10_p45a', 'R+(Q|((R|(R+L))+(Q|R)))',
     '弧内 R∥(R+L) + 内层弧（p45 图a）',
     dict(Rs=10.0, Q1=_q(180, 5, 0.9), n1=0.9, R1=200.0, R2=100.0,
          L1=_l(100, 5), Q2=_q(120, 2000, 0.85), n2=0.85, R3=120.0)),
    ('p45d', 'G11_p45d', 'R+(Q|(R+W))+(Q|(R+W))',
     '两弧各自弧内 W（p45 图d）',
     dict(Rs=10.0, Q1=_q(150, 15, 0.92), n1=0.92, R1=150.0,
          sigma1=_w_amp(200, FMIN), Q2=_q(80, 1000, 0.88), n2=0.88,
          R2=80.0, sigma2=_w_amp(500, FMIN))),
    ('p28_1', 'G12_p28_1', 'R+(Q|(R+(Q|(R+(L|R)))))',
     '两层嵌套 + 末层 L∥R（p28 图1/4）',
     dict(Rs=10.0, Q1=_q(250, 8, 0.92), n1=0.92, R1=250.0,
          Q2=_q(100, 800, 0.88), n2=0.88, R2=100.0, L1=_l(50, 200), R3=50.0)),
    ('p28_2', 'G13_p28_2', 'R+(Q|(R+(Q|(R+(Q|(R+(L|R)))))))',
     '三层嵌套 + 末层 L∥R（p28 图2）',
     dict(Rs=10.0, Q1=_q(300, 5, 0.92), n1=0.92, R1=300.0,
          Q2=_q(120, 500, 0.9), n2=0.9, R2=120.0, Q3=_q(60, 5000, 0.88),
          n3=0.88, R3=60.0, L1=_l(40, 1000), R4=40.0)),
    ('p28_3', 'G14_p28_3', 'R+(Q|R)+(Q|(R+(Q|(R+(L|R)))))',
     '单弧 + 两层嵌套 + 末层 L∥R（p28 图3）',
     dict(Rs=10.0, Q1=_q(200, 10, 0.92), n1=0.92, R1=200.0,
          Q2=_q(120, 300, 0.88), n2=0.88, R2=120.0, Q3=_q(60, 5000, 0.85),
          n3=0.85, R3=60.0, L1=_l(40, 1000), R4=40.0)),
    ('p06', 'G15_p06', 'R+(Q|((R|(R+L))+(C|R)))',
     'CPE ∥ [(R∥(R+L)) + (C∥R)]（p6 Fig.a）',
     dict(Rs=10.0, Q1=_q(300, 3, 0.9), n1=0.9, R1=200.0, R2=100.0,
          L1=_l(100, 5), C1=_c(300, 30), R3=300.0)),
    ('p19', 'G16_p19', 'R+R+(Q|C|(R+(R|C)))',
     '多支路：Q ∥ C ∥ (R+(R∥C))（p19）',
     dict(Rs=10.0, R1=50.0, Q1=_q(200, 80, 0.9), n1=0.9, C1=2e-6,
          R2=150.0, R3=200.0, C2=_c(200, 3000))),
    ('p48c', 'G17_p48c', 'R+(Q|R)+(Q|(R|(R+L)))',
     '两弧串联，第二弧 Q∥(R∥(R+L))（p48 图C）',
     dict(Rs=10.0, Q1=_q(200, 10, 0.92), n1=0.92, R1=200.0,
          Q2=_q(120, 1000, 0.88), n2=0.88, R2=150.0, R3=80.0, L1=_l(80, 5))),
    ('p48d', 'G18_p48d', 'R+(Q|(R|(R+L)))',
     '单弧 Q∥(R∥(R+L))（p48 图D）',
     dict(Rs=10.0, Q1=_q(120, 1000, 0.88), n1=0.88, R1=150.0,
          R2=80.0, L1=_l(80, 5))),
    ('p50e', 'G19_p50e', 'R+(C|(R+(C|R)))',
     '理想 C 两层嵌套：Cf∥(Rf+(Ca∥Ra))（p50 e/f）',
     dict(Rs=10.0, C1=_c(300, 10), R1=300.0, C2=_c(100, 2000), R2=100.0)),
    ('p51g', 'G20_p51g', 'R+(C|(R+(C|(R+(C|R))|(R+L))))',
     '理想 C 嵌套 + 末层 L 串联支路（p51 g）',
     dict(Rs=10.0, C1=_c(250, 5), R1=250.0, C2=1e-6, R2=150.0,
          C3=_c(120, 3000), R3=120.0, R4=80.0, L1=_l(80, 5))),
]


def _union():
    fams = fm.FAMILY_MODELS
    return list(dict.fromkeys(list(fams['V']) + list(fams['NA']) + list(fams['P'])))


def synth(spec, params, seed):
    md = build_circuit(spec)
    pn = md['param_names']
    missing = [k for k in pn if k not in params]
    if missing:
        raise KeyError(f'{spec}: missing params {missing}')
    f = np.logspace(np.log10(FMIN), np.log10(FMAX), 61)
    pv = np.array([params[k] for k in pn], float)
    z = md['z'](2 * np.pi * f, pv)
    rng = np.random.default_rng(seed)
    zn = z * (1 + NOISE * (rng.standard_normal(z.shape)
                           + 1j * rng.standard_normal(z.shape)))
    return md, pn, f, z, zn


def run():
    union = _union()
    print('union', len(union), flush=True)
    out = {}
    if OUT.exists():
        try:
            out = json.loads(OUT.read_text(encoding='utf-8'))
        except Exception:
            out = {}
    for i, (key, cid, spec, desc, params) in enumerate(CASES):
        if cid in out:
            continue
        t0 = time.time()
        md, pn, f, zclean, zn = synth(spec, params, SEED0 + i)
        try:
            res = fe.fit_spectrum(f, zn.real, zn.imag, models=union, auto=True)
            fits = {}
            for m, d in (res.get('fits') or {}).items():
                if d.get('skipped'):
                    continue
                g = ((res.get('dec', {}).get('gates') or {}).get(m) or {})
                fits[m] = dict(
                    rwp_w=(round(float(d['rwp_w']), 4)
                           if d.get('rwp_w') is not None else None),
                    rwp=(round(float(d['rwp']), 4)
                         if d.get('rwp') is not None else None),
                    bic=(round(float(d['bic']), 2)
                         if d.get('bic') is not None else None),
                    hard=list(g.get('hard') or []))
            chosen = res.get('chosen')
            cw = (fits.get(chosen) or {}).get('rwp_w') if chosen else None
            mins = sorted((v['rwp_w'] for v in fits.values()
                           if v.get('rwp_w') is not None))
            best = mins[0] if mins else None
            entry = dict(id=cid, key=key, spec=spec, desc=desc, noise=NOISE,
                         fwin=[FMIN, FMAX], params={k: float(v) for k, v
                                                     in params.items()},
                         chosen=chosen,
                         state=(res.get('dec') or {}).get('state'),
                         state_label=(res.get('dec') or {}).get('state_label'),
                         rwp_w_chosen=cw, rwp_w_best=best,
                         ratio_chosen_noise=(round(cw / (NOISE * 100), 2)
                                             if cw is not None else None),
                         reason=str((res.get('dec') or {}).get('reason') or '')[:300],
                         secs=round(time.time() - t0, 1), fits=fits)
        except Exception as e:
            entry = dict(id=cid, key=key, spec=spec, desc=desc,
                         error=f'{type(e).__name__}: {e}',
                         secs=round(time.time() - t0, 1), fits={})
        out[cid] = entry
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                       encoding='utf-8')
        print(f"{cid}: chosen={entry.get('chosen')} state={entry.get('state')} "
              f"rwp_w={entry.get('rwp_w_chosen')} best={entry.get('rwp_w_best')} "
              f"({entry['secs']}s) [{len(out)}/{len(CASES)}]", flush=True)


if __name__ == '__main__':
    run()
