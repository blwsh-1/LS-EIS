# -*- coding: utf-8 -*-
"""P9 前置调研：首轮短名单拟合后“chosen 候选”的残差结构指标（用于 A/B 早停校准）。

只读生产路由逻辑（不写生产代码、不改模型库）。对三类谱各跑一遍“首轮”：
  --synth  140 条合成谱（research/synth_bank/synth_140_20261220.jsonl）
  --gaps   20 条唯一缺口谱（gap_circuits_probe.CASES）
  --real   22 条真实谱（new_models_regress.load_real22）

每条记录：state / rwp_w / noise_est(旧二阶差分) / 残差结构指标：
  acf      = 实部/虚部滞后 1–5 最大自相关（同 _resid_quality）
  band     = 低/中/高三分位相对 RMS（%，同 _band_resid）
  band_max = band 三段相对 noise_est 的最大比值
  trend    = 相对残差实部/虚部与 log10 f 的 |相关系数| 的最大值
  run      = 实部相对残差最长同号连续段 / 点数
  maxpt    = 单点最大 |残差|/|Z|（%）

输出：research/synth_bank/p9_first_round_struct.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'research' / 'synth_bank' / 'p9_first_round_struct.json'


def _metrics(f, z, zm, ne):
    import numpy as np
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    zm = np.asarray(zm, complex)
    n = f.size
    e = zm - z
    rel = np.abs(e) / np.maximum(np.abs(z), 1e-300) * 100.0
    out = {}
    # acf（同 fit_decide._resid_quality 口径）
    def _acf(x):
        x = x - np.mean(x)
        d = float(np.dot(x, x))
        if d <= 0:
            return 0.0
        return max(abs(float(np.dot(x[:-k], x[k:])) / d) for k in range(1, 6))
    out['acf'] = round(max(_acf(e.real), _acf(e.imag)), 3)
    # 三分位带残差
    lf = np.log10(np.maximum(f, 1e-300))
    q1, q2 = (float(x) for x in np.quantile(lf, [1 / 3, 2 / 3]))
    b = {}
    for k, m in (('low', lf <= q1), ('mid', (lf > q1) & (lf <= q2)),
                 ('high', lf > q2)):
        b[k] = round(float(np.sqrt(np.mean(rel[m] ** 2))), 3) if m.any() else None
    out['band'] = b
    ne_ = float(ne or 0.8)
    vals = [v for v in b.values() if v is not None]
    out['band_max_ratio'] = round(max(vals) / max(ne_, 1e-9), 2) if vals else None
    # 相对残差与 log f 的相关（实部/虚部）
    if n >= 5:
        er = (e.real / np.maximum(np.abs(z), 1e-300))
        ei = (e.imag / np.maximum(np.abs(z), 1e-300))
        def _corr(a, b):
            a = a - a.mean()
            b = b - b.mean()
            da = float(np.sqrt(np.dot(a, a)))
            db = float(np.sqrt(np.dot(b, b)))
            return abs(float(np.dot(a, b)) / (da * db)) if da > 0 and db > 0 else 0.0
        out['trend'] = round(max(_corr(er, lf), _corr(ei, lf)), 3)
    else:
        out['trend'] = None
    # 最长同号段（实部相对残差）
    s = np.sign(e.real / np.maximum(np.abs(z), 1e-300))
    s = s[s != 0]
    best = cur = 1 if s.size else 0
    for i in range(1, s.size):
        cur = cur + 1 if s[i] == s[i - 1] else 1
        best = max(best, cur)
    out['run'] = round(best / max(n, 1), 3)
    out['maxpt'] = round(float(rel.max()), 3) if rel.size else None
    return out


def _worker(task):
    kind, sid, f, zre, zim = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_route as fr
        f = np.asarray(f, float)
        z = np.asarray(zre, float) + 1j * np.asarray(zim, float)
        o = np.argsort(f)
        f2, z2 = f[o], z[o]
        sel, why, flags, ft = fr.route_models(f2, z2)
        t0 = time.time()
        res = fe.fit_spectrum(f, np.asarray(zre, float), np.asarray(zim, float),
                              models=list(sel), auto=True, n_starts=None)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        ch = res.get('chosen')
        fd = (res.get('fits') or {}).get(ch) or {}
        zm = fd.get('zmodel')
        # 掩码后的 f/z（与 fit_spectrum 同口径）
        o2 = np.argsort(f)
        ff, zz = f[o2], z[o2]
        met = (_metrics(ff, zz, zm, ft.get('noise_est'))
               if zm is not None else {})
        return sid, dict(
            id=sid, kind=kind, pool=sel, flags=flags,
            noise_est=ft.get('noise_est'), state=dec.get('state'),
            chosen=ch, rwp_w=(round(float(fd['rwp_w']), 4)
                              if fd.get('rwp_w') is not None else None),
            acf=met.get('acf'), band=met.get('band'),
            band_max_ratio=met.get('band_max_ratio'),
            trend=met.get('trend'), run=met.get('run'), maxpt=met.get('maxpt'),
            secs=round(secs, 2), reason=str(dec.get('reason') or '')[:200],
        )
    except Exception:
        return sid, dict(id=sid, kind=kind, error=traceback.format_exc()[-500:])


def _rows(kind):
    if kind == 'gaps':
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                        str(ROOT / 'research' / 'tools')]
        import numpy as np
        import gap_circuits_probe as gcp
        out = []
        for i, (key, cid, spec, desc, params) in enumerate(gcp.CASES):
            md, pn, f, zc, zn = gcp.synth(spec, params, gcp.SEED0 + i)
            out.append((cid, np.asarray(f, float).tolist(),
                        np.asarray(zn.real, float).tolist(),
                        np.asarray(zn.imag, float).tolist()))
        return out
    if kind == 'real':
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                        str(ROOT / 'research' / 'tools')]
        import numpy as np
        import new_models_regress as nmr
        specs = nmr.load_real22()
        return [(s['tag'], np.asarray(s['f'], float).tolist(),
                 np.asarray(s['zre'], float).tolist(),
                 np.asarray(s['zim'], float).tolist()) for s in specs]
    out = []
    with open(ROOT / 'research' / 'synth_bank' / 'synth_140_20261220.jsonl',
              encoding='utf-8') as fh:
        for ln in fh:
            if ln.strip():
                r = json.loads(ln)
                out.append((r['id'], r['f'], r['zre'], r['zim']))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--synth', action='store_true')
    ap.add_argument('--gaps', action='store_true')
    ap.add_argument('--real', action='store_true')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--out', default=str(OUT))
    a = ap.parse_args(argv)
    kinds = [k for k in ('synth', 'gaps', 'real')
             if getattr(a, k)] or ['synth']
    out = {}
    p = Path(a.out)
    if p.exists():
        try:
            out = json.loads(p.read_text(encoding='utf-8'))
        except Exception:
            out = {}
    t0 = time.time()
    for kind in kinds:
        rows = _rows(kind)
        tasks = [(kind, sid, f, zre, zim) for sid, f, zre, zim in rows]
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            futs = [ex.submit(_worker, t) for t in tasks]
            for i, fu in enumerate(as_completed(futs), 1):
                sid, r = fu.result()
                out[sid] = r
                print(f"  {kind} {i}/{len(futs)} {sid} "
                      f"{r.get('state')} rwp={r.get('rwp_w')} "
                      f"acf={r.get('acf')} bmr={r.get('band_max_ratio')} "
                      f"trend={r.get('trend')} {r.get('secs')}s", flush=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                     encoding='utf-8')
    print('wrote', p, 'n', len(out), 'wall', round(time.time() - t0, 1))


if __name__ == '__main__':
    os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')
    os.environ.setdefault('OMP_NUM_THREADS', '1')
    main()
