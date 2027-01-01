# -*- coding: utf-8 -*-
"""adopt_gate 中段侧翼（mid）参考池口径离线审计（Q16 / P40 遗留评审）。

只采集一次当前默认 AUTO 的 fits/gates/band，随后在离线阶段用原模块
`adopt_gate` + `result_state` 重算不同 `mid` 参考池口径：
  - 全谱 rwp 门参考池固定为当前 `adopt_ref_pool`（stable），不动；
  - chosen 固定不动（adopt 是下游纯展示/判态，不回写 chosen）；
  - 只收缩或替换传给 `band_by_model` 的候选集合（chosen 始终保留在 mid 池内）。

输出：research/synth_bank/adopt_mid_pool_audit_real63.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
           str(ROOT / 'research' / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

OUT = ROOT / 'research' / 'synth_bank' / 'adopt_mid_pool_audit_real63.json'


def work(item):
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
        os.environ.setdefault(k, '1')
    os.environ.setdefault('BMDRT_SEED_MODE', 'model')
    import numpy as np
    import fit_engine as fe
    import fit_decide as fd

    key = f"{item['source']}:{item['tag']}"
    f = np.asarray(item['f'], float)
    zre = np.asarray(item['zre'], float)
    zim = np.asarray(item['zim'], float)
    z = zre + 1j * zim
    t0 = time.time()
    res = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
    wall = time.time() - t0
    dec = res.get('dec') or {}
    fits = res.get('fits') or {}
    gates = dec.get('gates') or {}
    chosen = dec.get('chosen')

    ran = [m for m, r in fits.items()
           if isinstance(r, dict) and not r.get('skipped')
           and r.get('p') is not None and r.get('bic') is not None
           and np.isfinite(r.get('bic'))]
    order = sorted(ran, key=lambda m: fits[m]['bic'])
    base_pool = list(fd.adopt_ref_pool(order, fits, gates))

    # 基线 adopt 重算校验（应 100% 等于 decide 的 dec['adopt']）
    ad_base_calc = fd.adopt_gate(
        chosen, {m: fits[m].get('rwp_w') for m in base_pool},
        band_by_model={m: fits[m].get('band') for m in base_pool})
    ad_orig = dec.get('adopt')

    dec_ok = dict(dec)
    dec_ok['adopt'] = None
    st_ok = (fd.result_state(dec_ok, f=f, z=z) or {}).get('state')

    models_info = {}
    for m in base_pool:
        r = fits[m] or {}
        dg = gates.get(m) or {}
        p = r.get('params') or {}
        rse = {k: float(v) for k, v in (r.get('rel_se') or {}).items()
               if k.startswith('R') and k[1:].isdigit() and v is not None}
        hard = [str(x) for x in (dg.get('hard') or [])]
        models_info[m] = dict(
            rwp_w=r.get('rwp_w'), bic=r.get('bic'),
            band=r.get('band') or {}, hard=hard,
            unconverged=bool(p.get('unconverged')),
            n_R=len(rse), r_se_max=(max(rse.values()) if rse else 0.0),
            r_se_n_gt50=sum(1 for v in rse.values() if v > 0.5),
            r_se_n_gt100=sum(1 for v in rse.values() if v > 1.0),
            n_extrap=sum(1 for h in hard if '弧尾外推' in h),
            has_cpe_bound=any('CPE 指数贴界' in h for h in hard),
            has_q_bound=any('Q 贴界' in h for h in hard),
            has_r_low=any('贴下界' in h for h in hard),
            has_r_up=any('贴上界' in h for h in hard),
            n_warn=len(dg.get('warn') or []),
        )
    return key, dict(
        chosen=chosen, base_state=dec.get('state'), st_ok=st_ok,
        reason=dec.get('reason'), wall_s=round(wall, 2),
        base_pool=base_pool, models=models_info,
        base_adopt_orig=ad_orig, base_adopt_calc=ad_base_calc,
        base_adopt_equal=(ad_orig == ad_base_calc),
        bic_all={m: fits[m].get('bic') for m in order},
        gates_pass=[m for m in ran if not (gates.get(m) or {}).get('hard')],
    )


def live_work(item):
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
        os.environ.setdefault(k, '1')
    os.environ.setdefault('BMDRT_SEED_MODE', 'model')
    import numpy as np
    import fit_engine as fe
    f = np.asarray(item['f'], float)
    zre = np.asarray(item['zre'], float)
    zim = np.asarray(item['zim'], float)
    res = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
    dec = res.get('dec') or {}
    fits = res.get('fits') or {}
    ch = res.get('chosen')
    out = dict(chosen=ch, state=dec.get('state'), adopt=dec.get('adopt'),
               bic=((fits.get(ch) or {}).get('bic') if ch in fits else None))
    # 同时对两条谱验证 env 回滚口径（在同进程内再跑一次 legacy）
    if item['tag'] in ('2EMC1-1_100mA', 'EIS_state_VI_25C42__first'):
        os.environ['BMDRT_ADOPT_MID_REF'] = 'legacy'
        try:
            r_leg = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        finally:
            os.environ.pop('BMDRT_ADOPT_MID_REF', None)
        d_leg = r_leg.get('dec') or {}
        out['legacy_state'] = d_leg.get('state')
        out['legacy_adopt'] = d_leg.get('adopt')
    return f"{item['source']}:{item['tag']}", out


def verify_live(workers):
    import real_fullpool_audit as A
    base = json.loads(OUT.read_text(encoding='utf-8'))['rows']
    items, _ = A._load_all(['real22', 'moo3', '2emc', 'holdout'])
    live = {}
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(live_work, it) for it in items]
        for fu in as_completed(futs):
            k, v = fu.result()
            live[k] = v
    ch_diff = [(k, base[k]['chosen'], v['chosen']) for k, v in live.items()
               if v['chosen'] != base[k]['chosen']]
    st_diff = [(k, base[k]['base_state'] + '->' + str(v['state']), v['chosen'])
               for k, v in sorted(live.items())
               if v['state'] != base[k]['base_state']]
    ad_eq = sum(1 for k, v in live.items() if k not in
                {x[0] for x in st_diff} and v['adopt'] == base[k]['base_adopt_calc'])
    leg = {k: (v.get('legacy_state'), (v.get('legacy_adopt') or {}).get('gate'),
               base[k]['base_state'], base[k]['base_adopt_calc'])
           for k, v in live.items() if 'legacy_state' in v}
    summary = dict(n=len(live), wall_s=round(time.time() - t0, 1),
                   chosen_diffs=ch_diff, state_diffs=st_diff,
                   unchanged_adopt_exact_n=ad_eq, legacy_spot_checks=leg)
    (ROOT / 'research' / 'synth_bank' / 'adopt_mid_ref_live_verify.json').write_text(
        json.dumps(dict(summary=summary, live=live), ensure_ascii=False, indent=1),
        encoding='utf-8')
    print('VERIFY_LIVE', json.dumps(summary, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=7)
    ap.add_argument('--resume', action='store_true')
    ap.add_argument('--verify-live', action='store_true')
    args = ap.parse_args()
    if args.verify_live:
        verify_live(args.workers)
        return

    import real_fullpool_audit as A
    items, _ = A._load_all(['real22', 'moo3', '2emc', 'holdout'])
    out = dict(meta=dict(workers=args.workers, started=time.strftime('%Y-%m-%d %H:%M:%S')),
               rows={})
    if args.resume and OUT.exists():
        out['rows'] = json.loads(OUT.read_text(encoding='utf-8')).get('rows') or {}
    todo = [it for it in items if f"{it['source']}:{it['tag']}" not in out['rows']]
    print(f'todo {len(todo)} of {len(items)}', flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(work, it) for it in todo]
        for fu in as_completed(futs):
            key, rec = fu.result()
            out['rows'][key] = rec
            out['meta']['elapsed_s'] = round(time.time() - t0, 1)
            OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                           encoding='utf-8')
            ad = rec['base_adopt_calc'] or {}
            print(f"[{len(out['rows'])}/{len(items)}] {key[:52]} "
                  f"ch={rec['chosen']} st={rec['base_state']}/ok={rec['st_ok']} "
                  f"gate={ad.get('gate')} eq={rec['base_adopt_equal']} "
                  f"w={rec['wall_s']:.1f}s", flush=True)


if __name__ == '__main__':
    main()
