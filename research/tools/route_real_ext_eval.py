# -*- coding: utf-8 -*-
"""扩充真实谱 AUTO 路由评估（P3 真实语料，2E/3E/AZ31 抽样子集）。

数据来源（只读，不复制原始文件）：
  - 2E 117 条：D:/eis训练数据/bmdrt/EISmeasurements/csv_2e/*.csv
  - 3E 138 条：D:/eis训练数据/bmdrt/EISmeasurements/csv_3e/*.csv
  - AZ31 18 条：D:/eis训练数据/bmdrt/out/_m6_samples/z_csv/*.csv
    （旧仓库 out/ 之外另存一份是历史产物；m6 inventory 的 model_input 同源）

抽样规则（分层，先定清单再跑，跑后不改）：
  2E：除已入 real22 的 2EMC1-1 9 条外，每组（2EMC1-2 / 2EMC1-3_exp1..3 /
      2EMC2-1 / 2EMC2-2 / 2EP-1_exp1..3 / 2EP-2_exp1..3）取中段 0100 mA；
      再补 hf_phase ∈ [6°, 12°) 的「阈值带」谱（其余 2E 都在 >12 或 <0，
      这一带用来检验 8° 判据在真实谱上的落点）。
  3E：23 组全取中段 0100 mA；再补 0005 mA 中 hf_phase ∈ [4°, 12°) 与
      0300 mA 中 hf_phase ∈ [6°, 12°)（同样卡在 8° 判据附近）。
  AZ31：18 条全取（旧仓库已确认有 3 条残差 ≥30%：4Li_100 118%、
      12Li_5 30.8%、8Li_5 12.8% 等，作为高残差真实谱样本）。

用法：
    python research/tools/route_real_ext_eval.py --workers 7
输出：research/synth_bank/route_auto_real_ext.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                str(ROOT / 'research' / 'tools')]

BASE2 = Path('D:/eis训练数据/bmdrt/EISmeasurements/csv_2e')
BASE3 = Path('D:/eis训练数据/bmdrt/EISmeasurements/csv_3e')
BASEA = Path('D:/eis训练数据/bmdrt/out/_m6_samples/z_csv')


def _cur(stem):
    m = re.search(r'_(\d{4})mA$', stem)
    return m.group(1) if m else None


def _read_csv3(p):
    """读 f_Hz,Zre,Zim 三列 CSV（若表头缺失按位置读）。"""
    import numpy as np
    txt = Path(p).read_text(encoding='utf-8', errors='ignore').splitlines()
    rows = []
    head = txt[0].lower()
    if 'f' in head and 'zre' in head:
        lines = txt[1:]
    else:
        lines = txt
    for ln in lines:
        if not ln.strip():
            continue
        parts = ln.replace('\t', ',').split(',')
        if len(parts) < 3:
            continue
        try:
            rows.append((float(parts[0]), float(parts[1]), float(parts[2])))
        except ValueError:
            continue
    a = np.asarray(rows, float)
    f, zre, zim = a[:, 0], a[:, 1], a[:, 2]
    o = np.argsort(f)
    return f[o], zre[o], zim[o]


def build_specs():
    """按固定规则产出 [(tag, f, zre, zim, meta)]；不依赖指纹计算结果。"""
    import fit_route as fr
    import numpy as np
    specs = []
    # --- 2E ---
    p2 = sorted(p for p in BASE2.glob('*.csv') if p.name != 'manifest.csv')
    probes2 = []
    for p in p2:
        f, zre, zim = _read_csv3(p)
        ft = fr.extract_features(f, zre + 1j * zim)
        probes2.append((p, f, zre, zim, ft['hf_phase']))
    picked2 = {}
    for p, f, zre, zim, hp in probes2:
        if p.stem.startswith('2EMC1-1_'):
            continue
        if _cur(p.stem) == '0100':
            picked2[p.stem] = ('2E_mid_0100mA', p, f, zre, zim)
    for p, f, zre, zim, hp in probes2:
        if p.stem in picked2:
            continue
        if 6.0 <= hp < 12.0:
            picked2[p.stem] = ('2E_band_hf_6_12', p, f, zre, zim)
    for k, (why, p, f, zre, zim) in picked2.items():
        specs.append(dict(tag=k, f=f.tolist(), zre=zre.tolist(),
                          zim=zim.tolist(), src='csv_2e', pick=why))
    # --- 3E ---
    p3 = sorted(p for p in BASE3.glob('*.csv') if p.name != 'manifest.csv')
    probes3 = []
    for p in p3:
        f, zre, zim = _read_csv3(p)
        ft = fr.extract_features(f, zre + 1j * zim)
        probes3.append((p, f, zre, zim, ft['hf_phase']))
    picked3 = {}
    for p, f, zre, zim, hp in probes3:
        if _cur(p.stem) == '0100':
            picked3[p.stem] = ('3E_mid_0100mA', p, f, zre, zim)
    for p, f, zre, zim, hp in probes3:
        if p.stem in picked3:
            continue
        if _cur(p.stem) == '0005' and 4.0 <= hp < 12.0:
            picked3[p.stem] = ('3E_low_0005mA_band', p, f, zre, zim)
        elif _cur(p.stem) == '0300' and 6.0 <= hp < 12.0:
            picked3[p.stem] = ('3E_high_0300mA_band', p, f, zre, zim)
    for k, (why, p, f, zre, zim) in picked3.items():
        specs.append(dict(tag=k, f=f.tolist(), zre=zre.tolist(),
                          zim=zim.tolist(), src='csv_3e', pick=why))
    # --- AZ31 ---
    for p in sorted(BASEA.glob('*.csv')):
        f, zre, zim = _read_csv3(p)
        specs.append(dict(tag=p.stem, f=f.tolist(), zre=zre.tolist(),
                          zim=zim.tolist(), src='az31_z_csv',
                          pick='all_18'))
    return specs


def _worker(task):
    tag, f, zre, zim = task
    try:
        import numpy as np
        import fit_engine as fe
        t0 = time.time()
        res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                              np.asarray(zim, float), models=['AUTO'],
                              auto=True)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        ch = res.get('chosen')
        rt = res.get('route') or dec.get('route') or {}
        fits = res.get('fits') or {}
        ft = rt.get('fingerprint') or {}
        fit_rows = []
        for m, d in fits.items():
            fit_rows.append(dict(
                model=m,
                rwp_w=(round(float(d['rwp_w']), 4)
                       if d.get('rwp_w') is not None else None),
                bic=(round(float(d['bic']), 2)
                     if d.get('bic') is not None else None),
                hard=list((dec.get('gates') or {}).get(m, {}).get('hard') or [])
                if isinstance((dec.get('gates') or {}).get(m), dict) else [],
                skipped=bool(d.get('skipped'))))
        return tag, dict(
            tag=tag, chosen=ch, state=dec.get('state'),
            state_label=dec.get('state_label'),
            rwp_w_chosen=(round(float((fits.get(ch) or {}).get('rwp_w')), 4)
                          if (fits.get(ch) or {}).get('rwp_w') is not None
                          else None),
            n_admissible=len(dec.get('admissible') or []),
            n_equivalent=len(dec.get('equivalent') or []),
            secs=round(secs, 2),
            route=rt,
            fp={k: rt.get(k) for k in (
                'noise_est', 'noise_d2', 'escalated', 'early_stop',
                'selected_from', 'search_scope', 'search_complete',
                'first_n', 'first_state', 'first_rwp', 'unrun_models',
                'actual_fits', 'cache_hits')},
            reason=str(dec.get('reason') or '')[:400],
            fits=fit_rows,
        )
    except Exception:
        import traceback
        return tag, dict(tag=tag, error=traceback.format_exc()[-600:])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--out', default=str(ROOT / 'research' / 'synth_bank'
                                         / 'route_auto_real_ext.json'))
    a = ap.parse_args(argv)
    specs = build_specs()
    print('ext spectra', len(specs), flush=True)
    op = Path(a.out)
    part = op.with_suffix('.partial.json')
    out = {}
    if part.exists():
        try:
            out = json.loads(part.read_text(encoding='utf-8'))
        except Exception:
            out = {}
    got = {k for k, v in out.items() if not v.get('error')}
    tasks = [(s['tag'], s['f'], s['zre'], s['zim']) for s in specs
             if s['tag'] not in got]
    meta = {s['tag']: {k: s[k] for k in ('src', 'pick')} for s in specs}
    print('done already', len(got), 'todo', len(tasks), flush=True)
    t0 = time.time()
    if tasks:
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            futs = [ex.submit(_worker, t) for t in tasks]
            for i, fu in enumerate(as_completed(futs), 1):
                tid, r = fu.result()
                r.update(meta.get(tid, {}))
                out[tid] = r
                rt = r.get('route') or {}
                print(f"{i}/{len(tasks)} {tid:40s} {str(r.get('state')):2s} "
                      f"{str(r.get('chosen')):16s} rwp={r.get('rwp_w_chosen')} "
                      f"esc={rt.get('escalated')} early={rt.get('early_stop')} "
                      f"{r.get('secs')}s {'ERR' if r.get('error') else ''}",
                      flush=True)
                if i % 5 == 0 or i == len(tasks):
                    part.write_text(json.dumps(out, ensure_ascii=False,
                                               indent=1), encoding='utf-8')
    op.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                  encoding='utf-8')
    if part.exists():
        part.unlink()
    print('wrote', op, 'n', len(out), 'wall',
          round(time.time() - t0, 1))


if __name__ == '__main__':
    main()
