# -*- coding: utf-8 -*-
"""P9 反事实原型：局域二次+杠杆校正噪声估计器 vs 旧二阶差分；不写生产代码。

噪声模型（synth_bank 注入）：z_meas = z_true * (1 + noise*(N(0,1) + i N(0,1)))
  → Re/Im 每分量相对误差 ~ N(0, noise²)，独立同分布。
局域二次：在 log10 f 上取 5 点窗口，对复残差 r = (dRe, dIm) 拟合二次，
  取中心点残差 r_h = r_k - \hat r_k，方差 σ²(1-h_kk) → r_h/sqrt(1-h_kk) 方差 σ²；
  稳健尺度 = median(|r|)/0.6745（正态 MLE 尺度）。
"""
import json, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]

def noise_local(f, z, win=5, use='re'):
    f = np.asarray(f, float); z = np.asarray(z, complex)
    o = np.argsort(f); f, z = f[o], z[o]
    n = f.size
    h = win // 2
    if n < win:
        return None
    x = np.log10(np.maximum(f, 1e-300))
    rs_re = []; rs_im = []
    for i in range(h, n - h):
        idx = np.arange(i - h, i + h + 1)
        dx = x[idx] - x[i]
        A = np.column_stack([np.ones(win), dx, dx * dx])
        P = np.linalg.pinv(A)
        H = A @ P
        lev = float(H[h, h])
        sc = max(abs(z[i]), 1e-300)
        for comp, buf in ((z.real, rs_re), (z.imag, rs_im)):
            y = comp[idx]
            r = y[h] - float(A[h] @ (P @ y))
            buf.append(abs(r) / sc / np.sqrt(max(1.0 - lev, 1e-6)))
    a = np.asarray(rs_re if use == 're' else rs_im)
    return float(np.median(a) / 0.6745 * 100.0)

def noise_both(f, z, win=5):
    r = noise_local(f, z, win, 're')
    i = noise_local(f, z, win, 'im')
    return 0.5 * (r + i)

def noise_d2(f, z):
    z = np.asarray(z, complex)
    d2 = np.diff(z, 2)
    return float(np.median(np.abs(d2) / np.maximum(np.abs(z[1:-1]), 1e-300)) / np.sqrt(6) * 100.0)

if __name__ == '__main__':
    rows = []
    with open(ROOT / 'research' / 'synth_bank' / 'synth_140_20261220.jsonl', encoding='utf-8') as fh:
        for ln in fh:
            if ln.strip():
                rows.append(json.loads(ln))
    res = {}
    for r in rows:
        f = np.asarray(r['f'], float)
        z = np.asarray(r['zre'], float) + 1j * np.asarray(r['zim'], float)
        res[r['id']] = dict(truth=r['noise'] * 100.0, loc=noise_local(f, z, 5, 're'),
                            loc_both=noise_both(f, z, 5), d2=noise_d2(f, z), circuit=r['circuit'])
    for tv in (0.3, 0.6, 1.0):
        rl = sorted(v['loc'] / v['truth'] for v in res.values() if abs(v['truth'] - tv) < 1e-6)
        rb = sorted(v['loc_both'] / v['truth'] for v in res.values() if abs(v['truth'] - tv) < 1e-6)
        rd = sorted(v['d2'] / v['truth'] for v in res.values() if abs(v['truth'] - tv) < 1e-6)
        print('truth %.1f%%: loc_re med %.2f [%.2f, %.2f] | loc_both med %.2f [%.2f,%.2f] | d2 med %.2f [%.2f, %.2f]' % (
            tv, np.median(rl), rl[0], rl[-1], np.median(rb), rb[0], rb[-1], np.median(rd), rd[0], rd[-1]))
    allr = sorted(v['loc'] / v['truth'] for v in res.values())
    print('loc_re all: med %.2f p5 %.2f p95 %.2f min %.2f max %.2f' % (np.median(allr), allr[int(.05*len(allr))], allr[int(.95*len(allr))], allr[0], allr[-1]))
    allb = sorted(v['loc_both'] / v['truth'] for v in res.values())
    print('loc_both all: med %.2f p5 %.2f p95 %.2f min %.2f max %.2f' % (np.median(allb), allb[int(.05*len(allb))], allb[int(.95*len(allb))], allb[0], allb[-1]))
    json.dump(res, open(ROOT / 'research' / 'synth_bank' / 'p9_noise_proto.json', 'w'), indent=1)
