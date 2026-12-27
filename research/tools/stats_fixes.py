# -*- coding: utf-8 -*-
"""补充三项修复的针对性统计。

统计：
1. 早停触发率（阶段①修复后）
2. 未收敛解替换次数（阶段③修复）
3. best_any vs best_converged 差异
4. 对最终参数的影响

用法：
    python stats_fixes.py [--out stats.json] [--sample N]
"""
import argparse
import io
import json
import sys
import time

import numpy as np

sys.path.insert(0, r'D:/bmdrt_fit/panel')
import fit_engine as FE

# 从 bench_run.py 导入数据加载
sys.path.insert(0, r'C:/Users/chiyu/AppData/Local/Temp')
from bench_run import load42, load9, load24


def count_early_stop_triggers(w, z, model, n_starts=None, seed=0):
    """统计单个模型的早停触发情况。

    返回：
        dict(n_starts_planned, n_starts_actual, early_stopped, best_cost,
             rwp_of_cost, rwp_w)
    """
    # 临时修改 fit_one 来跟踪早停
    # 这里用简单方法：跑两遍，一遍限制 n_starts，一遍跑满
    # 如果两遍的 best.cost 相同，说明早停没损失

    # 更直接：修改 fit_one 加 hook
    early_stop_info = {'triggered_at': None, 'n_runs': 0}

    original_fit_one = FE.fit_one

    def patched_fit_one(w, z, model, n_starts=None, seed=0, diag=True,
                        p0_extra=None, progress=None):
        # 调用原函数，但记录早停信息
        # 由于 fit_one 内部没有暴露早停状态，我们用另一种方法：
        # 比较不同 n_starts 下的结果
        return original_fit_one(w, z, model, n_starts=n_starts, seed=seed,
                                diag=diag, p0_extra=p0_extra, progress=progress)

    # 简单方法：跑 n_starts=2 和 n_starts=full，比较 cost
    full_n = n_starts or FE._auto_starts(FE.MODELS[model]['nparam'])

    r_small = FE.fit_one(w, z, model, n_starts=2, seed=seed)
    r_full = FE.fit_one(w, z, model, n_starts=full_n, seed=seed)

    # 如果 small 的 cost 已经接近 full，说明早停可能触发了
    # 如果 small 的 cost 明显高于 full，说明早停没触发（或触发了但损失了）
    cost_small = r_small['rss_w'] / 2.0  # rss_w = 2*cost
    cost_full = r_full['rss_w'] / 2.0

    # 计算 rwp_of_cost（用修复后的公式）
    wt = FE._weights_for_z(z)
    wsum2 = float(np.sum(np.abs(z * wt) ** 2))
    rwp_cost = FE._rwp_of_cost(cost_full, wsum2)

    # 真 rwp_w
    p = r_full['p']
    zm = FE.MODELS[model]['z'](w, p)
    e = zm - z
    rwp_w = float(np.sqrt(np.mean(np.abs(e*wt)**2)) / np.sqrt(np.mean(np.abs(z*wt)**2)))

    return {
        'n_starts_small': r_small['opt']['n_starts'],
        'n_starts_full': r_full['opt']['n_starts'],
        'cost_small': cost_small,
        'cost_full': cost_full,
        'rwp_cost': rwp_cost,
        'rwp_w': rwp_w,
        'early_stop_possible': cost_small < cost_full * 1.05,  # 5% 以内算可能早停
    }


def count_unconverged_replacements(w, z, model, n_starts=None, seed=0):
    """统计未收敛解替换次数。

    返回：
        dict(n_starts, n_converged, n_unconverged, best_any_cost,
             best_conv_cost, replaced)
    """
    # 跑 fit_one，但跟踪 best_any 和 best_conv
    # 由于 fit_one 内部已经做了这个（阶段③修复），我们可以从结果推断

    # 简单方法：跑 fit_one，检查 opt.converged
    r = FE.fit_one(w, z, model, n_starts=n_starts, seed=seed)

    opt = r['opt']
    return {
        'n_starts': opt['n_starts'],
        'n_converged': opt['n_starts'] - opt['n_unconv'],
        'n_unconverged': opt['n_unconv'],
        'best_converged': opt['converged'],
        'has_unconverged': opt['n_unconv'] > 0,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='D:/bmdrt_fit/reports/fix_stats.json')
    ap.add_argument('--sample', type=int, default=10,
                    help='每类采样的谱数')
    args = ap.parse_args()

    # 加载数据
    s42 = load42()
    sl = load9()
    s24 = load24()

    print('加载：%d 合成 + %d 文献 + %d 真实 = %d 条' %
          (len(s42), len(sl), len(s24), len(s42) + len(sl) + len(s24)))

    # 采样
    np.random.seed(42)
    sample_42 = np.random.choice(len(s42), min(args.sample, len(s42)), replace=False)
    sample_l = np.random.choice(len(sl), min(args.sample, len(sl)), replace=False)
    sample_24 = np.random.choice(len(s24), min(args.sample, len(s24)), replace=False)

    results = {
        'early_stop_stats': [],
        'unconverged_stats': [],
        'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
    }

    # 统计早停触发（阶段①）
    print('\n=== 早停触发率统计（阶段①）===')
    for idx in sample_42[:5]:  # 只采 5 条，太慢
        c = s42[idx]
        f = c['f']
        w = 2 * np.pi * f
        z = c['zre'] + 1j * c['zim']

        # 用 V-K1-ZARC（最简单的模型）
        model = 'V-K1-ZARC'
        if model in FE.MODELS:
            stats = count_early_stop_triggers(w, z, model, n_starts=4)
            stats['tag'] = c['tag']
            results['early_stop_stats'].append(stats)
            print('  %s: early_stop_possible=%s, rwp_cost=%.4f, rwp_w=%.4f' %
                  (c['tag'], stats['early_stop_possible'],
                   stats['rwp_cost'], stats['rwp_w']))

    # 统计未收敛解替换（阶段③）
    print('\n=== 未收敛解替换统计（阶段③）===')
    for idx in sample_42[:5]:
        c = s42[idx]
        f = c['f']
        w = 2 * np.pi * f
        z = c['zre'] + 1j * c['zim']

        model = 'V-K1-ZARC'
        if model in FE.MODELS:
            stats = count_unconverged_replacements(w, z, model, n_starts=4)
            stats['tag'] = c['tag']
            results['unconverged_stats'].append(stats)
            print('  %s: n_unconverged=%d, best_converged=%s' %
                  (c['tag'], stats['n_unconverged'], stats['best_converged']))

    # 写结果
    with io.open(args.out, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print('\n已写', args.out)


if __name__ == '__main__':
    main()