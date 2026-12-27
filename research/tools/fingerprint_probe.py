# -*- coding: utf-8 -*-
"""指纹特征 + 规则候选池路由离线评估（只读研究，不改生产代码）。

流程：
  1. `--features`：对 research/synth_bank/synth_140_20261220.jsonl 每条谱
     提取无拟合特征（频窗/噪声/Im>0 有界回环/峰数/低频尾斜率/相位等），
     写 research/synth_bank/fingerprints_140.json。
  2. `--fit`：对分层子集（默认 18 条 = 14 电路 v0 + 4 条复杂拓扑 v4）用
     15 个代表模型的并集池拟合，记录每个模型 rwp_w / bic，供 oracle 计算；
     结果增量写 research/synth_bank/oracle_fits_eval.json（可断点续跑）。
  3. `--route`：把规则路由建议的候选池与 oracle 比较，输出池召回率、regret、
     平均候选数（与全池比较）。写 research/synth_bank/routing_eval_20261220.json。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from scipy.signal import find_peaks

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

SYNTH = ROOT / 'research' / 'synth_bank' / 'synth_140_20261220.jsonl'
FP = ROOT / 'research' / 'synth_bank' / 'fingerprints_140.json'
FIT_JSON = ROOT / 'research' / 'synth_bank' / 'oracle_fits_eval.json'
EVAL_JSON = ROOT / 'research' / 'synth_bank' / 'routing_eval_20261220.json'

#: 评估用并集池（15 个代表模型）：覆盖 V（K/L/W）、P（题目电路）、NA（嵌套/阻塞）
UNION = ['V-K1-ZARC', 'V-K2-ZARC', 'V-K3-ZARC', 'V-K1-ZARC-W',
         'V-K1-ZARC-L', 'V-K2-ZARC-L', 'P-RW', 'P-arcRL', 'P-3arcRL',
         'P-3branch', 'P-ads', 'T16_bmdrt_nested2', 'N-nested1-Wo',
         'N-nested1-Ws']


# ---------------------------------------------------------------------------
# 特征
# ---------------------------------------------------------------------------
def extract_features(f, z, noise=None):
    """无拟合指纹：只依赖 (f, z)，返回 dict（标量或短列表）。"""
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    o = np.argsort(f)
    f, z = f[o], z[o]
    n = f.size
    lf = np.log10(f)
    dec = float(lf[-1] - lf[0]) if n > 1 else 0.0
    u = (lf - lf[0]) / dec if dec > 0 else np.zeros(n)
    az = np.abs(z)
    zmax = float(az.max()) if n else 0.0
    zmin = float(az.min()) if n else 0.0
    y = -z.imag
    ym = float(y.max()) if n else 0.0
    # 噪声估计：二阶差分 / sqrt(6)（对平滑曲线稳健）
    if n >= 5:
        d2 = np.diff(z, 2)
        ne = float(np.median(np.abs(d2) / np.maximum(np.abs(z[1:-1]),
                                                     1e-300)) / np.sqrt(6) * 100)
    else:
        ne = None
    # 感抗：高频 / 低频 Im>0 占比与幅值
    ind_top = float(np.mean(z.imag[-3:] > 0)) if n >= 3 else 0.0
    ind_bot = float(np.mean(z.imag[:3] > 0)) if n >= 3 else 0.0
    ind_amp = float(max(z.imag.max(), 0.0) / max(zmax, 1e-300)) if n else 0.0
    pos = z.imag > 0
    runs = []
    i = 0
    while i < n:
        if pos[i]:
            j = i
            while j + 1 < n and pos[j + 1]:
                j += 1
            runs.append((i, j))
            i = j + 1
        else:
            i += 1
    bounded = [(a, b) for a, b in runs if a > 0 and b < n - 1]
    loop_amp = 0.0
    loop_band = None
    loop_pts = 0
    for a, b in bounded:
        amp = float(z.imag[a:b + 1].max()) / max(zmax, 1e-300)
        if amp > loop_amp:
            loop_amp = amp
            loop_band = [float(round(u[a], 3)), float(round(u[b], 3))]
            loop_pts = int(b - a + 1)
    # −Im 峰（3 点平滑，显著度 > 2% 峰值）
    ys = y.copy()
    if n >= 3:
        ys[1:-1] = (y[:-2] + y[1:-1] + y[2:]) / 3.0
    pk = []
    try:
        pk, _ = find_peaks(ys, prominence=max(0.02 * float(ys.max()), 1e-12))
    except Exception:
        pk = []
    pk_u = [float(round(u[i], 3)) for i in pk]
    # 低频尾（最低 25% 点，至少 6 个）
    m = max(6, int(round(0.25 * n)))
    m = min(m, n)
    low = slice(0, m)
    try:
        slope_logZ = float(np.polyfit(lf[low],
                                      np.log10(np.maximum(az[low], 1e-300)),
                                      1)[0])
    except Exception:
        slope_logZ = None
    re_l = z.real[low]
    if float(re_l.max() - re_l.min()) > 1e-9 * max(zmax, 1.0):
        try:
            nyq_slope = float(np.polyfit(re_l, y[low], 1)[0])
        except Exception:
            nyq_slope = None
    else:
        nyq_slope = None
    tail_phase = float(np.degrees(np.median(np.angle(z[low]))))
    k_hf = max(3, int(0.2 * n))
    hf_phase = float(np.degrees(np.median(np.angle(z[-k_hf:]))))
    return dict(
        n=int(n), decades=round(dec, 2),
        max_gap_dec=round(float(np.max(np.diff(lf))), 3) if n > 1 else None,
        noise_est=(round(ne, 3) if ne is not None else None),
        ind_top=round(ind_top, 2), ind_bot=round(ind_bot, 2),
        ind_amp=round(ind_amp, 4), loop_amp=round(loop_amp, 4),
        loop_band=loop_band, loop_pts=int(loop_pts),
        n_peaks=int(len(pk)), peak_u=pk_u,
        raw_peak_u=float(round(u[int(np.argmax(y))], 3)) if n else None,
        peak_low_frac=(round(float(max(y[0], 0.0)) / max(ym, 1e-300), 3)
                       if (n and ym > 0) else None),
        tail_slope_logZ=(round(slope_logZ, 3)
                         if slope_logZ is not None else None),
        tail_nyq_slope=(round(nyq_slope, 3) if nyq_slope is not None else None),
        tail_phase=round(tail_phase, 1), hf_phase=round(hf_phase, 1),
        zmin_over_zmax=round(zmin / max(zmax, 1e-300), 4),
    )


# ---------------------------------------------------------------------------
# 规则路由：特征 → 候选池（只提短名单，不排除其它池）
# ---------------------------------------------------------------------------
def suggest_models(ft, union=None):
    """规则版候选池建议，返回 (models, reasons)。"""
    U = list(union or UNION)

    def add(sel, *ms):
        out = []
        for m in ms:
            if m in U and m not in sel and m not in out:
                out.append(m)
        return out

    sel = ['V-K1-ZARC'] if 'V-K1-ZARC' in U else [U[0]]
    why = ['基线：单容抗弧 V-K1-ZARC']
    npk = int(ft.get('n_peaks') or 0)
    tsp = ft.get('tail_slope_logZ')
    tph = ft.get('tail_phase')
    nyq = ft.get('tail_nyq_slope')
    # --- 弧数 ---
    if npk >= 2 or (ft.get('decades', 0) >= 3.5 and npk >= 1
                    and float(ft.get('peak_low_frac') or 0) < 0.12):
        new = add(sel, 'V-K2-ZARC')
        if new:
            sel += new
            why.append(f'−Im 峰数={npk} → 加双弧')
    if npk >= 3:
        new = add(sel, 'V-K3-ZARC')
        if new:
            sel += new
            why.append('≥3 峰 → 加三弧')
    elif npk == 2:
        # 两峰也可能是三弧重叠（峰被合并）：K3 只作候选不判决（+1 模型）
        new = add(sel, 'V-K3-ZARC')
        if new:
            sel += new
            why.append('双峰（可能三弧重叠）→ 一并加三弧候选')
    # --- 扩散尾 ---
    warb = False
    if tsp is not None and tph is not None:
        cond_slope = (-0.62 < tsp < -0.18) and (-58 < tph < -10)
        # Nyquist 尾斜率≈+1（45°）本身就是扩散特征：不要求 log|Z| 斜率/低频相位
        # 同时越线（弧峰靠窗时最低 25% 点仍带弧的抬升）
        cond_nyq = (nyq is not None and 0.65 < nyq < 1.45
                    and -30 < tph < -5)
        if cond_slope or cond_nyq:
            warb = True
            why.append(f'低频尾 log|Z| 斜率 {tsp}、相位 {tph}°、Nyq 斜率 {nyq}'
                       ' → Warburg 候选')
    if warb:
        new = add(sel, 'V-K1-ZARC-W', 'P-RW')
        if new:
            sel += new
    # 阻塞/电容性尾（相位接近 -90° 且斜率陡）
    if tph is not None and (tph < -72 or (tsp is not None and tsp < -0.82)):
        new = add(sel, 'N-nested1-Wo', 'N-nested1-Ws')
        if new:
            sel += new
            why.append(f'近乎阻塞/电容性尾（相位 {tph}°、斜率 {tsp}）→ 加 N 嵌套/有限扩散')
    # 无可见弧（纯扩散/类直线）
    if npk == 0:
        new = add(sel, 'P-RW', 'V-K1-ZARC-W')
        if new:
            sel += new
            why.append('无 −Im 峰 → 类直线/扩散候选')
    # --- 串联感抗 ---
    if float(ft.get('ind_top') or 0) >= 0.67 or float(ft.get('hf_phase') or 0) > 6:
        new = add(sel, 'V-K1-ZARC-L', 'V-K2-ZARC-L')
        if new:
            sel += new
            why.append('高频 Im>0（串联感抗）→ 加 V-K*-L')
    # --- 有界回环（弧内感抗）---
    if (float(ft.get('loop_amp') or 0) > 0.02
            and (int(ft.get('loop_pts') or 0) >= 2
                 or float(ft.get('loop_amp') or 0) >= 0.05)):
        new = add(sel, 'P-arcRL', 'P-3arcRL')
        if new:
            sel += new
            why.append(f'有界 Im>0 回环带 {ft.get("loop_band")}'
                       f'（幅 {ft.get("loop_amp")}，{ft.get("loop_pts")} 点）'
                       ' → 加弧内感性支路')
    # --- 低频感抗（Im>0 在低频端）→ P 题目电路族 ---
    if float(ft.get('ind_bot') or 0) >= 0.67:
        new = add(sel, 'P-3branch', 'P-ads', 'P-arcRL')
        if new:
            sel += new
            why.append('低频 Im>0 → 加 P 文献电路族')
    # --- 压扁弧 / 非理想：加嵌套与 P 备选 ---
    # （由尾部更平/峰宽来体现；先简单按 2 弧以上追加嵌套模型做候选）
    if npk >= 2 and ft.get('zmin_over_zmax', 1) < 0.25:
        new = add(sel, 'T16_bmdrt_nested2')
        if new:
            sel += new
            why.append('多弧且 |Z| 跨数量级 → 加嵌套候选 T16')
    return sel, why


# ---------------------------------------------------------------------------
# 评估
# ---------------------------------------------------------------------------
def _load_jsonl(path=SYNTH):
    rows = []
    with open(path, encoding='utf-8') as fh:
        for ln in fh:
            if ln.strip():
                rows.append(json.loads(ln))
    return rows


def run_features():
    rows = _load_jsonl()
    out = {}
    for r in rows:
        f = np.asarray(r['f'], float)
        z = np.asarray(r['zre'], float) + 1j * np.asarray(r['zim'], float)
        ft = extract_features(f, z, noise=r.get('noise'))
        out[r['id']] = ft
    FP.parent.mkdir(parents=True, exist_ok=True)
    FP.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                  encoding='utf-8')
    print('wrote', FP, len(out))


def _eval_subset(rows):
    """分层子集：每个电路 v0 + 4 个复杂拓扑的 v4。"""
    extra = {('arcRL', 'v4'), ('p39', 'v4'), ('p40', 'v4'), ('p03', 'v4')}
    sel = []
    for r in rows:
        cid = r['id']
        if cid.endswith('_v0'):
            sel.append(r)
        else:
            for c, v in extra:
                if cid.endswith(f'_{c}_{v}'):
                    sel.append(r)
    return sel


def run_fit(limit=None, n_starts=None):
    import fit_engine as fe
    rows = _eval_subset(_load_jsonl())
    if limit:
        rows = rows[:limit]
    done = {}
    if FIT_JSON.exists():
        try:
            done = json.loads(FIT_JSON.read_text(encoding='utf-8'))
        except Exception:
            done = {}
    for r in rows:
        rid = r['id']
        if rid in done:
            continue
        t0 = time.time()
        f = np.asarray(r['f'], float)
        z = np.asarray(r['zre'], float) + 1j * np.asarray(r['zim'], float)
        try:
            res = fe.fit_spectrum(f, z.real, z.imag, models=list(UNION),
                                  auto=True, n_starts=n_starts)
            rec = {}
            for m, d in (res.get('fits') or {}).items():
                if d.get('skipped'):
                    rec[m] = dict(skipped=True)
                    continue
                g = ((res.get('dec', {}).get('gates') or {}).get(m) or {})
                rec[m] = dict(
                    rwp_w=(round(float(d['rwp_w']), 4)
                           if d.get('rwp_w') is not None else None),
                    rwp=(round(float(d['rwp']), 4)
                         if d.get('rwp') is not None else None),
                    bic=(round(float(d['bic']), 2)
                         if d.get('bic') is not None else None),
                    hard=list(g.get('hard') or []))
            entry = dict(id=rid, circuit=r['circuit'], secs=round(time.time() - t0, 1),
                         chosen=res.get('chosen'),
                         state=res['dec'].get('state'),
                         fits=rec)
        except Exception as e:
            entry = dict(id=rid, circuit=r['circuit'], error=f'{type(e).__name__}: {e}',
                         secs=round(time.time() - t0, 1), fits={})
        done[rid] = entry
        FIT_JSON.write_text(json.dumps(done, ensure_ascii=False, indent=1),
                            encoding='utf-8')
        print(f"{rid}: chosen={entry.get('chosen')} state={entry.get('state')} "
              f"({entry['secs']}s) [{len(done)}/{len(rows)}]", flush=True)
    print('fit done', len(done))


def run_route():
    rows = {r['id']: r for r in _eval_subset(_load_jsonl())}
    fits = json.loads(FIT_JSON.read_text(encoding='utf-8'))
    fps = json.loads(FP.read_text(encoding='utf-8'))
    out_rows = []
    for rid, r in rows.items():
        if rid not in fits or not fits[rid].get('fits'):
            continue
        fmap = fits[rid]['fits']
        vals = [(m, d['rwp_w']) for m, d in fmap.items()
                if isinstance(d, dict) and d.get('rwp_w') is not None]
        if not vals:
            continue
        # oracle = 并集池里「过数值硬门的候选」中 BIC 最优者的 rwp_w（= 全池决策
        # 会采纳的质量）；没有可采纳候选时退回全池最小 rwp_w。
        adm = [(m, d['rwp_w'], d.get('bic')) for m, d in fmap.items()
               if isinstance(d, dict) and d.get('rwp_w') is not None
               and not d.get('hard')]
        if adm:
            oracle_m, oracle, _ = min(
                adm, key=lambda t: (t[2] if t[2] is not None else 1e18))
            oracle_src = 'admissible-bic'
        else:
            oracle_m, oracle = min(vals, key=lambda t: t[1])
            oracle_src = 'min-rwp(all)'
        min_rwp = min(v for _, v in vals)
        ft = fps.get(rid) or extract_features(
            np.asarray(r['f']), np.asarray(r['zre']) + 1j * np.asarray(r['zim']))
        sel, why = suggest_models(ft)
        sel = [m for m in sel if m in fmap and fmap[m].get('rwp_w') is not None]
        if not sel:
            sel = ['V-K1-ZARC']
        sel_adm = [m for m in sel
                   if any(a[0] == m for a in adm)] or sel
        rwp_sel = min(fmap[m]['rwp_w'] for m in sel_adm)
        regret = rwp_sel / oracle if oracle > 0 else None
        ok = rwp_sel <= max(oracle * 1.10, oracle + 0.10)
        out_rows.append(dict(
            id=rid, circuit=r['circuit'], truth_spec=r['spec'],
            oracle=round(oracle, 4), oracle_model=oracle_m,
            oracle_src=oracle_src, min_rwp_all=round(min_rwp, 4),
            pool=sel, n_pool=len(sel), rwp_pool=round(rwp_sel, 4),
            regret=round(regret, 3) if regret else None,
            pool_ok=bool(ok), why=why, fp=ft))
        print(f"{rid:24s} {r['circuit']:9s} oracle={oracle:.4f}({oracle_m}) "
              f"pool={len(sel)} rwp={rwp_sel:.4f} regret={regret:.2f} "
              f"{'OK' if ok else 'MISS'}", flush=True)
    n = len(out_rows)
    if not n:
        print('no rows evaluated')
        return
    # ---- 第二级：首轮拟合残差超「噪声底×1.25」就扩池到全并集 ----
    # （对应方案里的「拟合证据否决 → 逐级扩池」；这里只用无 oracle 的代理判据）
    for x in out_rows:
        ne = x['fp'].get('noise_est') or 0.5
        thr = max(1.25 * ne, 0.55)
        trig = bool(x['rwp_pool'] > thr)
        x['esc_threshold'] = round(thr, 3)
        x['esc_triggered'] = trig
        x['esc_ok'] = bool(x['pool_ok'] or trig)
        x['esc_regret'] = 1.0 if trig else x['regret']
        x['esc_pool_size'] = len(UNION) if trig else x['n_pool']
    recalls = sum(1 for x in out_rows if x['pool_ok']) / n
    regrets = [x['regret'] for x in out_rows if x['regret'] is not None]
    n_pool = float(np.mean([x['n_pool'] for x in out_rows]))
    esc_recalls = sum(1 for x in out_rows if x['esc_ok']) / n
    esc_regret = [x['esc_regret'] for x in out_rows
                  if x['esc_regret'] is not None]
    esc_pool = float(np.mean([x['esc_pool_size'] for x in out_rows]))
    payload = dict(
        generated=time.strftime('%Y-%m-%d %H:%M:%S'),
        n_union=len(UNION), union=UNION, n_eval=n,
        recall=round(recalls, 3),
        regret_mean=round(float(np.mean(regrets)), 3),
        regret_median=round(float(np.median(regrets)), 3),
        regret_max=round(float(np.max(regrets)), 3),
        mean_pool_size=round(n_pool, 2),
        baseline_mean_pool_size=len(UNION),
        esc_triggered=sum(1 for x in out_rows if x['esc_triggered']),
        esc_recall=round(esc_recalls, 3),
        esc_regret_mean=round(float(np.mean(esc_regret)), 3),
        esc_regret_max=round(float(np.max(esc_regret)), 3),
        esc_mean_pool_size=round(esc_pool, 2),
        rows=out_rows)
    EVAL_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                         encoding='utf-8')
    print(f"\n== eval: n={n} recall={payload['recall']} "
          f"regret(mean/med/max)={payload['regret_mean']}/"
          f"{payload['regret_median']}/{payload['regret_max']} "
          f"mean_pool={payload['mean_pool_size']} (union={len(UNION)})")
    print(f"== +escalation: triggered={payload['esc_triggered']} "
          f"recall={payload['esc_recall']} "
          f"regret_mean/max={payload['esc_regret_mean']}/"
          f"{payload['esc_regret_max']} "
          f"mean_pool={payload['esc_mean_pool_size']}")
    print('wrote', EVAL_JSON)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--features', action='store_true')
    ap.add_argument('--fit', action='store_true')
    ap.add_argument('--route', action='store_true')
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--n-starts', type=int, default=None)
    args = ap.parse_args(argv)
    if args.features:
        run_features()
    if args.fit:
        run_fit(limit=args.limit, n_starts=args.n_starts)
    if args.route:
        run_route()


if __name__ == '__main__':
    main()
