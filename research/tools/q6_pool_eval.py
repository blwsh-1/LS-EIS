# -*- coding: utf-8 -*-
"""Q6 二档批二证据扩池评估：同一任务内 OFF（BMDRT_Q6_POOL=0）→ ON（默认）紧邻配对。

对照 P36 全池 oracle 基准（research/synth_bank/real_fullpool_audit.json），回答：
  1. Q2 漏掉的 10 个池外干净胜出，扩池后找回几个（chosen 等于 clean winner，
     或 chosen 已进入 oracle ΔBIC≤6 带）？
  2. 原已恢复的干净胜出与竞争带命中是否守住？
  3. 全池 chosen/state 改善与变差分布；多出的实际拟合数与墙钟代价。

输出：research/synth_bank/q6_pool_eval_real63.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
           str(ROOT / 'research' / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

OUT = ROOT / 'research' / 'synth_bank' / 'q6_pool_eval_real63.json'
_AUDIT = None


def _audit_results():
    global _AUDIT
    if _AUDIT is None:
        _AUDIT = json.loads(
            (ROOT / 'research' / 'synth_bank' / 'real_fullpool_audit.json')
            .read_text(encoding='utf-8'))['results']
    return _AUDIT


def _one_run(f, zre, zim, mode):
    import numpy as np
    import fit_engine as fe
    import fit_cache as fc
    if mode == 'off':
        os.environ['BMDRT_Q6_POOL'] = '0'
    else:
        os.environ.pop('BMDRT_Q6_POOL', None)
    t0 = time.time()
    res = fe.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                          np.asarray(zim, float), models=['AUTO'], auto=True)
    wall = time.time() - t0
    dec = res.get('dec') or {}
    rt = dec.get('route') or {}
    fits = res.get('fits') or {}
    ch = res.get('chosen')
    chf = fits.get(ch) or {}
    ran = [m for m, r in fits.items()
           if isinstance(r, dict) and not r.get('skipped') and not r.get('error')
           and r.get('p') is not None]
    skipped = [m for m, r in fits.items()
               if isinstance(r, dict) and r.get('skipped')]
    adm = dec.get('admissible') or []
    return dict(
        chosen=ch, state=dec.get('state'),
        bic=(round(float(chf['bic']), 3)
             if chf.get('bic') is not None else None),
        rwp_w=(round(float(chf['rwp_w']), 4)
               if chf.get('rwp_w') is not None else None),
        wall_s=round(wall, 2),
        n_fits_total=len(fits), n_ran=len(ran), n_skipped=len(skipped),
        actual_fits=(res.get('fit_counts') or {}).get('actual'),
        escalated=bool(rt.get('escalated')),
        early_stop=bool(rt.get('early_stop')),
        search_complete=rt.get('search_complete'),
        declared_n=len(((rt.get('coverage') or {}).get('declared_models')) or []),
        n_admissible=len(adm),
        models_bic={m: (round(float(r['bic']), 2)
                        if isinstance(r, dict) and r.get('bic') is not None
                        else None) for m, r in fits.items()},
        gates_pass=[m for m in ran
                    if not ((dec.get('gates') or {}).get(m) or {}).get('hard')],
        fit_keys=list(fits.keys()),
    )


def work(item):
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    key = f"{item['source']}:{item['tag']}"
    f, zre, zim = item['f'], item['zre'], item['zim']
    ref = _audit_results().get(key, {})
    dv = (ref.get('derived') or {})
    # OFF 先跑（基础拟合入进程内/磁盘缓存），ON 紧随其后复用同源缓存
    off = _one_run(f, zre, zim, 'off')
    on = _one_run(f, zre, zim, 'on')
    cw = dv.get('clean_winner')
    return key, dict(
        source=item['source'], ref=dv, off=off, on=on,
        metrics=dict(
            cw_is_clean=(bool(cw) and cw == on['chosen'],
                         bool(cw) and cw == off['chosen']),
            cw_ran=(bool(cw) and cw in on['models_bic'],
                    bool(cw) and cw in off['models_bic']),
            # band_models 在原审计 JSON 里被截断为前 12 个，不能直接用名单判定；
            # 按统一口径 BIC <= oracle_best_bic + 6（与 decide 的 ΔBIC<6 竞争带一致）
            in_oracle_band=(bool(on['bic'] is not None and dv.get('oracle_best_bic') is not None
                                 and on['bic'] <= dv['oracle_best_bic'] + 6.0),
                            bool(off['bic'] is not None and dv.get('oracle_best_bic') is not None
                                 and off['bic'] <= dv['oracle_best_bic'] + 6.0)),
            delta_bic_vs_oracle_best=(
                (round(on['bic'] - dv['oracle_best_bic'], 2)
                 if on['bic'] is not None and dv.get('oracle_best_bic') is not None else None),
                (round(off['bic'] - dv['oracle_best_bic'], 2)
                 if off['bic'] is not None and dv.get('oracle_best_bic') is not None else None)),
            on_minus_off_fits=on['n_ran'] - off['n_ran'],
            on_minus_off_wall_s=round(on['wall_s'] - off['wall_s'], 2),
        ))


def summarize(rows):
    # 汇总只用已完成 ON+OFF 的行
    done = {k: v for k, v in rows.items() if 'off' in v and 'on' in v}
    n = len(done)
    changed_ch, changed_st = [], []
    st_tier = {'A': 2, 'B': 2, 'C': 1, 'D': 0}
    for k, v in done.items():
        if v['on']['chosen'] != v['off']['chosen']:
            changed_ch.append(k)
        if v['on']['state'] != v['off']['state']:
            changed_st.append((k, v['off']['state'], v['on']['state']))
    prev_missed = [k for k, v in done.items()
                   if (v['ref'] or {}).get('clean_winner_status') == 'not_run']
    prev_recovered = [k for k, v in done.items()
                      if (v['ref'] or {}).get('clean_winner_status') == 'recovered']

    def _cnt(sub, idx):
        # idx=0 → on, 1 → off
        cw_eq = sum(1 for k in sub if done[k]['metrics']['cw_is_clean'][idx])
        band = sum(1 for k in sub if done[k]['metrics']['in_oracle_band'][idx])
        ran_cw = sum(1 for k in sub if done[k]['metrics']['cw_ran'][idx])
        return dict(n=len(sub), cw_chosen=cw_eq, cw_ran=ran_cw, in_band=band)

    has_cw = [k for k, v in done.items() if (v['ref'] or {}).get('clean_winner')]
    states_off = Counter(v['off']['state'] for v in done.values())
    states_on = Counter(v['on']['state'] for v in done.values())
    band_n_off = sum(1 for v in done.values() if v['metrics']['in_oracle_band'][1])
    band_n_on = sum(1 for v in done.values() if v['metrics']['in_oracle_band'][0])
    adm_rows = [v for v in done.values() if (v['ref'] or {}).get('oracle_best_bic') is not None]
    inb_off_adm = sum(1 for v in adm_rows if v['metrics']['in_oracle_band'][1])
    inb_on_adm = sum(1 for v in adm_rows if v['metrics']['in_oracle_band'][0])
    mean_wall_off = sum(v['off']['wall_s'] for v in done.values()) / max(n, 1)
    mean_wall_on = sum(v['on']['wall_s'] for v in done.values()) / max(n, 1)
    mean_fits_off = sum(v['off']['n_ran'] for v in done.values()) / max(n, 1)
    mean_fits_on = sum(v['on']['n_ran'] for v in done.values()) / max(n, 1)
    # Q6 模型使用情况统计
    from fit_route import Q6_B2_MODELS
    q6_use = {}
    for m in Q6_B2_MODELS:
        q6_use[m] = dict(
            fitted=sum(1 for v in done.values() if m in v['on']['fit_keys']),
            pass_gate=sum(1 for v in done.values() if m in v['on']['gates_pass']),
            chosen=sum(1 for v in done.values() if v['on']['chosen'] == m),
        )
    st_up = sum(1 for _, a, b in changed_st if st_tier.get(b, 0) > st_tier.get(a, 0))
    st_dn = sum(1 for _, a, b in changed_st if st_tier.get(b, 0) < st_tier.get(a, 0))
    return dict(
        n=n,
        oracle_band=dict(off=band_n_off, on=band_n_on,
                         off_adm=('%d/%d' % (inb_off_adm, len(adm_rows))),
                         on_adm=('%d/%d' % (inb_on_adm, len(adm_rows)))),
        clean_winners_any=dict(
            off=sum(1 for v in done.values() if v['metrics']['cw_is_clean'][1]),
            on=sum(1 for v in done.values() if v['metrics']['cw_is_clean'][0]),
            n_cw=sum(1 for v in done.values() if (v['ref'] or {}).get('clean_winner')),
        ),
        prev_not_run=dict(on=_cnt(prev_missed, 0), off=_cnt(prev_missed, 1)),
        prev_recovered=dict(on=_cnt(prev_recovered, 0), off=_cnt(prev_recovered, 1)),
        n_changed_chosen=len(changed_ch), changed_chosen=sorted(changed_ch),
        n_changed_state=len(changed_st), state_tier_up=st_up, state_tier_dn=st_dn,
        state_changes=sorted(changed_st),
        states_off=dict(states_off), states_on=dict(states_on),
        mean_ran_off=round(mean_fits_off, 2), mean_ran_on=round(mean_fits_on, 2),
        mean_wall_off=round(mean_wall_off, 2), mean_wall_on=round(mean_wall_on, 2),
        mean_wall_ratio=round(mean_wall_on / max(mean_wall_off, 1e-9), 3),
        q6_model_usage=q6_use,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=7)
    ap.add_argument('--resume', action='store_true')
    args = ap.parse_args()

    import real_fullpool_audit as A
    items, _ = A._load_all(['real22', 'moo3', '2emc', 'holdout'])
    out = dict(meta=dict(workers=args.workers, started=time.strftime('%Y-%m-%d %H:%M:%S'),
                         note='Q6 OFF then ON per spectrum in same worker; oracle ref = P36'),
               rows={}, summary={})
    if args.resume and OUT.exists():
        old = json.loads(OUT.read_text(encoding='utf-8'))
        out['rows'] = old.get('rows') or {}
    todo = [it for it in items
            if f"{it['source']}:{it['tag']}" not in out['rows']]
    print(f'todo {len(todo)} of {len(items)}', flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(work, it) for it in todo]
        for fu in as_completed(futs):
            key, rec = fu.result()
            out['rows'][key] = rec
            out['summary'] = summarize(out['rows'])
            out['meta']['elapsed_s'] = round(time.time() - t0, 1)
            OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                           encoding='utf-8')
            m = rec['metrics']
            print(f"[{len(out['rows'])}/{len(items)}] {key[:56]} "
                  f"OFF={rec['off']['chosen']}/{rec['off']['state']} "
                  f"ON={rec['on']['chosen']}/{rec['on']['state']} "
                  f"dFits={m['on_minus_off_fits']:+d} dWall={m['on_minus_off_wall_s']:+.1f}s",
                  flush=True)
    out['summary'] = summarize(out['rows'])
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(out['summary'], ensure_ascii=False, indent=1), flush=True)


if __name__ == '__main__':
    main()
