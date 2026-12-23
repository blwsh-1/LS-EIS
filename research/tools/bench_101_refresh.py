# -*- coding: utf-8 -*-
"""Stage C：101 条基准刷新（P9 冻结后，可恢复的 92 条）。

背景与口径
-----------
旧基线 `research/reports/bench_101_baseline.json`（commit 1a6fc0b，2026-12-13）
用 `bench_101_full.py` 跑 101 条：42 合成 + 26 RC/ZARC + 9 文献 + 24 真实。
其数据加载器 `bench_run.py: load42/load9/load24` 在系统临时目录、已删除，
本脚本把能恢复的 92 条改为仓库内自包含加载：

  * 42 合成   → research/reports/bench_cases_1_42.csv（列入库）
  * 26 RC/ZARC → research/reports/bench_cases_43_66_rc_zarc.csv（case 43..68）
  * 24 真实   → research/reports/bench_cases_real24.json
                （由 extract_bench_real24.py 从 2026-12-15 工作区快照提取，
                 与旧基线逐条数值吻合；旧 state.json 已被更新，缺 1/2EMC1-1）
  * 9 文献    → **不可恢复**：`load9` 源码、谱数组、真值参数在任何快照/git
                中都不存在。输出里单列 `literature_9` 状态，不伪造数据。

两种池
------
  --pool all    FE.FAMILY_MODELS['ALL'] 当前 75 模型（生产全池口径）
  --pool legacy 旧 30 模型池（= 1a6fc0b `ALL`：VK_SCAN 18 + NA_NESTED 8 +
                P_POOL 4），用于区分「代码改动」与「扩池」各自的影响。

两者都用 `FE.fit_spectrum(f,zre,zim, models=POOL, n_starts=None, auto=True,
auto_L=False)`，与旧 `bench_101_full.run_spectrum` 完全同参。

用法：
    python research/tools/bench_101_refresh.py --pool all   --out research/reports/bench_101_refresh.json
    python research/tools/bench_101_refresh.py --pool legacy --out research/reports/bench_101_refresh_legacy30.json
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import subprocess
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

# 多进程拟合时每个 worker 必须单线程 BLAS：默认 OpenBLAS 会按核数再开线程，
# 7 worker × 8 线程 → 内存分配失败（实测 BrokenProcessPool）。
for _k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_k, '1')

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / 'research' / 'reports'
CSV42 = REPORTS / 'bench_cases_1_42.csv'
CSV_RCZARC = REPORTS / 'bench_cases_43_66_rc_zarc.csv'
JSON24 = REPORTS / 'bench_cases_real24.json'

# 旧 30 模型池中「后来新增」的 P 族名字（用于从当前 ALL 反推旧 ALL）
NEW_P_AFTER_BASELINE = {
    'P-arcRL', 'P-3arcRL', 'P-RW', 'P-arcRL1', 'P-2arc-LR', 'P-arcRL-mix',
    'P-2arc-Win', 'P-par2-W', 'P-arcLpar',
}


# --------------------------------------------------------------------------
# 数据加载（自包含；字段与旧 bench_run.load42/load24、bench_101_full.load_rc_zarc 同）
# --------------------------------------------------------------------------
def load42():
    per = {}
    with open(CSV42, encoding='utf-8-sig') as fh:
        for r in csv.DictReader(fh):
            per.setdefault(r['case'], []).append(r)
    out = []
    for case in sorted(per, key=int):
        rows = per[case]
        out.append(dict(
            tag='C%s' % case,
            f=[float(r['f_Hz']) for r in rows],
            zre=[float(r['Zre_ohm']) for r in rows],
            zim=[float(r['Zim_ohm']) for r in rows],
            truth=dict(
                K=int(rows[0]['K_true']),
                diff=rows[0]['diff_true'],
                layout=rows[0]['layout'],
                noise=float(rows[0]['noise']),
                seed=rows[0]['seed'],
            ),
        ))
    return out


def load_rc_zarc():
    per = {}
    with open(CSV_RCZARC, encoding='utf-8-sig') as fh:
        for r in csv.DictReader(fh):
            per.setdefault(r['case'], []).append(r)
    out = []
    for case in sorted(per, key=int):
        rows = per[case]
        K = int(rows[0]['K_true'])
        truth_n = []
        for i in range(1, K + 1):
            n_key = 'arc%d_n' % i
            if n_key in rows[0] and rows[0][n_key]:
                truth_n.append(float(rows[0][n_key]))
        out.append(dict(
            tag='C%s' % case,
            f=[float(r['f_Hz']) for r in rows],
            zre=[float(r['Zre_ohm']) for r in rows],
            zim=[float(r['Zim_ohm']) for r in rows],
            truth=dict(
                K=K,
                diff=rows[0]['diff_true'],
                layout=rows[0]['layout'],
                noise=float(rows[0]['noise']),
                seed=rows[0]['seed'],
                n_values=truth_n,
            ),
        ))
    return out


def load_real24():
    d = json.load(io.open(JSON24, encoding='utf-8'))
    out = []
    for s in d['spectra']:
        out.append(dict(
            tag=s['tag'],
            f=s['f'], zre=s['zre'], zim=s['zim'],
            truth=dict(n=int(s.get('n') or len(s['f']))),
        ))
    return out


# --------------------------------------------------------------------------
# 工作进程
# --------------------------------------------------------------------------
def _pool(kind):
    sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
    import fit_engine as FE
    allp = list(FE.FAMILY_MODELS['ALL'])
    if kind == 'all':
        return list(allp)
    legacy = [m for m in allp
              if not m.startswith('X-') and m not in NEW_P_AFTER_BASELINE]
    return legacy


def _worker(task):
    kind, tag, f, zre, zim = task
    try:
        sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]
        import numpy as np
        import fit_engine as FE
        pool = _pool(kind)
        t0 = time.time()
        r = FE.fit_spectrum(np.asarray(f, float), np.asarray(zre, float),
                            np.asarray(zim, float), models=pool,
                            n_starts=None, auto=True, auto_L=False)
        dt = time.time() - t0
        fits = r.get('fits') or {}
        dec = r.get('dec') or {}
        chosen = r.get('chosen')
        n_cand = len([m for m in fits if not fits[m].get('skipped')])
        n_unc = len([m for m in fits
                     if (fits[m].get('params') or {}).get('unconverged')])
        n_nan_bic = len([m for m in fits
                         if not np.isfinite(fits[m].get('bic', np.nan))])
        cd = fits.get(chosen) if chosen else None
        rwp_w = cd.get('rwp_w') if cd else None
        bic = cd.get('bic') if cd else None
        opt = (cd or {}).get('opt') or {}
        nsu, nsp = opt.get('n_starts'), opt.get('n_starts_planned')
        es = (nsu is not None and nsp is not None and nsu < nsp)
        fitted_n, pbound = [], []
        params = (cd or {}).get('params') or {}
        for k, v in params.items():
            if k.startswith('n') and not k.startswith('np'):
                try:
                    nv = float(v)
                    fitted_n.append(nv)
                    if nv > 0.97:
                        pbound.append('%s=%.4f' % (k, nv))
                except (ValueError, TypeError):
                    pass
        return tag, {
            'tag': tag,
            'dt': round(dt, 2),
            'n_cand': n_cand,
            'n_unc': n_unc,
            'n_nan_bic': n_nan_bic,
            'rwp_w': round(rwp_w, 3) if rwp_w is not None else None,
            'rwp_w_raw': (float(rwp_w) if rwp_w is not None else None),
            'bic': round(bic, 2) if bic is not None else None,
            'chosen': chosen,
            'winner': dec.get('winner'),
            'adopt': dec.get('adopt'),
            'state': dec.get('state'),
            'early_stop_triggered': es,
            'n_starts_used': nsu,
            'n_starts_planned': nsp,
            'best_converged': opt.get('converged'),
            'n_unconv': opt.get('n_unconv'),
            'fitted_n': fitted_n,
            'param_boundary': pbound,
        }
    except Exception:
        return tag, {'tag': tag, 'error': traceback.format_exc()[-800:]}


def analyze_rc_zarc(results, spectra):
    """沿用 bench_101_full.analyze_rc_zarc 的口径。"""
    analysis = {'by_n_range': {}, 'boundary_cases': [],
                'non_converged': [], 'high_n_fitted': []}
    n_ranges = {
        'n=0.94': lambda n: n == 0.94, 'n=0.95': lambda n: n == 0.95,
        'n=0.96': lambda n: n == 0.96, 'n=0.97': lambda n: n == 0.97,
        'n=0.98': lambda n: n == 0.98, 'n=0.99': lambda n: n == 0.99,
        'n=1.00': lambda n: n == 1.0,
    }
    by_tag = {s['tag']: s for s in spectra}
    for r in results:
        spec = by_tag.get(r['tag'])
        if not spec:
            continue
        truth_n = spec['truth'].get('n_values', [])
        if not truth_n:
            continue
        for n_range, n_func in n_ranges.items():
            if any(n_func(n) for n in truth_n):
                analysis['by_n_range'].setdefault(n_range, []).append({
                    'tag': r['tag'], 'truth_n': truth_n,
                    'fitted_n': r.get('fitted_n', []),
                    'chosen': r['chosen'], 'rwp_w': r['rwp_w'],
                    'param_boundary': r.get('param_boundary', []),
                })
                break
        if r.get('param_boundary'):
            analysis['boundary_cases'].append(
                {'tag': r['tag'], 'boundary_params': r['param_boundary']})
        if r.get('n_unc', 0) > 0:
            analysis['non_converged'].append(
                {'tag': r['tag'], 'n_unc': r['n_unc']})
        for n in r.get('fitted_n', []):
            if n > 0.97:
                analysis['high_n_fitted'].append(
                    {'tag': r['tag'], 'fitted_n': n})
    return analysis


def _git(*args):
    try:
        return subprocess.check_output(
            ['git'] + list(args), cwd=str(ROOT),
            stderr=subprocess.STDOUT).decode('utf-8', 'replace').strip()
    except Exception:
        return 'unknown'


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--pool', choices=['all', 'legacy'], default='all')
    ap.add_argument('--out', default=None)
    ap.add_argument('--workers', type=int, default=7)
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--only', default=None,
                    help='逗号分隔的 tag 前缀过滤（冒烟用）')
    a = ap.parse_args(argv)

    s42 = load42()
    srcz = load_rc_zarc()
    s24 = load_real24()
    all_specs = s42 + srcz + s24
    if a.only:
        pref = a.only.split(',')
        all_specs = [c for c in all_specs
                     if any(c['tag'] == p or c['tag'].startswith(p) for p in pref)]
    if a.limit:
        all_specs = all_specs[:a.limit]

    out_path = a.out or str(REPORTS / (
        'bench_101_refresh.json' if a.pool == 'all'
        else 'bench_101_refresh_legacy30.json'))

    pool_names = _pool(a.pool)
    commit = _git('rev-parse', 'HEAD')
    dirty = bool(_git('status', '--porcelain'))
    print('pool=%s n=%d  spectra=%d  commit=%s dirty=%s' %
          (a.pool, len(pool_names), len(all_specs), commit[:10], dirty),
          flush=True)

    # 断点续跑：边跑边写 .partial.json；重跑时跳过已完成的 tag
    partial = out_path + '.partial.json'
    res = {}
    if os.path.exists(partial):
        try:
            with io.open(partial, encoding='utf-8') as fh:
                res = json.load(fh)
            res = {k: v for k, v in res.items() if not v.get('error')}
        except Exception:
            res = {}
    todo = [c for c in all_specs if c['tag'] not in res]
    if res:
        print('resume: %d done, %d todo' % (len(res), len(todo)), flush=True)

    tasks = [(a.pool, c['tag'], c['f'], c['zre'], c['zim']) for c in todo]
    errors = []
    t0 = time.time()
    _last = [time.time()]

    def _save():
        with io.open(partial, 'w', encoding='utf-8') as fh:
            json.dump(res, fh, ensure_ascii=False)

    if tasks:
        with ProcessPoolExecutor(max_workers=a.workers) as ex:
            futs = [ex.submit(_worker, t) for t in tasks]
            done = 0
            for fu in as_completed(futs):
                tag, r = fu.result()
                done += 1
                if r.get('error'):
                    errors.append(r)
                    print('  [%3d/%d] %-24s ERROR' % (done, len(tasks), tag),
                          flush=True)
                else:
                    res[tag] = r
                    _save()
                    if done % 10 == 0 or done == len(tasks) or \
                            time.time() - _last[0] > 60:
                        _last[0] = time.time()
                        print('  [%3d/%d] %-24s chosen=%-18s rwp=%s (%.0fs)' % (
                            done, len(tasks), tag, r['chosen'], r['rwp_w'],
                            time.time() - t0), flush=True)

    results = [res[c['tag']] for c in s42 + srcz + s24 if c['tag'] in res]
    wall = time.time() - t0
    by_cat = {
        'original_42': len([c for c in s42 if c['tag'] in res]),
        'rc_zarc_26': len([c for c in srcz if c['tag'] in res]),
        'real_24': len([c for c in s24 if c['tag'] in res]),
        'literature_9': 0,
    }
    summary = {
        'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
        'commit': commit,
        'dirty': dirty,
        'pool_kind': a.pool,
        'pool_size': len(pool_names),
        'pool_models': pool_names,
        'total': len(all_specs),
        'success': len(results),
        'errors': len(errors),
        'completion_rate': (len(results) / len(all_specs) * 100
                            if all_specs else 0.0),
        'sum_dt': round(sum(r['dt'] for r in results), 1),
        'wall_s': round(wall, 1),
        'workers': a.workers,
        'by_category': by_cat,
        'literature_9': {
            'status': 'unrecoverable',
            'reason': 'bench_run.load9 源码/谱数组/真值参数已随临时脚本删除，'
                      '任何快照与 git 历史中均不存在；不伪造数据',
            'tags': ['P-3branch', 'P-ads', 'P-4branch', 'N-nested2-Qb',
                     'N-nested2-R', 'N-nested1-W', 'N-nested1-Ws',
                     'N-nested1-Wo', 'T17_bmdrt_nested1'],
        },
        'error_details': errors,
    }
    if srcz:
        summary['rc_zarc_analysis'] = analyze_rc_zarc(results, srcz)

    with io.open(out_path, 'w', encoding='utf-8') as fh:
        json.dump({'summary': summary, 'results': results}, fh,
                  ensure_ascii=False, indent=2)
    print('\nwrote', out_path)
    print('success %d/%d  sum_dt %.1fs  wall %.0fs' %
          (summary['success'], summary['total'], summary['sum_dt'], wall))


if __name__ == '__main__':
    main()
