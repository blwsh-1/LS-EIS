# -*- coding: utf-8 -*-
"""电路驱动合成集生成器（离线研究，2026-12-20）。

与 `_ppt9.py` 的「9 条人工谱」不同：本脚本以 14 个电路（V 族 + PPT 转写 +
库缺口拓扑）为行，参数/频窗/噪声/感抗位置随机采样，输出可复现的 JSONL。
真值随每条记录保存（circuit_key / spec / params / fwin / noise / seed），
方便以后对「指纹路由 → 候选池」做离线评估；不涉及生产代码与真实数据。

规模：14 电路 × 10 变体 = 140 条。
输出：research/synth_bank/synth_140_20261220.jsonl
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

OUT = ROOT / 'research' / 'synth_bank' / 'synth_140_20261220.jsonl'

# (key, spec, 说明, L 策略)
# L 策略：'series'=主干串联 L；'arcRL'=弧内 L（挂在最后一个弧支路）；
#         'parallel'=与某 R 并联的 L（P39/P40 类感性支路）
CIRCUITS = [
    ('K1', 'R+(Q|R)', '单容抗弧', None),
    ('K2', 'R+(Q|R)+(Q|R)', '双容抗弧', None),
    ('K3', 'R+(Q|R)+(Q|R)+(Q|R)', '三容抗弧', None),
    ('K1W', 'R+(Q|R)+W', '单弧 + 半无限扩散', None),
    ('RW', 'R+W', '无弧直扩散', None),
    ('K1L', 'R+L+(Q|R)', '串联 L + 单弧', 'series'),
    ('arcRL', 'R+(Q|R)+(Q|(R+L))', '弧内感性支路（两弧）', 'arcRL'),
    ('arc3RL', 'R+(Q|R)+(Q|R)+(Q|(R+L))', '弧内感性支路（三弧）', 'arcRL'),
    ('nested1', 'R+(Q|(R+(Q|R)))', '两层嵌套梯形（库缺口 P27）', None),
    ('p03', 'R+(Q|(R+(R|Q)))', 'Ni-Co 腐蚀电路（库缺口 P03）', None),
    ('p39', 'R+(Q|(R+(L|R)))', '弧内并联 RL（库缺口 P39）', 'parallel'),
    ('p40', 'R+(Q|(R+(R|L)+(C|R)))', '弧内并联 RL + 并联 RC（P40）', 'parallel'),
    ('p3branch', 'R+(Q|(R+(Q|R))|(R+L))', '三支路（PPT P9）', 'parallel'),
    ('pads', 'R+(Q|(R+(Q|R|(R+L))))', '文献吸附模型（PPT P8）', 'parallel'),
]

FWINS = [(1e-2, 1e5), (1e-1, 1e5), (1e-2, 1e4), (1e-1, 1e6), (1.0, 1e5)]
NOISES = [0.003, 0.003, 0.006, 0.01]

# 真值-边界拒绝采样（2026-12-27 Track 0）：只约束 V 族。
# 原因：真值若贴着/越出模型 Q 下界，拟合必然顶界被硬门剔除，命中的
# 好模型会被 P 族替代（审计见 synth_truth_bounds_audit.py：S007/S029）。
_V_SPECS = ('R+(Q|R)', 'R+(Q|R)+(Q|R)', 'R+(Q|R)+(Q|R)+(Q|R)',
            'R+(Q|R)+W', 'R+L+(Q|R)')
_Q_MARGIN_LO = 3.0      # 真值 Q >= 3×Q_lo（修正下界 tau_lo/r_max）
_Q_MARGIN_HI = 0.3      # 真值 Q <= 0.3×Q_hi
_Q_REJECT_MAX = 100     # 重抽上限；仍不合格则保留最后一次并提示


def _truth_bounds_ok(spec, md, p, fmin, fmax):
    """V 族真值 Q 是否在（修正后的）有效窗内留足边界余量。

    修正口径：Q_lo = tau_lo / r_max（n=1 端最小包络），对应 Track 1；
    与现行生产 _register_vk 的 tau_lo**0.3/r_max 相比，防止真值被人工
    下界误删（旧口径下 S007 仅 1.11×、S029 0.80× 下界）。
    """
    if spec not in _V_SPECS:
        return True
    pn = list(md['param_names'])
    pv = np.array([float(p[nm]) for nm in pn], float)
    f = np.logspace(np.log10(fmin), np.log10(fmax), 61)
    w = 2 * np.pi * f
    z = md['z'](w, pv)
    w_min, w_max = float(np.min(w)), float(np.max(w))
    zmax = max(float(np.max(np.abs(z))), 1e-9)
    r_max, r_min = 10.0 * zmax, 0.01 * zmax
    tau_lo, tau_hi = 1.0 / w_max / 10.0, 10.0 / w_min
    q_lo = max(1e-12, tau_lo / r_max)
    q_hi = min(100.0, tau_hi / r_min)
    for nm in pn:
        if nm.startswith('Q'):
            q = float(p[nm])
            if not (_Q_MARGIN_LO * q_lo <= q <= _Q_MARGIN_HI * q_hi):
                return False
    return True


def _params_for(spec, l_mode, rng, fmin, fmax, variant):
    md = build_circuit(spec)
    pn = list(md['param_names'])
    p = {}
    Rs = float(10 ** rng.uniform(np.log10(3), np.log10(30)))
    p['Rs'] = Rs
    # 弧编号（Q1/n1/R1 …）
    ks = []
    for nm in pn:
        if nm.startswith('Q') and nm[1:].isdigit():
            ks.append(int(nm[1:]))
    ks = sorted(set(ks))
    lof, hif = np.log10(fmin), np.log10(fmax)
    # 弧峰位置：在窗内分层抽样，保证 K>=2 至少相隔 0.8 dec
    # 峰值留边：离 fmax 至少 ~2 dec（V-K* 的 Q 下界按 τ_lo^0.3/r_max 构造，
    # 高档 n 的高速弧贴 fmax 时真值 Q 会落到该下界之外，拟合必然失手）
    span_lo = lof + 0.25 * (hif - lof)
    span_hi = hif - 0.35 * (hif - lof)
    if ks:
        if len(ks) == 1:
            lf = [rng.uniform(span_lo, span_hi)]
        else:
            grid = np.linspace(span_lo, span_hi, 62)
            idx = np.sort(rng.choice(len(grid), size=len(ks), replace=False))
            # 保证间距 >= 0.8 dec
            for _ in range(50):
                lf = grid[idx]
                if np.all(np.diff(lf) >= 0.8):
                    break
                idx = np.sort(rng.choice(len(grid), size=len(ks),
                                         replace=False))
            lf = list(grid[idx])
            if not np.all(np.diff(lf) >= 0.8):
                lf = list(np.linspace(span_lo, span_hi, len(ks)))
        peaks = {}
        for i, lfv in zip(ks, lf):
            peaks[i] = 10 ** lfv
    for i in ks:
        fp = float(peaks[i])
        R = float(10 ** rng.uniform(np.log10(15), np.log10(500)))
        # 15% 概率压扁弧（n 0.42–0.58），其余 0.68–1.0
        if rng.random() < 0.15:
            n = float(rng.uniform(0.42, 0.58))
        else:
            n = float(rng.uniform(0.68, 1.0))
        Q = 1.0 / (R * (2 * np.pi * fp) ** n)
        p[f'R{i}'] = R
        p[f'n{i}'] = n
        p[f'Q{i}'] = Q
    # 没有配对 Q 的纯电阻（如 p03 的内层 R2、p39 的 R2、p40 的 R3）
    for nm in pn:
        if nm.startswith('R') and nm[1:].isdigit() and nm not in p:
            p[nm] = float(10 ** rng.uniform(np.log10(30), np.log10(400)))
    # 感抗：L1
    if l_mode and 'L1' in pn:
        if l_mode == 'series':
            # 主干串联 L：高频端 ωL 与 |Z| 可比（fc=R/(2πL) 接近/高于 fmax），
            # 弧峰仍须在感抗起势前可见 → fc 取 fmax 的 0.03–0.6 倍且 ≥5·fpeak
            fpk0 = peaks[ks[0]] if ks else np.sqrt(fmin * fmax)
            fc = max(fmax * float(rng.choice([0.03, 0.1, 0.3, 0.6])),
                     5.0 * fpk0)
            p['L1'] = float(p['R1'] / (2 * np.pi * fc))
        elif l_mode == 'arcRL':
            # L 挂在最高编号的弧（R/L 同支路）
            imax = max(ks)
            fpk = peaks[imax]
            fc = fpk * float(rng.choice([0.25, 0.5, 1.0, 1.0, 3.0, 10.0]))
            p['L1'] = float(p[f'R{imax}'] / (2 * np.pi * fc))
        elif l_mode == 'parallel':
            # 与 R2 并联（或与 R3 串联）：按结构决定 L 的相对弧峰
            fpk0 = peaks[ks[0]] if ks else np.sqrt(fmin * fmax)
            if spec.startswith('R+(Q|(R+(R|L)'):
                p['L1'] = float(p['R2'] / (2 * np.pi * fpk0 *
                                         float(rng.choice([1.0, 3.0, 10.0]))))
            elif spec.startswith('R+(Q|(R+(L|R)'):
                p['L1'] = float(p['R2'] / (2 * np.pi * fpk0 *
                                         float(rng.choice([0.25, 0.5, 1.0, 2.0]))))
            else:
                p['L1'] = float(p['R3'] / (2 * np.pi * fpk0 *
                                         float(rng.choice([0.25, 0.5, 1.0, 2.0, 5.0]))))
    if 'C1' in pn:
        fpk0 = peaks[ks[0]] if ks else np.sqrt(fmin * fmax)
        p['C1'] = float(1.0 / (2 * np.pi * fpk0 *
                               float(rng.choice([0.1, 0.3, 1.0])) * p['R3']))
    if 'sigma1' in pn:
        # W 在 fmin 处的特征阻抗 Rw = sigma/sqrt(2π fmin)，取 40–600 Ω
        Rw = float(10 ** rng.uniform(np.log10(40), np.log10(600)))
        p['sigma1'] = float(Rw * np.sqrt(2 * np.pi * fmin))
    # 未覆盖到的参数给个温和默认
    for nm in pn:
        if nm not in p:
            p[nm] = 1.0 if nm.startswith('n') else 100.0
    return md, p


def generate(out=None, seed=20261220):
    out = Path(out) if out else OUT
    rng = np.random.default_rng(seed)
    rows = []
    t0 = time.time()
    k = 0
    n_rej = 0
    for key, spec, desc, l_mode in CIRCUITS:
        for v in range(10):
            fmin, fmax = FWINS[int(rng.integers(len(FWINS)))]
            # V 族真值-边界拒绝采样：真值 Q 须离下界 ≥3×、离上界 ≤0.3×
            md = p = None
            for _attempt in range(_Q_REJECT_MAX + 1):
                md, p = _params_for(spec, l_mode, rng, fmin, fmax, v)
                if _truth_bounds_ok(spec, md, p, fmin, fmax):
                    break
                n_rej += 1
            else:
                print(f'WARN {key}_v{v}: truth bounds not satisfied after '
                      f'{_Q_REJECT_MAX} retries', flush=True)
            noise = float(NOISES[int(rng.integers(len(NOISES)))])
            seed = 20261220 + 100 * len(rows)
            npts = 61 if v % 4 else 41
            f = np.logspace(np.log10(fmin), np.log10(fmax), npts)
            pv = np.array([float(p[nm]) for nm in md['param_names']], float)
            z = md['z'](2 * np.pi * f, pv)
            if not np.all(np.isfinite(z)):
                continue
            r2 = np.random.default_rng(seed)
            z = z * (1 + noise * (r2.standard_normal(z.shape)
                                  + 1j * r2.standard_normal(z.shape)))
            k += 1
            rows.append(dict(
                id=f'S{k:03d}_{key}_v{v}', circuit=key, spec=spec,
                desc=desc, l_mode=l_mode, params={kk: float(vv) for kk, vv
                                                  in p.items()},
                fwin=[float(fmin), float(fmax)], noise=noise, npts=npts,
                seed=seed,
                f=[float(x) for x in f],
                zre=[float(x) for x in z.real],
                zim=[float(x) for x in z.imag],
            ))
        print(f'{key:9s} done ({len(rows)} rows, rej={n_rej}, '
              f'{time.time()-t0:.1f}s)', flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open('w', encoding='utf-8') as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + '\n')
    print('wrote', out, len(rows), 'rows', 'rejected', n_rej,
          f'{time.time()-t0:.1f}s')


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(
        description='生成合成谱语料（V 族 Q 真值边界拒绝采样）')
    ap.add_argument('--out', default=str(OUT),
                    help='输出 jsonl 路径（默认覆盖旧语料；新语料建议另起文件名）')
    ap.add_argument('--seed', type=int, default=20261220)
    a = ap.parse_args()
    generate(a.out, a.seed)
