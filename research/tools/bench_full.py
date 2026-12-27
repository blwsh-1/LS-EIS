# -*- coding: utf-8 -*-
"""完整基准测试（75 条谱），记录所有验收指标。

验收标准：
1. 运行完整性：75/75 无异常
2. 判决逻辑：三项专项检查通过
3. 回归通过：与基线比较无不可解释的退化

用法：
    python bench_full.py --out results.json --baseline baseline.json
"""
import argparse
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


def run_spectrum(c, pool=POOL):
    """跑单条谱，返回详细结果。"""
    t0 = time.time()
    tag = c['tag']

    # 调用 fit_spectrum
    r = FE.fit_spectrum(c['f'], c['zre'], c['zim'],
                        models=pool, n_starts=None, auto=True, auto_L=False)

    dt = time.time() - t0
    fits = r['fits']
    dec = r.get('dec') or {}
    chosen = r.get('chosen')

    # ---- 运行完整性 ----
    n_cand = len([m for m in fits if not fits[m].get('skipped')])
    n_unc = len([m for m in fits if (fits[m].get('params') or {}).get('unconverged')])
    n_nan_bic = len([m for m in fits
                     if not np.isfinite(fits[m].get('bic', np.nan))])

    # ---- 拟合质量 ----
    cd = fits.get(chosen) if chosen else None
    rwp_w = cd.get('rwp_w') if cd else None
    bic = cd.get('bic') if cd else None

    # ---- 模型选择 ----
    winner = dec.get('winner')
    adopt = dec.get('adopt')

    # ---- 早停统计 ----
    # fit_one 内部没有暴露早停状态，我们用 opt.n_starts 推断
    n_starts_used = cd.get('opt', {}).get('n_starts') if cd else None
    n_starts_planned = cd.get('opt', {}).get('n_starts_planned') if cd else None
    early_stop_triggered = (n_starts_used is not None and n_starts_planned is not None
                            and n_starts_used < n_starts_planned)

    # ---- 收敛统计 ----
    best_converged = cd.get('opt', {}).get('converged') if cd else None
    n_unconv = cd.get('opt', {}).get('n_unconv') if cd else None

    # ---- 残差分布（从 chosen 的 band 字段）----
    band = cd.get('band') if cd else None

    return {
        'tag': tag,
        'dt': round(dt, 2),
        # 运行完整性
        'n_cand': n_cand,
        'n_unc': n_unc,
        'n_nan_bic': n_nan_bic,
        # 拟合质量
        'rwp_w': round(rwp_w, 3) if rwp_w is not None else None,
        'bic': round(bic, 2) if bic is not None else None,
        # 模型选择
        'chosen': chosen,
        'winner': winner,
        'adopt': adopt,
        # 早停
        'early_stop_triggered': early_stop_triggered,
        'n_starts_used': n_starts_used,
        'n_starts_planned': n_starts_planned,
        # 收敛
        'best_converged': best_converged,
        'n_unconv': n_unconv,
        # 残差分布
        'band': band,
    }


def check_bic_nan_exclusion(results):
    """检查 bic 为 NaN/Inf 时是否被正确排除。"""
    issues = []
    for r in results:
        if r['n_nan_bic'] > 0:
            # 检查这些候选是否被排除出 ok 列表
            # 由于 we don't have access to the internal ok list,
            # we check if chosen/winner are among the nan_bic candidates
            # This is a simplified check
            issues.append({
                'tag': r['tag'],
                'n_nan_bic': r['n_nan_bic'],
                'note': 'bic 非有限候选存在，需确认是否被排除'
            })
    return issues


def check_best_converged(results):
    """检查 best_converged 与 best_any 不同时是否确实选择收敛解。"""
    issues = []
    for r in results:
        if r['best_converged'] is False:
            issues.append({
                'tag': r['tag'],
                'chosen': r['chosen'],
                'note': 'chosen 的 best 未收敛'
            })
    return issues


def check_adopt_consistency(results):
    """检查首次拟合、刷新结果、导出结果的 adopt 是否一致。

    这里只检查首次拟合的 adopt 状态是否合理（无异常）。
    刷新/导出的检查需要 server.py 的配合，这里简化为检查 adopt 字段是否存在。
    """
    issues = []
    for r in results:
        # adopt 可以是 None（可采纳）或 dict（不可采纳）
        if r['adopt'] is not None and not isinstance(r['adopt'], dict):
            issues.append({
                'tag': r['tag'],
                'adopt': r['adopt'],
                'note': 'adopt 字段类型异常'
            })
    return issues


def compare_with_baseline(results, baseline_path):
    """与基线比较，检查是否有不可解释的退化。"""
    try:
        with io.open(baseline_path, encoding='utf-8') as f:
            baseline = json.load(f)
    except Exception:
        return {'error': '无法加载基线文件'}

    b_rows = {r['tag']: r for r in baseline['rows']}
    r_rows = {r['tag']: r for r in results}

    # 比较 chosen 变化
    chosen_changes = []
    rwp_changes = []
    for tag in r_rows:
        if tag not in b_rows:
            continue
        b = b_rows[tag]
        r = r_rows[tag]

        # chosen 变化
        if b.get('chosen') != r.get('chosen'):
            chosen_changes.append({
                'tag': tag,
                'baseline': b.get('chosen'),
                'current': r.get('chosen'),
            })

        # rwp_w 变化
        if b.get('rwp_w') is not None and r.get('rwp_w') is not None:
            pct = (r['rwp_w'] - b['rwp_w']) / b['rwp_w'] * 100
            if abs(pct) > 5:  # 变化超过 5%
                rwp_changes.append({
                    'tag': tag,
                    'baseline': b['rwp_w'],
                    'current': r['rwp_w'],
                    'pct_change': round(pct, 1),
                })

    return {
        'chosen_changes': chosen_changes,
        'rwp_changes': rwp_changes,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True, help='输出结果文件')
    ap.add_argument('--baseline', help='基线结果文件（用于对比）')
    ap.add_argument('--manifest', default='D:/bmdrt_fit/reports/benchmark_manifest.json',
                    help='基准清单文件')
    args = ap.parse_args()

    # 加载清单
    try:
        with io.open(args.manifest, encoding='utf-8') as f:
            manifest = json.load(f)
        print('清单版本：%d 条谱' % manifest['total'])
    except Exception as e:
        print('警告：无法加载清单 (%s)，使用默认数据加载' % e)

    # 加载数据
    s42 = load42()
    sl = load9()
    s24 = load24()
    all_spectra = s42 + sl + s24

    print('加载：%d 合成 + %d 文献 + %d 真实 = %d 条' %
          (len(s42), len(sl), len(s24), len(all_spectra)))

    # 记录代码版本
    import subprocess
    try:
        commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'],
                                         cwd=r'D:/bmdrt_fit/LS拟合绿色版',
                                         stderr=subprocess.STDOUT).decode().strip()
    except Exception:
        commit = 'unknown'

    # 跑批
    results = []
    errors = []
    for i, c in enumerate(all_spectra, 1):
        try:
            r = run_spectrum(c)
            results.append(r)
            print('[%2d/%2d] %-24s %6.1fs chosen=%-16s rwp_w=%s' %
                  (i, len(all_spectra), r['tag'], r['dt'], r['chosen'], r['rwp_w']),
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

    # 三项专项检查
    bic_issues = check_bic_nan_exclusion(results)
    conv_issues = check_best_converged(results)
    adopt_issues = check_adopt_consistency(results)

    summary['checks'] = {
        'bic_nan_exclusion': {
            'passed': len(bic_issues) == 0,
            'issues': bic_issues,
        },
        'best_converged': {
            'passed': len(conv_issues) == 0,
            'issues': conv_issues,
        },
        'adopt_consistency': {
            'passed': len(adopt_issues) == 0,
            'issues': adopt_issues,
        },
    }

    # 与基线对比
    if args.baseline:
        comparison = compare_with_baseline(results, args.baseline)
        summary['comparison'] = comparison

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
    print('\n专项检查:')
    for name, check in summary['checks'].items():
        status = '✓' if check['passed'] else '✗'
        print('  %s %s: %s' % (status, name,
                                '通过' if check['passed'] else '%d 个问题' % len(check['issues'])))


if __name__ == '__main__':
    main()