# -*- coding: utf-8 -*-
"""Q2 真实谱全池审计（2027-01-01）：按来源分层，64 条。

范围（4 个来源）：
  real22  : 22 条 z3633835/15422339/24564758/15528138/15795175（real_eis_subset）
  moo3    : 14 条 MoO3（moo3_d4_boundary）
  2emc    : 9 条 2EMC1-1（new_models_regress.load_real22 的 2EMC 部分）
  holdout : 19 条 Q13 留出探针（c4_holdout_probe：9 合成 + 10 real_eis/standard）

每条谱跑两路（生产入口 fit_spectrum，BMDRT_SEED_MODE=model，无磁盘缓存）：
  - prod  ：默认 AUTO（现行默认：指纹首轮 + 二档 + 早停 + C4）
  - oracle：全池 U0（76 规范模型）× 完整生产预算，关闭 C4 剪枝与 BIC 前瞻
            → competitive oracle（真实谱无真值，只称「竞争力 oracle」）

派生字段（见 _derive）：
  - chosen_is_admissible：prod chosen 在 oracle 门控下是否可采纳；
  - delta_bic_vs_best_adm：prod chosen 相对 oracle 最优可采纳的 ΔBIC；
  - in_band：是否落在 oracle ΔBIC≤6 竞争带内；
  - clean_winner：oracle 可采纳里第一名与第二名 ΔBIC≥6 的「干净胜出」模型；
  - clean_winner_status：recovered / not_run / prod_hard_rejected /
    prod_other_chosen / prod_lower_bic / unknown；
  - top_band_recall：oracle 竞争带（ΔBIC≤6）模型里，prod 实际评过的比例。

用法（仓库根目录）：
    runtime\\python.exe research\\tools\\real_fullpool_audit.py --workers 7
    runtime\\python.exe research\\tools\\real_fullpool_audit.py --resume --workers 7
    runtime\\python.exe research\\tools\\real_fullpool_audit.py --summarize
输出：research/synth_bank/real_fullpool_audit.json
"""
from __future__ import annotations

import argparse
import json
import os
import statistics as st
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / 'app' / 'panel', ROOT / 'app', ROOT / 'research' / 'tools'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

BANK = ROOT / 'research' / 'synth_bank'
OUT = BANK / 'real_fullpool_audit.json'


# ---------------------------------------------------------------------------
# 数据装载
# ---------------------------------------------------------------------------

def _fingerprint(f, zre, zim):
    import hashlib
    h = hashlib.sha1()
    for a in (f, zre, zim):
        import numpy as np
        h.update(np.asarray(a, float).tobytes())
    return h.hexdigest()[:16]


def _load_all(sources):
    """→ [(source, tag, f, zre, zim, kind, origin)]，跨来源去重并记录。"""
    import numpy as np
    items = []
    if 'real22' in sources:
        import real_eis_subset as rs
        for r in rs.load_subset():
            items.append(('real22', r['tag'], list(map(float, r['f'])),
                          list(map(float, r['zre'])),
                          list(map(float, r['zim'])), 'real',
                          str(r.get('source') or r.get('src') or '')))
    if 'moo3' in sources:
        import moo3_d4_boundary as mb
        for tag, sp in mb.load_spectra().items():
            items.append(('moo3', tag, list(map(float, sp['f'])),
                          list(map(float, sp['zre'])),
                          list(map(float, -np.asarray(sp['nzim'], float))),
                          'real', 'moo3_d4'))
    if '2emc' in sources:
        import new_models_regress as nm
        for r in nm.load_real22():
            if not str(r['tag']).startswith('2EMC'):
                continue
            items.append(('2emc', r['tag'], list(map(float, r['f'])),
                          list(map(float, r['zre'])),
                          list(map(float, r['zim'])), 'real', str(r['src'])))
    if 'holdout' in sources:
        import c4_holdout_probe as ch
        d = ch.load_inputs()
        for tag, v in d.items():
            kind = 'synth' if v['kind'] == 'synth' else 'real'
            items.append(('holdout', tag, list(map(float, v['f'])),
                          list(map(float, v['zre'])),
                          list(map(float, v['zim'])), kind,
                          str(v.get('origin') or '')))
    # 去重（同一谱可能在不同来源重复）
    seen, out, dups = {}, [], []
    for src, tag, f, zre, zim, kind, origin in items:
        fp = _fingerprint(f, zre, zim)
        if fp in seen:
            dups.append(dict(tag=tag, source=src, same_as=seen[fp]))
            continue
        seen[fp] = f'{src}:{tag}'
        out.append(dict(source=src, tag=tag, f=f, zre=zre, zim=zim,
                        kind=kind, origin=origin, fp=fp))
    return out, dups


# ---------------------------------------------------------------------------
# 单谱任务
# ---------------------------------------------------------------------------

def _derive(rec):
    """由 prod / oracle 两路结果派生出审计结论（纯函数，便于复核）。"""
    pr = rec.get('prod') or {}
    orc = rec.get('oracle') or {}
    pm = pr.get('models') or {}
    om = orc.get('models') or {}
    chosen = pr.get('chosen')
    best = orc.get('best_admissible') or {}
    bm = best.get('model')
    bbic = best.get('bic')
    d = {}
    d['chosen'] = chosen
    d['state'] = pr.get('state')
    d['prod_bic'] = pr.get('bic')
    d['prod_rwp'] = pr.get('rwp_w')
    d['oracle_best'] = bm
    d['oracle_best_bic'] = bbic
    d['oracle_best_rwp'] = ((om.get(bm) or {}).get('rwp_w') if bm else None)
    d['n_pass_oracle'] = orc.get('n_pass')
    # chosen 在 oracle 门控下是否可采纳
    if chosen is None or chosen not in om:
        d['chosen_is_admissible'] = None
    else:
        d['chosen_is_admissible'] = bool((om.get(chosen) or {}).get('passed'))
    # ΔBIC / 竞争带
    if pr.get('bic') is not None and bbic is not None:
        d['delta_bic_vs_best_adm'] = round(float(pr['bic']) - float(bbic), 3)
    else:
        d['delta_bic_vs_best_adm'] = None
    # oracle 可采纳按 BIC 排序
    adm = sorted((v['bic'], m) for m, v in om.items()
                 if v.get('passed') and v.get('bic') is not None)
    d['n_admissible'] = len(adm)
    d['top_admissible'] = [dict(model=m, bic=round(b, 2))
                           for b, m in adm[:6]]
    band = [m for b, m in adm if bbic is not None and b <= bbic + 6.0]
    d['band_models'] = band[:12]
    d['band_n'] = len(band)
    # 干净胜出：第二名与第一名 ΔBIC ≥ 6
    cw = None
    if len(adm) >= 1:
        gap = (adm[1][0] - adm[0][0]) if len(adm) >= 2 else float('inf')
        d['second_gap_bic'] = (round(gap, 2) if gap != float('inf')
                               else None)
        if gap >= 6.0:
            cw = adm[0][1]
    d['clean_winner'] = cw
    # 干净胜出是否被 prod 选中；没选中时归因
    status = None
    if cw is not None:
        if chosen == cw:
            status = 'recovered'
        else:
            pf = pm.get(cw)
            of = om.get(cw) or {}
            if pf is None or bool(pf.get('skipped')):
                status = 'not_run'
            else:
                # prod 里它过得去门吗（prod 自己的 gate）
                passed_prod = bool(pf.get('passed'))
                if not passed_prod:
                    status = 'prod_hard_rejected'
                elif (pf.get('bic') is not None and bbic is not None
                      and float(pf['bic']) > float(bbic) + 1.0):
                    status = 'prod_lower_bic'
                elif (of.get('bic') is not None and pf.get('bic') is not None
                      and float(pf['bic']) < float(of['bic']) - 1.0):
                    status = 'prod_better_than_oracle'
                else:
                    status = 'prod_other_chosen'
    d['clean_winner_status'] = status
    # 竞争带召回：oracle 带内模型里 prod 实评过（非 skipped）的比例
    if band:
        ev = [m for m in band if (m in pm and not bool((pm.get(m) or {}).get('skipped')))]
        d['top_band_recall'] = round(len(ev) / len(band), 3)
        d['top_band_evaluated'] = len(ev)
    else:
        d['top_band_recall'] = None
        d['top_band_evaluated'] = 0
    # prod 覆盖信息
    rt = prod_route = rec.get('route') or {}
    d['prod_search_complete'] = rt.get('search_complete')
    d['prod_escalated'] = rt.get('escalated')
    d['prod_early_stop'] = rt.get('early_stop')
    d['prod_n_fits'] = len(pm)
    d['prod_claimed'] = rt.get('claim')
    return d


def work(task):
    os.environ['BMDRT_FIT_CACHE_DIR'] = ''
    for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
        os.environ.setdefault(k, '1')
    os.environ.setdefault('BMDRT_SEED_MODE', 'model')
    for _p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
               str(ROOT / 'research' / 'tools')):
        if _p not in sys.path:
            sys.path.insert(0, _p)
    import numpy as np
    import fit_cache as fc
    import fit_engine as fe
    import fit_pipeline as fp
    import model_registry as mr
    import sched_eval as se

    src, tag, f, zre, zim, kind, origin = task
    f = np.asarray(f, float)
    zre = np.asarray(zre, float)
    zim = np.asarray(zim, float)
    U0 = list(mr.universe())
    rec = dict(source=src, tag=tag, kind=kind, origin=origin, ok=True,
               error=None, n_freq=int(f.size))
    try:
        # 1) 生产默认
        fc.reset()
        t0 = time.perf_counter()
        rp = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
        wp = time.perf_counter() - t0
        rec['prod'] = se._res_summary(rp, wp)
        dec = rp.get('dec') or {}
        rt = dec.get('route') or {}
        rec['route'] = dict(
            escalated=rt.get('escalated'),
            early_stop=rt.get('early_stop'),
            search_complete=rt.get('search_complete'),
            claim=rt.get('claim'),
            first_pool=list(rt.get('first_pool') or []),
            first_n=rt.get('first_n'),
            threshold=rt.get('threshold'),
            coverage=rt.get('coverage'),
            unrun_n=len(rt.get('unrun_models') or []),
            unrun_sample=list(rt.get('unrun_models') or [])[:20],
        )
        # 2) 全池 competitive oracle
        fc.reset()
        oa, ob = fp.PRUNE_CORR, fp._lookahead_stop
        fp.PRUNE_CORR = 10.0
        fp._lookahead_stop = lambda *a, **k: (None, '')
        try:
            t0 = time.perf_counter()
            ro = fe.fit_spectrum(f, zre, zim, models=U0, auto=True)
            wo = time.perf_counter() - t0
            rec['oracle'] = se._oracle_summary(ro, wo)
        finally:
            fp.PRUNE_CORR, fp._lookahead_stop = oa, ob
        rec['derived'] = _derive(rec)
    except Exception as e:                       # pragma: no cover
        import traceback
        rec['ok'] = False
        rec['error'] = f'{type(e).__name__}: {e}'
        rec['trace'] = traceback.format_exc()[-800:]
    return rec


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------

def summarize(rows):
    out = {}
    by_src = {}
    for r in rows:
        by_src.setdefault(r['source'], []).append(r)

    def _agg(sub):
        ok = [r for r in sub if r.get('ok') and r.get('derived')]
        ds = [r['derived'] for r in ok]
        n = len(ok)
        bw = [r for r in ok if r['derived'].get('clean_winner')]
        st_cnt = Counter(d['clean_winner_status'] for d in ds
                         if d.get('clean_winner'))
        gaps = [d['delta_bic_vs_best_adm'] for d in ds
                if d['delta_bic_vs_best_adm'] is not None]
        return dict(
            n=len(sub), ok=n,
            states=dict(Counter(d['state'] for d in ds)),
            n_with_oracle_admissible=sum(
                1 for d in ds if (d.get('n_admissible') or 0) > 0),
            chosen_admissible=dict(
                yes=sum(1 for d in ds if d.get('chosen_is_admissible') is True),
                no=sum(1 for d in ds if d.get('chosen_is_admissible') is False),
                unknown=sum(1 for d in ds
                            if d.get('chosen_is_admissible') is None)),
            in_band=sum(1 for d in ds if (d.get('delta_bic_vs_best_adm') is not None
                                          and d['delta_bic_vs_best_adm'] <= 6.0)),
            delta_bic_mean=(round(st.mean(gaps), 2) if gaps else None),
            delta_bic_median=(round(st.median(gaps), 2) if gaps else None),
            delta_bic_max=(round(max(gaps), 2) if gaps else None),
            clean_winner_n=len(bw),
            clean_winner_status=dict(st_cnt),
            clean_winner_recovered=st_cnt.get('recovered', 0),
            top_band_recall_mean=(
                round(st.mean([d['top_band_recall'] for d in ds
                               if d.get('top_band_recall') is not None]), 3)
                if any(d.get('top_band_recall') is not None for d in ds)
                else None),
            prod_search_complete=sum(
                1 for d in ds if d.get('prod_search_complete') is True),
            prod_escalated=sum(1 for d in ds if d.get('prod_escalated')),
            wall_prod_mean=(
                round(st.mean([r['prod']['wall_s'] for r in ok]), 1)
                if ok else None),
            wall_oracle_mean=(
                round(st.mean([r['oracle']['wall_s'] for r in ok]), 1)
                if ok else None),
        )

    out['by_source'] = {s: _agg(sub) for s, sub in sorted(by_src.items())}
    out['all'] = _agg(rows)
    # 干净胜出模型频次（Q6 真实证据：哪些模型真实谱上干净胜出）
    freq = Counter()
    for r in rows:
        cw = ((r.get('derived') or {}).get('clean_winner'))
        if cw:
            freq[cw] += 1
    out['clean_winner_freq'] = dict(freq.most_common())
    # 全部可采纳模型出现频次（top-k）
    adm_freq = Counter()
    for r in rows:
        for x in ((r.get('derived') or {}).get('top_admissible') or []):
            adm_freq[x['model']] += 1
    out['top6_admissible_freq'] = dict(adm_freq.most_common())
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--sources', default='real22,moo3,2emc,holdout')
    ap.add_argument('--workers', type=int, default=7)
    ap.add_argument('--out', default=str(OUT))
    ap.add_argument('--resume', action='store_true')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--summarize', action='store_true')
    args = ap.parse_args(argv)

    out_path = Path(args.out)
    data = {'meta': {}, 'results': {}}
    if args.resume and out_path.exists():
        try:
            data = json.loads(out_path.read_text(encoding='utf-8'))
        except Exception:
            data = {'meta': {}, 'results': {}}
    rows = data.get('results') or {}

    if not args.summarize:
        srcs = [s.strip() for s in args.sources.split(',') if s.strip()]
        items, dups = _load_all(srcs)
        data['meta'].update(dict(
            generated='2027-01-01', script='research/tools/real_fullpool_audit.py',
            sources=srcs, duplicates=dups,
            n_items=len(items), workers=args.workers))
        todo = [it for it in items if f"{it['source']}:{it['tag']}" not in rows]
        if args.limit:
            todo = todo[:args.limit]
        print('items', len(items), 'dups', len(dups), 'todo', len(todo), flush=True)
        t0 = time.time()
        with ProcessPoolExecutor(max_workers=args.workers) as ex:
            futs = {}
            for it in todo:
                task = (it['source'], it['tag'], it['f'], it['zre'], it['zim'],
                        it['kind'], it['origin'])
                futs[ex.submit(work, task)] = it
            done_n = 0
            for fu in as_completed(futs):
                it = futs[fu]
                try:
                    rec = fu.result()
                except Exception as e:
                    rec = dict(source=it['source'], tag=it['tag'],
                               kind=it['kind'], ok=False,
                               error=f'{type(e).__name__}: {e}')
                rec['fp'] = it['fp']
                rows[f"{it['source']}:{it['tag']}"] = rec
                done_n += 1
                dv = rec.get('derived') or {}
                print('[%3d/%3d] %-8s %-46s ok=%s prod=%s oracle=%s state=%s '
                      'gap=%s cw=%s/%s'
                      % (done_n, len(todo), rec.get('source'),
                         str(rec.get('tag'))[:46], rec.get('ok'),
                         ((rec.get('prod') or {}).get('wall_s')),
                         ((rec.get('oracle') or {}).get('wall_s')),
                         dv.get('state'), dv.get('delta_bic_vs_best_adm'),
                         dv.get('clean_winner'), dv.get('clean_winner_status')),
                      flush=True)
                if done_n % 4 == 0 or done_n == len(todo):
                    data['results'] = rows
                    data['summary'] = summarize(list(rows.values()))
                    data['meta']['elapsed_s'] = round(time.time() - t0, 1)
                    out_path.write_text(json.dumps(data, ensure_ascii=False,
                                                   indent=1), encoding='utf-8')
        data['results'] = rows
        data['meta']['elapsed_s'] = round(time.time() - t0, 1)

    data['summary'] = summarize(list(rows.values()))
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                        encoding='utf-8')
    print(json.dumps(data['summary'], ensure_ascii=False, indent=1))
    print('->', out_path)


if __name__ == '__main__':
    main()
