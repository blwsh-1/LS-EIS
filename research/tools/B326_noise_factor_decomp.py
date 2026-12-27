# -*- coding: utf-8 -*-
"""噪声口径 2x2 因子分解（只读）：把「sigma 估计方法」与「实虚部方差处理」
两个因子隔离开，避免把标签差异笼统归因于 robust vs rms。

审核意见（2026-12-14）：`B326_data_quality_probe.py` 的 robust 路径用了
`equal_var=True`，实际只取 2*sigma_re^2、丢弃了 sigma_im_robust；而 rms 路径
用 sigma_re^2+sigma_im^2。因此两条路径同时改变了两个因子，原来的对比不自洽。

本脚本对同一批谱跑 2x2：

  sigma 方法   x   方差处理
  ----------       ---------------------------
  robust           equal_var : 2*sigma_re^2
  rms              split     : sigma_re^2+sigma_im^2

还补一列 split 但用 robust 的 sigma，用来判断"误标 6 条"主因是曲率偏差
（sigma 尺度）还是方差处理。

用法：python B326_noise_factor_decomp.py
输出：B326_noise_factor_decomp.json
"""
import json
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = r'C:/Users/chiyu/AppData/Local/ls_fit/workspace/state.json'
BENCH = os.path.join(os.path.dirname(HERE), 'reports', 'bench_101_gatefix.json')
OUT = os.path.join(HERE, 'B326_noise_factor_decomp.json')

FLOOR = 1.3
OK = 3.0
MIN_POINTS = 15
MIN_DEC = 1.0


def residual(x, y):
    if len(x) < MIN_POINTS or (x[-1] - x[0]) < MIN_DEC:
        return None
    r = []
    for i in range(1, len(x) - 1):
        lo, hi = max(0, i - 2), min(len(x), i + 3)
        if hi - lo < 5:
            continue
        try:
            c = np.polyfit(x[lo:hi], y[lo:hi], 2)
        except Exception:
            continue
        r.append(y[i] - np.polyval(c, x[i]))
    return np.asarray(r, float) if len(r) > 2 else None


def two_sigmas(x, y):
    r = residual(x, y)
    if r is None:
        return None, None
    return (float(np.median(np.abs(r)) * 1.4826), float(np.std(r, ddof=1)))


def noise(az, s_re, s_im, equal_var):
    """equal_var=True: 2*s_re^2（沿用提案原式）；False: s_re^2+s_im^2。"""
    if s_re is None:
        return None
    num = 2.0 * s_re ** 2 if (equal_var or s_im is None) else s_re ** 2 + s_im ** 2
    return float(100.0 * np.sqrt(np.mean(num / np.maximum(az, 1e-300) ** 2)))


def label(ratio):
    if ratio is None:
        return 'unknown'
    if ratio <= FLOOR:
        return 'at_noise_floor'
    if ratio <= OK:
        return 'ok'
    return 'above_noise_floor'


VARIANTS = [
    # (name, sigma_kind, equal_var)
    ('robust_eq', 'robust', True),    # 提案 v1 原写法
    ('robust_split', 'robust', False),
    ('rms_eq', 'rms', True),
    ('rms_split', 'rms', False),      # 与 rwp_w 同口径 + 分列方差
]


def main():
    st = json.load(open(STATE, encoding='utf-8'))['spectra']
    bench = {r['tag']: r for r in
             json.load(open(BENCH, encoding='utf-8'))['results']}

    rows = []
    for sid, sp in st.items():
        if not sp.get('f'):
            continue
        f = np.asarray(sp['f'], float)
        zre = np.asarray(sp['zre'], float)
        zim = np.asarray(sp['zim'], float)
        o = np.argsort(f)
        x = np.log10(f[o])
        rob_re, rms_re = two_sigmas(x, zre[o])
        rob_im, rms_im = two_sigmas(x, zim[o])
        az = np.abs(zre + 1j * zim)
        rwp = (bench.get(sid) or {}).get('rwp_w')

        rec = dict(id=sid, median_abs_z=float(np.median(az)), rwp_w=rwp,
                   sigma_re_robust=rob_re, sigma_im_robust=rob_im,
                   sigma_re_rms=rms_re, sigma_im_rms=rms_im)
        for name, kind, eq in VARIANTS:
            s_re = rob_re if kind == 'robust' else rms_re
            s_im = rob_im if kind == 'robust' else rms_im
            nz = noise(az, s_re, s_im, eq)
            ratio = (rwp / nz) if (nz and nz > 0 and rwp is not None) else None
            rec['noise_' + name] = nz
            rec['ratio_' + name] = ratio
            rec['label_' + name] = label(ratio)
        rows.append(rec)
    rows.sort(key=lambda r: r['median_abs_z'])

    low = [r for r in rows if r['median_abs_z'] < 1.0]
    ohm = [r for r in rows if r['median_abs_z'] >= 1.0]

    def tally(group):
        out = {}
        for name, _, _ in VARIANTS:
            out[name] = dict(
                labels={},
                floor=[r['id'] for r in group
                       if r['label_' + name] == 'at_noise_floor'],
            )
            for r in group:
                lb = r['label_' + name]
                out[name]['labels'][lb] = out[name]['labels'].get(lb, 0) + 1
            out[name]['n_floor'] = len(out[name]['floor'])
        return out

    # 2e 主效应：只看 sigma 方法（都在 equal_var 下）与只看方差处理（都在 rms 下）
    def labelled(r, n):
        return r['label_' + n]

    paired = []
    for r in ohm:
        paired.append(dict(
            id=r['id'],
            sigma_kind_only=(r['label_robust_eq'] != r['label_rms_eq']),
            var_handling_only=(r['label_rms_eq'] != r['label_rms_split']),
        ))

    doc = dict(
        stage='B-3.2.6',
        kind='NOISE_FACTOR_DECOMP_2X2',
        mode='READ_ONLY',
        note='把 sigma 估计方法与实虚部方差处理两个因子隔离；不改代码、不调拟合。',
        design=dict(
            variants={n: dict(sigma=k, equal_var=e) for n, k, e in VARIANTS},
            noise_rwp='100*sqrt(mean(term/max(|Z|,eps)^2))',
        ),
        groups=dict(low_abs_z=tally(low), ohm_level=tally(ohm)),
        pairing_on_ohm=[
            dict(id=p['id'],
                 label_robust_eq=[r['label_robust_eq'] for r in ohm
                                  if r['id'] == p['id']][0],
                 label_rms_eq=[r['label_rms_eq'] for r in ohm
                               if r['id'] == p['id']][0],
                 label_robust_split=[r['label_robust_split'] for r in ohm
                                     if r['id'] == p['id']][0],
                 label_rms_split=[r['label_rms_split'] for r in ohm
                                  if r['id'] == p['id']][0])
            for p in paired],
        rows=rows,
    )
    json.dump(doc, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)

    hdr = '%-22s %8s | %-9s %-9s | %-9s %-9s' % (
        'id', 'med|Z|', 'rob_eq', 'rob_split', 'rms_eq', 'rms_split')
    print(hdr)
    print('-' * len(hdr))
    for r in rows:
        print('%-22s %8.4f | %-9s %-9s | %-9s %-9s'
              % (r['id'], r['median_abs_z'],
                 r['label_robust_eq'], r['label_robust_split'],
                 r['label_rms_eq'], r['label_rms_split']))
    print()
    for gname, g in (('low_abs_z', low), ('ohm_level', ohm)):
        print('%s n=%d' % (gname, len(g)))
        for name, _, _ in VARIANTS:
            t = doc['groups']['ohm_level' if gname == 'ohm_level'
                               else 'low_abs_z'][name]
            print('  %-13s n_floor=%d labels=%s floor=%s'
                  % (name, t['n_floor'], t['labels'], t['floor'] or '[]'))
    print()
    print('2x2 配对（Ω 级 14 条）：')
    for p in doc['pairing_on_ohm']:
        print('  %-22s %-17s %-17s | %-17s %-17s'
              % (p['id'], p['label_robust_eq'], p['label_rms_eq'],
                 p['label_robust_split'], p['label_rms_split']))
    print('written', OUT)


if __name__ == '__main__':
    main()
