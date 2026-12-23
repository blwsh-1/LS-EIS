# -*- coding: utf-8 -*-
"""Stage D5 跟进：5 条 `indistinguishable`（复杂结构在 BIC 上未与更简可采纳
候选拉开 ≥6 差距）的定向复核。

对每条谱重跑一次生产 models=['AUTO']，比较：
  · 生产 chosen（复杂/当前模型） vs 其在「严格更简可采纳候选」中的 BIC 最优者；
  · BIC / Rwp / 残差自相关 acf（形状）/ 相对标准误 rel_se / 多起点 frac_best /
    条件数 / 硬门与告警文本。
只读；不改生产判决。

输出：research/synth_bank/staged_d5_indist_probe.json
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

for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
SRC = BANK / 'staged_d5_complexity_shadow.json'
OUT = BANK / 'staged_d5_indist_probe.json'


def _fit_diag(ft, gate, nparam):
    ft = ft or {}
    gate = gate or {}
    rel = ft.get('rel_se') or {}
    vals = []
    for v in rel.values():
        try:
            v = float(v)
            if v == v:
                vals.append(v)
        except (TypeError, ValueError):
            pass
    warnings = [str(x) for x in (gate.get('warn') or [])]
    hard = [str(x) for x in (gate.get('hard') or [])]
    return dict(
        bic=(round(float(ft['bic']), 3) if ft.get('bic') is not None else None),
        rwp_w=(round(float(ft['rwp_w']), 4) if ft.get('rwp_w') is not None else None),
        acf=(round(float(ft['acf']), 4) if ft.get('acf') is not None else None),
        nparam=nparam,
        rel_se_max=(round(max(vals), 4) if vals else None),
        max_corr=(round(float(ft['max_corr']), 4)
                  if ft.get('max_corr') is not None else None),
        cond_number=(float(ft['cond_number'])
                     if ft.get('cond_number') is not None else None),
        frac_best=(round(float(ft['frac_best']), 3)
                   if ft.get('frac_best') is not None else None),
        n_hard=len(hard), n_warn=len(warnings),
        hard=hard, warn=warnings,
        params={k: (round(float(v), 6) if isinstance(v, (int, float)) else v)
                for k, v in (ft.get('params') or {}).items()},
    )


def _worker(task):
    corpus, tag, f, zre, zim = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as fe
        import fit_cache as fc
        import fit_complexity as fcx
        fc.reset()
        t0 = time.time()
        res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                              np.asarray(zim, float), models=['AUTO'],
                              auto=True)
        secs = time.time() - t0
        dec = res.get('dec') or {}
        fits = res.get('fits') or {}
        ch = res.get('chosen')
        sd = fcx.shadow_decision(dec, fits)
        adm = sd.get('admission') or {}
        rival = adm.get('best_simpler')
        gates = dec.get('gates') or {}
        cdiag = _fit_diag(fits.get(ch), gates.get(ch),
                          (fcx.describe(ch) or {}).get('nparam'))
        rdiag = (_fit_diag(fits.get(rival), gates.get(rival),
                           (fcx.describe(rival) or {}).get('nparam'))
                 if rival else None)
        out = dict(
            corpus=corpus, tag=tag, chosen=ch, state=dec.get('state'),
            rival=rival,
            shadow_chosen=sd.get('shadow_chosen'),
            shadow_change_kind=sd.get('shadow_change_kind'),
            evidence=adm.get('evidence'),
            delta_bic=(adm.get('delta_bic_vs_simpler')),
            direct_reductions=adm.get('direct_reductions'),
            chosen_diag=cdiag, rival_diag=rdiag,
            delta_rwp_pct=(round(100.0 * (cdiag['rwp_w'] / rdiag['rwp_w'] - 1.0), 3)
                           if (rdiag and cdiag.get('rwp_w') and rdiag.get('rwp_w'))
                           else None),
            acf_diff=(round(cdiag['acf'] - rdiag['acf'], 4)
                      if (rdiag and cdiag.get('acf') is not None
                          and rdiag.get('acf') is not None) else None),
            secs=round(secs, 2),
        )
        return corpus, tag, out
    except Exception:
        return corpus, tag, dict(error=traceback.format_exc()[-900:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=5)
    a = ap.parse_args()
    src = json.loads(SRC.read_text(encoding='utf-8'))['results']
    cases = [v for v in src.values() if v.get('evidence') == 'indistinguishable']
    cases.sort(key=lambda v: (v['corpus'], v['tag']))
    corpora = sorted(set(v['corpus'] for v in cases))
    sys.path[:0] = [str(ROOT / 'research' / 'tools')]
    import staged_d5_complexity_shadow as S
    specs = {(c, t): (f, zr, zi) for c, t, f, zr, zi in S.load_specs(corpora)}
    tasks = []
    for v in cases:
        key = (v['corpus'], v['tag'])
        f, zr, zi = specs[key]
        tasks.append((v['corpus'], v['tag'], f, zr, zi))
    print('cases', len(tasks), flush=True)
    out = {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(_worker, t) for t in tasks]
        for fu in as_completed(futs):
            c, tag, rec = fu.result()
            out['%s|%s' % (c, tag)] = rec
            print(' done', c, tag, flush=True)
    payload = dict(meta=dict(script='staged_d5_indist_probe.py',
                             generated=time.strftime('%Y-%m-%d %H:%M:%S'),
                             n=len(out)), results=out)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    print('wrote', OUT, 'n', len(out), 'wall', round(time.time() - t0, 1))
    for k, v in sorted(out.items()):
        if v.get('error'):
            print('ERR', k, str(v['error'])[:300])
            continue
        print('%-28s %-16s %-22s rival=%-22s dBIC=%-8s dRwp%%=%-6s acfD=%s shadow=%s' % (
            k, v['state'], v['chosen'], v['rival'], v['delta_bic'],
            v['delta_rwp_pct'], v['acf_diff'], v['shadow_chosen']))


if __name__ == '__main__':
    main()
