#!/usr/bin/env python
"""MoO3 联合拟合试点的合成真值验证（2026-12-25）。

问题：上一份试点（MOO3_JOINT_SERIES_PILOT_2026-12-24.md）在 14 条真实 MoO3 谱上
发现「跨电位共享 Rs」被数据接受（两序列分别收敛 Rs=7.957/7.951 Ω）并把 6/14 谱
变成可采纳；但那是真实数据、无真值，无法判断「共享 Rs 是否真的恢复真值、是否
只是把偏差平均掉了」。本脚本在**已知真值**的合成电位序列上做对照：

- 真值模型就是 P-3arcRL（与待估模型同族，即无模型失配；宁松不紧）。
- 每序列 7 个「电位」：Rs 跨电位相同（5–12 Ω），R/Q/n 各谱独立取样，
  3 个弧峰在 [0.063 Hz, 158 kHz] 对数均匀且两两相隔 ≥0.7 dec（含部分落在
  0.1 Hz–100 kHz 测量窗外），n 75% 在 0.65–0.98、25% 在 0.45–0.62，
  L1 由 R3 与峰位比 0.25–10× 生成；乘性复高斯噪声 0.3/0.6/1.0%。
- 6 个序列 × 7 谱 = 42 条谱；f=0.1–1e5 Hz 61 点（同 MoO3 测量窗）。

对照：
  S  单谱 P-3arcRL（生产 fit_one：40 起点 × 3 种子）
  V1 联合共享 Rs（同试点脚本）
  V3 联合共享 Rs+n1..n3+L1（同试点脚本）
指标：Rs 恢复误差（对真值）、联合 rel_se 的校准（|误差|/SE）、硬门通过数、
Rwp 变化、嵌套 ΔBIC。

产物：research/synth_bank/moo3_joint_synth_validation.json
      research/synth_bank/moo3_joint_synth_truth.json
      （合成谱临时缓存 _joint_synth_data.json，供多进程 _load 读取）
"""
import json
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'research' / 'tools'), str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

import moo3_joint_series_pilot as P  # noqa: E402

BANK = ROOT / 'research' / 'synth_bank'
DATA_FILE = BANK / '_joint_synth_data.json'
TRUTH_FILE = BANK / 'moo3_joint_synth_truth.json'
OUT = BANK / 'moo3_joint_synth_validation.json'

N_SERIES = 6
N_POT = 7
SEED0 = 20261225


def gen_all():
    import fit_models as fm
    m = fm.MODELS['P-3arcRL']
    pn = list(m['param_names'])
    f = np.logspace(-1, 5, 61)
    w = 2 * np.pi * f
    data, truth = {}, {}
    rej = 0
    for s in range(N_SERIES):
        rng = np.random.default_rng(SEED0 + 1000 * s)
        Rs = float(10 ** rng.uniform(np.log10(5.0), np.log10(12.0)))
        for k in range(N_POT):
            tag = f'SYN{s}_p{k}'
            for _ in range(4000):
                for _ in range(500):
                    lf = np.sort(rng.uniform(-1.0, 4.5, size=3))
                    if np.all(np.diff(lf) >= 0.7):
                        break
                fp = 10 ** lf
                p = {'Rs': Rs}
                for i in (1, 2, 3):
                    R = float(10 ** rng.uniform(np.log10(8.0), np.log10(500.0)))
                    n = float(rng.uniform(0.65, 0.98) if rng.random() < 0.75
                              else rng.uniform(0.48, 0.62))
                    p[f'R{i}'] = R
                    p[f'n{i}'] = n
                    p[f'Q{i}'] = float(1.0 / (R * (2 * np.pi * fp[i - 1]) ** n))
                ratio = float(10 ** rng.uniform(np.log10(0.25), 1.0))
                p['L1'] = float(p['R3'] / (2 * np.pi * fp[2] * ratio))
                pv = np.array([p[nm] for nm in pn], float)
                zc = m['z'](w, pv)
                if not np.all(np.isfinite(zc)):
                    continue
                noise = float(rng.choice([0.003, 0.006, 0.01]))
                z = zc * (1 + noise * (rng.standard_normal(zc.shape)
                                       + 1j * rng.standard_normal(zc.shape)))
                rs_hf = float(np.median(z.real[-3:]))
                # 拒绝采样：让 rs_hf/Rs 落在真实 MoO3 谱的区间 [1.0, 1.27]
                # （真实单谱拟合到的 Rs 7.5–8.3 对 rs_hf 9.6–9.7，比值 1.17–1.28），
                # 避免合成集被 rs_hf 偏差门的系统偏置整片压死
                if not (1.0 <= rs_hf / Rs <= 1.27):
                    rej += 1
                    continue
                break
            else:
                raise RuntimeError('rejection sampling failed for ' + tag)
            data[tag] = dict(f=f.tolist(), zre=z.real.tolist(),
                             nzim=(-z.imag).tolist())
            truth[tag] = dict(series=f'SYN{s}', p={kk: float(vv) for kk, vv in p.items()},
                              noise=noise, fpeak=[float(x) for x in fp],
                              rs_hf=float(rs_hf), seed=SEED0 + 1000 * s)
    truth['_meta'] = dict(n_series=N_SERIES, n_pot=N_POT, rejected_draws=int(rej),
                          rs_hf_over_Rs_range=[1.0, 1.27], seed0=SEED0)
    return data, truth


def _metrics(single, joint, truth, tags, variant):
    """对一条序列的联合结果与单谱/真值对账。"""
    import moo3_joint_series_pilot as P_
    rows = []
    for row, tag in zip(joint['rows'], tags):
        t = truth[tag]
        s = single[tag]
        rows.append(dict(
            tag=tag, true_Rs=t['p']['Rs'], true_noise=t['noise'],
            rs_single=s['p'][0], rs_single_rel=s['rel_se'].get('Rs'),
            rs_joint=row['params']['Rs'], rs_joint_rel_pool=row['rel_se'].get('Rs'),
            rs_joint_rel_own=row['rel_se_own'].get('Rs'),
            rwp_single=s['rwp'], rwp_joint=row['rwp_w'],
            hard_single=s['hard'], hard_joint=row['hard'],
            hard_own_joint=row['hard_own'],
            gates_ok_single=not s['hard'], gates_ok_joint=not row['hard'],
            gates_ok_joint_own=not row['hard_own']))
    err = np.array([abs(r['rs_joint'] - r['true_Rs']) / r['true_Rs'] for r in rows])
    return dict(variant=variant, rows=rows,
                shared_Rs=joint['shared_params']['Rs'],
                true_Rs=rows[0]['true_Rs'],
                rs_err_pct=float(100 * err.mean()),
                rs_se_pct=float(100 * joint['shared_rel_se']['Rs']),
                rs_single_abs_err_pct=float(100 * np.median(
                    [abs(r['rs_single'] - r['true_Rs']) / r['true_Rs'] for r in rows])))


def main():
    t_all = time.time()
    # 1) 生成合成序列
    data, truth = gen_all()
    DATA_FILE.write_text(json.dumps(data), encoding='utf-8')
    TRUTH_FILE.write_text(json.dumps(truth, ensure_ascii=False, indent=1), encoding='utf-8')
    syn_series = {f'SYN{s}': [f'SYN{s}_p{k}' for k in range(N_POT)] for s in range(N_SERIES)}
    tags = [t for ts in syn_series.values() for t in ts]

    # 2) 单谱基线
    with ProcessPoolExecutor(max_workers=7) as ex:
        single = list(ex.map(P._single_worker, tags))
    sdict = {r['tag']: r for r in single}
    print('single done', round(time.time() - t_all, 1), 's', flush=True)
    single_p = {t: np.asarray(sdict[t]['p'], float) for t in tags}

    # 3) 联合 V1 / V3
    jobs = []
    for se, ts in syn_series.items():
        for va in ('V1_shareRs', 'V3_shareRs_nL'):
            jobs.append((se, va, {t: single_p[t] for t in ts}, 14, ts))
    with ProcessPoolExecutor(max_workers=7) as ex:
        jres = list(ex.map(P._run_joint, jobs))
    print('joint done', round(time.time() - t_all, 1), 's', flush=True)

    # 4) 核对与汇总
    out = dict(generated=time.strftime('%Y-%m-%d %H:%M:%S'), n_series=N_SERIES,
               n_pot=N_POT, single=single, joint=jres, analysis={})
    for se, ts in syn_series.items():
        rss_ind = sum((sdict[t]['rwp'] / 100) ** 2 * sdict[t]['wsum2'] for t in ts)
        k_ind = 11 * len(ts)
        N = 2 * 61 * len(ts)
        bic_ind = N * np.log(max(rss_ind / N, 1e-300)) + k_ind * np.log(N)
        per = {}
        for jr in jres:
            if jr.get('series') != se or 'error' in jr:
                continue
            r = jr['rss_total']; k = jr['k_joint']
            bic_j = N * np.log(max(r / N, 1e-300)) + k * np.log(N)
            jr['delta_bic_vs_indep'] = round(float(bic_j - bic_ind), 2)
            per[jr['variant']] = _metrics(sdict, jr, truth, ts, jr['variant'])
        out['analysis'][se] = per

    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print('wrote', OUT, 'wall', round(time.time() - t_all, 1), 's')

    # 5) 打印汇总
    print('\n=== 每序列 ===')
    for se, ts in syn_series.items():
        tr = truth[ts[0]]['p']['Rs']
        ss = [sdict[t] for t in ts]
        deg = sum(1 for s in ss if s['p'][0] < 0.5 * tr)
        print(f"{se}: true Rs={tr:.2f} | single: clean={sum(1 for s in ss if not s['hard'])}/7 "
              f"Rs[min,med,max]=[{min(s['p'][0] for s in ss):.2f},{np.median([s['p'][0] for s in ss]):.2f},{max(s['p'][0] for s in ss):.2f}] "
              f"degen={deg}")
        for va, a in out['analysis'][se].items():
            print(f"   {va:<14} Rs_j={a['shared_Rs']:.3f} err={a['rs_err_pct']:.2f}% se={a['rs_se_pct']:.2f}% "
                  f"clean={sum(r['gates_ok_joint'] for r in a['rows'])}/7 "
                  f"clean_own={sum(r['gates_ok_joint_own'] for r in a['rows'])}/7 "
                  f"dBIC={[j.get('delta_bic_vs_indep') for j in jres if j.get('series')==se and j.get('variant')==va][0]}")
    # 全局
    allrows = []
    for se, per in out['analysis'].items():
        for va, a in per.items():
            for r in a['rows']:
                allrows.append(dict(va=va, **{k: r[k] for k in
                    ('rs_single', 'rs_joint', 'true_Rs', 'rs_joint_rel_own', 'gates_ok_single',
                     'gates_ok_joint', 'gates_ok_joint_own', 'rwp_single', 'rwp_joint')}))
    print('\n=== 汇总（42 谱） ===')
    for va in ('V1_shareRs', 'V3_shareRs_nL'):
        rr = [x for x in allrows if x['va'] == va]
        e = np.array([abs(x['rs_joint'] - x['true_Rs']) / x['true_Rs'] for x in rr])
        es = np.array([abs(x['rs_single'] - x['true_Rs']) / x['true_Rs'] for x in rr])
        print(f"{va}: joint |Rs err| mean={100*e.mean():.2f}% max={100*e.max():.2f}% | "
              f"single |Rs err| median={100*np.median(es):.2f}% max={100*es.max():.2f}% | "
              f"single clean={sum(x['gates_ok_single'] for x in rr)}/42 "
              f"joint clean(pool)={sum(x['gates_ok_joint'] for x in rr)}/42 "
              f"joint clean(own)={sum(x['gates_ok_joint_own'] for x in rr)}/42 | "
              f"mean dRwp={np.mean([x['rwp_joint']-x['rwp_single'] for x in rr]):+.3f} pp "
              f"max dRwp={np.max([x['rwp_joint']-x['rwp_single'] for x in rr]):+.3f} pp")


if __name__ == '__main__':
    main()
