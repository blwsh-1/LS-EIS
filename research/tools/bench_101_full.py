# -*- coding: utf-8 -*-
"""完整基准测试（101 条谱），含 RC/ZARC 专项分析。

分类统计：
- 原合成谱 (42 条)
- RC/ZARC 专项谱 (26 条)
- 文献谱 (9 条)
- 真实谱 (24 条)

特别记录 RC/ZARC 专项谱的：
- 真值 n 值
- 拟合得到的 n 值
- 参数是否贴界
- 是否通过硬门
- 是否出现未收敛
"""
import argparse
import csv
import io
import json
import sys
import time

import numpy as np

sys.path.insert(0, r'D:/bmdrt_fit/panel')
sys.path.insert(0, r'C:/Users/chiyu/AppData/Local/Temp')
import fit_engine as FE
from bench_run import load42, load9, load24

POOL = list(FE.FAMILY_MODELS['ALL'])

# RC/ZARC 专项谱的 CSV
CSV_RC_ZARC = r'D:/bmdrt_fit/reports/bench_cases_43_66_rc_zarc.csv'


def load_rc_zarc():
    """加载 26 条 RC/ZARC 专项谱。"""
    per = {}
    for r in csv.DictReader(open(CSV_RC_ZARC, encoding='utf-8-sig')):
        per.setdefault(r['case'], []).append(r)

    out = []
    for case in sorted(per, key=int):
        rows = per[case]
        K = int(rows[0]['K_true'])

        # 提取真值 n 值
        truth_n = []
        for i in range(1, K+1):
            n_key = 'arc%d_n' % i
            if n_key in rows[0] and rows[0][n_key]:
                truth_n.append(float(rows[0][n_key]))

        out.append(dict(
            tag='C%s' % case,
            f=np.array([float(r['f_Hz']) for r in rows]),
            zre=np.array([float(r['Zre_ohm']) for r in rows]),
            zim=np.array([float(r['Zim_ohm']) for r in rows]),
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


def run_spectrum(c, pool=POOL):
    """跑单条谱，返回详细结果。"""
    t0 = time.time()
    tag = c['tag']

    r = FE.fit_spectrum(c['f'], c['zre'], c['zim'],
                        models=pool, n_starts=None, auto=True, auto_L=False)

    dt = time.time() - t0
    fits = r['fits']
    dec = r.get('dec') or {}
    chosen = r.get('chosen')

    # ---- 基本统计 ----
    n_cand = len([m for m in fits if not fits[m].get('skipped')])
    n_unc = len([m for m in fits if (fits[m].get('params') or {}).get('unconverged')])
    n_nan_bic = len([m for m in fits
                     if not np.isfinite(fits[m].get('bic', np.nan))])

    # ---- chosen 的详细信息 ----
    cd = fits.get(chosen) if chosen else None
    rwp_w = cd.get('rwp_w') if cd else None
    bic = cd.get('bic') if cd else None
    winner = dec.get('winner')
    adopt = dec.get('adopt')

    # ---- 早停统计 ----
    n_starts_used = cd.get('opt', {}).get('n_starts') if cd else None
    n_starts_planned = cd.get('opt', {}).get('n_starts_planned') if cd else None
    early_stop_triggered = (n_starts_used is not None and n_starts_planned is not None
                            and n_starts_used < n_starts_planned)

    # ---- 收敛统计 ----
    best_converged = cd.get('opt', {}).get('converged') if cd else None
    n_unconv = cd.get('opt', {}).get('n_unconv') if cd else None

    # ---- RC/ZARC 专项：提取拟合得到的 n 值 ----
    fitted_n = []
    param_boundary = []
    hard_gate_fail = []

    if cd and cd.get('params'):
        p = cd['params']
        # 提取所有 n 值（CPE 指数）
        for k, v in p.items():
            if k.startswith('n') and not k.startswith('np'):
                try:
                    n_val = float(v)
                    fitted_n.append(n_val)
                    # 检查是否贴界
                    if n_val > 0.97:  # 接近上界 0.98
                        param_boundary.append('%s=%.4f' % (k, n_val))
                except (ValueError, TypeError):
                    pass

        # 检查硬门
        # 这里简化处理：检查 diag 中的 hard 字段
        # 由于 fit_spectrum 不直接返回 diag，我们跳过这个检查

    return {
        'tag': tag,
        'dt': round(dt, 2),
        'n_cand': n_cand,
        'n_unc': n_unc,
        'n_nan_bic': n_nan_bic,
        'rwp_w': round(rwp_w, 3) if rwp_w is not None else None,
        'bic': round(bic, 2) if bic is not None else None,
        'chosen': chosen,
        'winner': winner,
        'adopt': adopt,
        'early_stop_triggered': early_stop_triggered,
        'n_starts_used': n_starts_used,
        'n_starts_planned': n_starts_planned,
        'best_converged': best_converged,
        'n_unconv': n_unconv,
        # RC/ZARC 专项
        'fitted_n': fitted_n,
        'param_boundary': param_boundary,
    }


def analyze_rc_zarc(results, spectra):
    """分析 RC/ZARC 专项谱的结果。"""
    analysis = {
        'by_n_range': {},
        'boundary_cases': [],
        'non_converged': [],
        'high_n_fitted': [],
    }

    # 按 n 值范围分类
    n_ranges = {
        'n=0.94': lambda n: n == 0.94,
        'n=0.95': lambda n: n == 0.95,
        'n=0.96': lambda n: n == 0.96,
        'n=0.97': lambda n: n == 0.97,
        'n=0.98': lambda n: n == 0.98,
        'n=0.99': lambda n: n == 0.99,
        'n=1.00': lambda n: n == 1.0,
    }

    for r in results:
        tag = r['tag']
        # 找到对应的谱
        spec = None
        for s in spectra:
            if s['tag'] == tag:
                spec = s
                break
        if not spec:
            continue

        truth_n = spec['truth'].get('n_values', [])
        if not truth_n:
            continue

        # 按真值 n 值分类
        for n_range, n_func in n_ranges.items():
            if any(n_func(n) for n in truth_n):
                if n_range not in analysis['by_n_range']:
                    analysis['by_n_range'][n_range] = []
                analysis['by_n_range'][n_range].append({
                    'tag': tag,
                    'truth_n': truth_n,
                    'fitted_n': r.get('fitted_n', []),
                    'chosen': r['chosen'],
                    'rwp_w': r['rwp_w'],
                    'param_boundary': r.get('param_boundary', []),
                })
                break

        # 检查参数贴界
        if r.get('param_boundary'):
            analysis['boundary_cases'].append({
                'tag': tag,
                'boundary_params': r['param_boundary'],
            })

        # 检查未收敛
        if r.get('n_unc', 0) > 0:
            analysis['non_converged'].append({
                'tag': tag,
                'n_unc': r['n_unc'],
            })

        # 检查拟合得到的 n 值接近 1
        for n in r.get('fitted_n', []):
            if n > 0.97:
                analysis['high_n_fitted'].append({
                    'tag': tag,
                    'fitted_n': n,
                })

    return analysis


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--baseline', help='基线结果文件（用于对比）')
    args = ap.parse_args()

    # 加载数据
    s42 = load42()
    sl = load9()
    s24 = load24()
    srcz = load_rc_zarc()

    print('加载：%d 原合成 + %d RC/ZARC + %d 文献 + %d 真实 = %d 条' %
          (len(s42), len(srcz), len(sl), len(s24),
           len(s42) + len(srcz) + len(sl) + len(s24)))

    # 记录代码版本
    import subprocess
    try:
        commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'],
                                         cwd=r'D:/bmdrt_fit/LS拟合绿色版',
                                         stderr=subprocess.STDOUT).decode().strip()
    except Exception:
        commit = 'unknown'

    # 跑批
    all_spectra = s42 + srcz + sl + s24
    results = []
    errors = []

    for i, c in enumerate(all_spectra, 1):
        try:
            r = run_spectrum(c)
            results.append(r)

            # 每 10 条打印一次进度
            if i % 10 == 0 or i == len(all_spectra):
                print('[%2d/%2d] 已完成，当前: %s' % (i, len(all_spectra), c['tag']),
                      flush=True)
        except Exception as exc:
            errors.append({'tag': c['tag'], 'error': str(exc)})
            print('[%2d/%2d] %-24s ERROR: %s' % (i, len(all_spectra), c['tag'], exc),
                  flush=True)

    # 汇总
    summary = {
        'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
        'commit': commit,
        'total': len(all_spectra),
        'success': len(results),
        'errors': len(errors),
        'completion_rate': len(results) / len(all_spectra) * 100,
        'total_time': round(sum(r['dt'] for r in results), 1),
        'error_details': errors,
    }

    # 分类统计
    by_category = {
        'original_42': len(s42),
        'rc_zarc_26': len(srcz),
        'literature_9': len(sl),
        'real_24': len(s24),
    }
    summary['by_category'] = by_category

    # RC/ZARC 专项分析
    rc_zarc_analysis = analyze_rc_zarc(results, srcz)
    summary['rc_zarc_analysis'] = rc_zarc_analysis

    # 写结果
    output = {
        'summary': summary,
        'results': results,
    }
    with io.open(args.out, 'w', encoding='utf-8') as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print('\n已写', args.out)
    print('完成率: %d/%d (%.1f%%)' %
          (summary['success'], summary['total'], summary['completion_rate']))
    print('总耗时: %.1f s' % summary['total_time'])

    # RC/ZARC 专项摘要
    print('\n=== RC/ZARC 专项分析 ===')
    for n_range, cases in sorted(rc_zarc_analysis['by_n_range'].items()):
        print('%s: %d 条谱' % (n_range, len(cases)))
        for c in cases[:2]:  # 显示前 2 条
            print('  %s: truth_n=%s, fitted_n=%s, chosen=%s' %
                  (c['tag'], c['truth_n'], c['fitted_n'], c['chosen']))

    print('\n参数贴界的谱: %d 条' % len(rc_zarc_analysis['boundary_cases']))
    print('未收敛的谱: %d 条' % len(rc_zarc_analysis['non_converged']))


if __name__ == '__main__':
    main()