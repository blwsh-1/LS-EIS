# -*- coding: utf-8 -*-
"""Q4 / 第二阶段收尾基准：指纹快路径 vs 全池 L0 调度（默认 / 纯排序先验）vs 彻底模式。

口径与 P40 无缓存表、Q7 彻底模式探针一致：
  - BMDRT_FIT_CACHE_DIR=''（关磁盘缓存）+ 每条路径前 fc.reset()（清内存缓存）；
  - BMDRT_SEED_MODE='model'、OMP/OPENBLAS/MKL=1、workers=6（与 P40 无缓存表相同并发）；
  - 调度路径（S / SO）调 fit_sched.fit_spectrum_sched(..., l0_budget_s=300.0)（同 sched_eval）。

数据集：
  1) 真实 42：sched_eval 固定 moo3(14)+real22(22)+stress(6)。
     新跑 `sched_order`（SCHED_FP_PRIOR=order_only，Q4 纯排序先验）无缓存；
     对照 `prod`/`sched` 无缓存直接引用 P40 `sched_eval_*_uncached.json`（P41 已证 42/42
     chosen/fits 不变），并用 L0 耗时配对检验两次运行之间是否存在机器负载漂移。
  2) 合成 47：synth_140_20261220.jsonl 每 3 取 1（spec §10.1 组 C 固定抽样）。
     同进程依次无缓存跑 prod（P）、sched 默认（S）、sched order_only（SO），各自 fc.reset()。
  3) 彻底模式 AUTO_FULL_SEARCH（F）：预先声明的确定性子集（real 分歧全集 + ≤4 对照；
     synth 前 ≤8 分歧 + 4 干净早停对照），无缓存实跑，用于 AUTO vs FULL_SEARCH 差异归因。

输出：research/synth_bank/q4_fp_sched_bench.json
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

BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'q4_fp_sched_bench.json'


def _worker_env():
    for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
        os.environ[k] = '1'
    os.environ['BMDRT_SEED_MODE'] = 'model'
    os.environ['BMDRT_FIT_CACHE_DIR'] = ''
    os.environ.pop('BMDRT_SCHED', None)


def _summarize_run(res, wall):
    import numpy as np
    dec = res.get('dec') or {}
    fits = res.get('fits') or {}
    gates = dec.get('gates') or {}
    ch = res.get('chosen')
    cf = fits.get(ch) or {}
    models = {}
    for m, ft in fits.items():
        if not isinstance(ft, dict):
            continue
        sk = bool(ft.get('skipped'))
        models[m] = dict(
            bic=(round(float(ft['bic']), 3)
                 if ft.get('bic') is not None and np.isfinite(ft['bic']) else None),
            rwp_w=(round(float(ft['rwp_w']), 4)
                   if ft.get('rwp_w') is not None and np.isfinite(ft['rwp_w']) else None),
            skipped=sk,
            hard=[str(x)[:90] for x in ((gates.get(m) or {}).get('hard') or [])],
        )
    rt = dec.get('route') or {}
    cov = res.get('coverage') or rt.get('coverage') or {}
    ev = cov.get('evaluated_models') or []
    l1_ran = sum(1 for e in ev if ((e.get('l1') or {}).get('ran')))
    s = res.get('sched') or {}
    out = dict(
        chosen=ch, state=dec.get('state'),
        bic=(round(float(cf['bic']), 3)
             if cf.get('bic') is not None and np.isfinite(cf['bic']) else None),
        rwp_w=(round(float(cf['rwp_w']), 4)
               if cf.get('rwp_w') is not None else None),
        wall_s=round(float(wall), 2),
        n_fits_total=len(fits),
        l1_pool=list(s.get('l1_pool') or []),
        n_l1_ran=l1_ran,
        l0_elapsed_s=s.get('l0_elapsed_s'), l1_elapsed_s=s.get('l1_elapsed_s'),
        n_l0=s.get('n_l0'), n_l0_cache_hits=s.get('n_l0_cache_hits'),
        n_l0_failed=s.get('n_l0_failed'),
        truncated=bool(s.get('truncated') or rt.get('truncated')),
        escalated=bool(rt.get('escalated')),
        early_stop=bool(rt.get('early_stop')),
        search_scope=(s.get('mode') and 'sched') or rt.get('search_scope'),
        search_complete=cov.get('search_complete'),
        declared_n=len(cov.get('declared_models') or (rt.get('first_pool') or [])),
        cov_declared_n=len(cov.get('declared_models') or []),
        cov_evaluated_n=len(ev),
        cov_not_evaluated_n=len(cov.get('not_evaluated_models') or []),
        universe_n=cov.get('universe_n'),
        unrun_n=len(rt.get('unrun_models') or []),
        params=s.get('params'),
        models=models,
    )
    if res.get('search_stages'):
        st = res['search_stages']
        out['search_stages_status'] = (st.get('status')
                                       if isinstance(st, dict) else None)
    if 'search_stages' in res and isinstance(res['search_stages'], dict):
        out['search_stages_status'] = res['search_stages'].get('status')
    return out


def real_so_work(task):
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    _worker_env()
    import fit_cache as fc
    import fit_sched as fs
    ds, tag, f, zre, zim = task
    fc.reset()
    os.environ['SCHED_FP_PRIOR'] = 'order_only'
    t0 = time.perf_counter()
    try:
        res = fs.fit_spectrum_sched(f, zre, zim, auto=True, l0_budget_s=300.0)
        wall = time.perf_counter() - t0
        out = _summarize_run(res, wall)
        out['l1_pool'] = list((res.get('sched') or {}).get('l1_pool') or [])
        out['ok'] = True
    except Exception as e:  # pragma: no cover
        out = dict(ok=False, error=f'{type(e).__name__}: {e}')
    finally:
        os.environ.pop('SCHED_FP_PRIOR', None)
        fc.reset()
    return f'{ds}:{tag}', dict(ds=ds, tag=tag, sched_order=out)


def synth_work(task):
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    _worker_env()
    import fit_cache as fc
    import fit_sched as fs
    import fit_engine as fe
    sid, f, zre, zim = task
    runs = {}
    # 1) prod 快路径（默认 off）
    os.environ.pop('SCHED_FP_PRIOR', None)
    fc.reset()
    t0 = time.perf_counter()
    r = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
    runs['P'] = _summarize_run(r, time.perf_counter() - t0)
    # 2) sched 默认（bonus_union）
    os.environ['SCHED_FP_PRIOR'] = 'bonus_union'
    fc.reset()
    t0 = time.perf_counter()
    r = fs.fit_spectrum_sched(f, zre, zim, auto=True, l0_budget_s=300.0)
    runs['S'] = _summarize_run(r, time.perf_counter() - t0)
    # 3) sched order_only
    os.environ['SCHED_FP_PRIOR'] = 'order_only'
    fc.reset()
    t0 = time.perf_counter()
    r = fs.fit_spectrum_sched(f, zre, zim, auto=True, l0_budget_s=300.0)
    runs['SO'] = _summarize_run(r, time.perf_counter() - t0)
    os.environ.pop('SCHED_FP_PRIOR', None)
    fc.reset()
    return sid, runs


def full_work(task):
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    _worker_env()
    import fit_cache as fc
    import fit_engine as fe
    key, f, zre, zim = task
    fc.reset()
    t0 = time.perf_counter()
    try:
        r = fe.fit_spectrum(f, zre, zim, models=['AUTO_FULL_SEARCH'], auto=True)
        out = _summarize_run(r, time.perf_counter() - t0)
        out['ok'] = True
    except Exception as e:  # pragma: no cover
        out = dict(ok=False, error=f'{type(e).__name__}: {e}')
    fc.reset()
    return key, out


def _pool_for_prod_summary(rec_uncached):
    return (rec_uncached.get('prod') or {})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--stage', default='all',
                    choices=['all', 'real', 'synth1', 'synth2', 'synth', 'full'])
    args = ap.parse_args()

    import sched_eval as se
    t_start = time.time()
    if args.stage != 'all' and OUT.exists():
        out = json.loads(OUT.read_text(encoding='utf-8'))
        out.setdefault('meta', {}).update(
            workers=args.workers, seed_mode='model', cache_dir='',
            script='research/tools/q4_fp_sched_bench.py')
    else:
        out = dict(meta=dict(workers=args.workers, seed_mode='model', cache_dir='',
                             started=time.strftime('%Y-%m-%d %H:%M:%S'),
                             script='research/tools/q4_fp_sched_bench.py'),
                   real={}, synth={}, full_search={}, notes={})

    want_real = args.stage in ('all', 'real')
    want_syn1 = args.stage in ('all', 'synth', 'synth1')
    want_syn2 = args.stage in ('all', 'synth', 'synth2')
    want_full = args.stage in ('all', 'full')

    def _save():
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')

    # ---- 1. 真实 42：sched_order 无缓存；P / S 引用 P40 无缓存表 ----
    if want_real:
        real_tasks = []
        for ds in ('moo3', 'real22', 'stress'):
            dd = se.load_dataset(ds)
            for tag in sorted(dd):
                if f'{ds}:{tag}' in out['real']:
                    continue
                f, zre, zim = dd[tag]
                real_tasks.append((ds, tag, f, zre, zim))
        evals = {ds: json.loads((BANK / f'sched_eval_{ds}.json').read_text(encoding='utf-8'))['results']
                 for ds in ('moo3', 'real22', 'stress')}
        uncs = {ds: json.loads((BANK / f'sched_eval_{ds}_uncached.json').read_text(encoding='utf-8'))['results']
                for ds in ('moo3', 'real22', 'stress')}
        if real_tasks:
            with ProcessPoolExecutor(max_workers=args.workers) as ex:
                futs = [ex.submit(real_so_work, t) for t in real_tasks]
                for i, fu in enumerate(as_completed(futs), 1):
                    k, rec = fu.result()
                    ds, tag = k.split(':', 1)
                    rec['ds'] = ds
                    new_eval = evals[ds][tag]
                    unc_eval = uncs[ds][tag]
                    so = rec['sched_order']
                    so['l1_pool'] = so.get('l1_pool') or []
                    m_so = se.metrics_for(dict(sched=so, oracle_policy=new_eval.get('oracle_policy'),
                                               oracle=new_eval.get('oracle')), oracle_key='auto')
                    s_unc = unc_eval.get('sched') or {}
                    m_s_unc = se.metrics_for(dict(sched=s_unc, oracle_policy=new_eval.get('oracle_policy'),
                                                  oracle=new_eval.get('oracle')), oracle_key='auto')
                    p_unc = unc_eval.get('prod') or {}
                    rec['metrics_so'] = m_so
                    rec['metrics_s_p40unc'] = m_s_unc
                    rec['P_unc_ref'] = dict(chosen=p_unc.get('chosen'), state=p_unc.get('state'),
                                            bic=p_unc.get('bic'), rwp_w=p_unc.get('rwp_w'),
                                            wall_s=p_unc.get('wall_s'), n_fits=p_unc.get('n_fits'))
                    rec['S_unc_ref'] = dict(chosen=s_unc.get('chosen'), state=s_unc.get('state'),
                                            bic=s_unc.get('bic'), rwp_w=s_unc.get('rwp_w'),
                                            wall_s=s_unc.get('wall_s'), n_fits=s_unc.get('n_fits'),
                                            l1_pool=s_unc.get('l1_pool') or [],
                                            l0_elapsed_s=s_unc.get('l0_elapsed_s'),
                                            l1_elapsed_s=s_unc.get('l1_elapsed_s'),
                                            n_l1_pool=len(s_unc.get('l1_pool') or []))
                    rec['state_sched_current'] = (new_eval.get('sched') or {}).get('state')
                    rec['chosen_sched_current'] = (new_eval.get('sched') or {}).get('chosen')
                    out['real'][k] = rec
                    _save()
                    print(f"[real {i}/{len(real_tasks)}] {k[:48]} "
                          f"SO={so.get('chosen')}/{so.get('state')} w={so.get('wall_s')}s "
                          f"L0={so.get('l0_elapsed_s')}s", flush=True)
        out['meta']['real_elapsed_s'] = round(time.time() - t_start, 1)
        _save()

    # ---- 2. 合成 47：P / S / SO 同进程各自无缓存 ----
    rows = [json.loads(ln) for ln in
            (BANK / 'synth_140_20261220.jsonl').read_text(encoding='utf-8').splitlines() if ln.strip()]
    sel47 = rows[::3]
    parts = []
    if want_syn1:
        parts.append(sel47[:24])
    if want_syn2:
        parts.append(sel47[24:])
    for part in parts:
        s_tasks = [(r['id'], r['f'], r['zre'], r['zim']) for r in part
                   if r['id'] not in out['synth']]
        t_s0 = time.time()
        if s_tasks:
            with ProcessPoolExecutor(max_workers=args.workers) as ex:
                futs = [ex.submit(synth_work, t) for t in s_tasks]
                for i, fu in enumerate(as_completed(futs), 1):
                    sid, runs = fu.result()
                    out['synth'][sid] = runs
                    _save()
                    print(f"[synth {i}/{len(s_tasks)}] {sid} "
                          f"P={runs['P']['chosen']}/w{runs['P']['wall_s']} "
                          f"S={runs['S']['chosen']}/w{runs['S']['wall_s']} "
                          f"SO={runs['SO']['chosen']}/w{runs['SO']['wall_s']}", flush=True)
        out['meta']['synth_elapsed_s'] = round(
            float(out['meta'].get('synth_elapsed_s') or 0.0) + (time.time() - t_s0), 1)
        _save()

    # ---- 3. 预先声明子集的 AUTO_FULL_SEARCH ----
    if want_full:
        real_map = {f'{ds}:{tag}': (f, zre, zim)
                    for ds in ('moo3', 'real22', 'stress')
                    for tag, (f, zre, zim) in se.load_dataset(ds).items()}
        real_div = []
        for k, rec in sorted(out['real'].items()):
            so = rec['sched_order']
            pch = (rec.get('P_unc_ref') or {}).get('chosen')
            sch = (rec.get('S_unc_ref') or {}).get('chosen')
            if pch != so.get('chosen') or pch != sch:
                real_div.append(k)
        real_ctrl = [k for k in sorted(out['real']) if k not in real_div][:4]
        real_f_keys = real_div + real_ctrl

        synth_div, synth_clean_ctrl = [], []
        for sid, runs in sorted(out['synth'].items()):
            p, s, so = runs['P'], runs['S'], runs['SO']
            if p['chosen'] != so['chosen'] or p['chosen'] != s['chosen']:
                synth_div.append(sid)
            elif not p['escalated'] and len(synth_clean_ctrl) < 4:
                synth_clean_ctrl.append(sid)
        synth_f_ids = synth_div[:8] + synth_clean_ctrl

        synth_map = {r['id']: (r['f'], r['zre'], r['zim']) for r in sel47}
        f_tasks = [(k, *real_map[k]) for k in real_f_keys] + \
                  [(f'synth:{sid}', *synth_map[sid]) for sid in synth_f_ids]
        f_tasks = [t for t in f_tasks if t[0] not in out['full_search']]
        out['meta']['full_search_selection'] = dict(
            real_divergent=real_div, real_control=real_ctrl,
            synth_divergent_first8=synth_div[:8], synth_divergent_total=len(synth_div),
            synth_clean_control=synth_clean_ctrl)
        t_f0 = time.time()
        if f_tasks:
            with ProcessPoolExecutor(max_workers=args.workers) as ex:
                futs = [ex.submit(full_work, t) for t in f_tasks]
                for i, fu in enumerate(as_completed(futs), 1):
                    key, res = fu.result()
                    out['full_search'][key] = res
                    _save()
                    print(f"[full {i}/{len(f_tasks)}] {key[:50]} "
                          f"F={res.get('chosen')}/{res.get('state')} w={res.get('wall_s')}s "
                          f"status={res.get('search_stages_status')}", flush=True)
        out['meta']['full_search_elapsed_s'] = round(time.time() - t_f0, 1)
        _save()

    out['meta']['last_stage_elapsed_s'] = round(time.time() - t_start, 1)
    _save()
    print('STAGE DONE', args.stage, out['meta']['last_stage_elapsed_s'], 's', flush=True)


if __name__ == '__main__':
    main()
