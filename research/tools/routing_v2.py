# -*- coding: utf-8 -*-
"""指纹路由 v2：稳健特征 + 规则候选池 + 离线评估（只读研究，不改生产）。

相对 v1 (`fingerprint_probe.py`) 的改动（2026-12-21）：
  1. **串联感抗判据不再用「最高 3 点 Im>0 过半」**：3 点上噪声翻符号就会触发
     （140 条合成谱里 pads/nested1/p03/p3branch 等无感抗电路误触发 -L，S131
     正是被它带入 -L 候选）。改用高频 20% 点（≥4 点）的相位中位数
     `hf_phase > 8°`：140 条里 K1L 10/10 触发、其余 14 电路 0/10 触发。
  2. **回环幅度门槛随噪声估放大**：`loop_amp > max(0.02, 3*noise_est/100)`，
     避免高噪谱上噪声翻出的 Im>0 短线误判为弧内感抗。
  3. **低频感抗判据用 25% 点的 Im>0 占比+幅值**，不再只看最低 3 点。
  4. **V 基座**：有弧就同时纳入 K1/K2/K3（峰计数对重叠多弧不可靠，140 条里
     K3 只有 1-2 个可见峰）；无弧时不加 K2/K3。
  5. **Warburg 尾**沿用斜率/相位/Nyquist 三判据（W 尾弱时可能漏，靠扩池兜底）。
  6. 评估不再用「选池内 min rwp 的子集」近似：proxy 只用**过数值硬门的候选**；
     若所选池里没有可采纳候选直接记失败（旧代码 `or sel` 回退会把坏池记成
     OK 的漏洞）；另分「oracle 本身到噪声底」的有效集单独统计召回。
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
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
                str(ROOT / 'research' / 'tools')]

SYNTH = ROOT / 'research' / 'synth_bank' / 'synth_140_20261220.jsonl'
ORACLE = ROOT / 'research' / 'synth_bank' / 'oracle_fits_140.json'
FP = ROOT / 'research' / 'synth_bank' / 'fingerprints_140_v2.json'
EVAL = ROOT / 'research' / 'synth_bank' / 'routing_eval_140_v2.json'

UNION = ['V-K1-ZARC', 'V-K2-ZARC', 'V-K3-ZARC', 'V-K1-ZARC-W',
         'V-K1-ZARC-L', 'V-K2-ZARC-L', 'P-RW', 'P-arcRL', 'P-3arcRL',
         'P-3branch', 'P-ads', 'T16_bmdrt_nested2', 'N-nested1-Wo',
         'N-nested1-Ws']


def _load_rows():
    rows = []
    with open(SYNTH, encoding='utf-8') as fh:
        for ln in fh:
            if ln.strip():
                rows.append(json.loads(ln))
    return rows


# ---------------------------------------------------------------------------
# 特征（无拟合，只用 f/z）
# ---------------------------------------------------------------------------
def extract_features(f, z, noise=None):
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
    # 噪声：二阶差分 / sqrt(6)，相对值（%）
    if n >= 5:
        d2 = np.diff(z, 2)
        ne = float(np.median(np.abs(d2) / np.maximum(np.abs(z[1:-1]),
                                                     1e-300)) / np.sqrt(6) * 100)
    else:
        ne = None
    # 高频端 / 低频端稳健统计
    khf = max(4, int(0.2 * n))
    klf = max(4, int(0.25 * n))
    hf = z[-khf:]
    lfz = z[:klf]
    hf_phase = float(np.degrees(np.median(np.angle(hf))))
    hf_im_frac = float(np.mean(hf.imag > 0))
    hf_im_med = float(np.median(hf.imag) / max(zmax, 1e-300))
    lf_phase = float(np.degrees(np.median(np.angle(lfz))))
    lf_im_frac = float(np.mean(lfz.imag > 0))
    lf_im_med = float(np.median(lfz.imag) / max(zmax, 1e-300))
    # 有界 Im>0 回环带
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
    loop_amp = 0.0
    loop_band = None
    loop_pts = 0
    for a, b in runs:
        if a > 0 and b < n - 1:
            amp = float(z.imag[a:b + 1].max() / max(zmax, 1e-300))
            if amp > loop_amp:
                loop_amp = amp
                loop_band = [float(round(u[a], 3)), float(round(u[b], 3))]
                loop_pts = int(b - a + 1)
    # −Im 平滑峰（显著度 > 2% 峰值）
    ys = y.copy()
    if n >= 3:
        ys[1:-1] = (y[:-2] + y[1:-1] + y[2:]) / 3.0
    try:
        pk, _ = find_peaks(ys, prominence=max(0.02 * max(ym, 1e-12), 1e-12))
    except Exception:
        pk = []
    pk_u = [float(round(u[i], 3)) for i in pk]
    # −Im 峰半高宽（decade）与偏斜
    half_w = None
    skew = None
    if n and ym > 0:
        ip = int(np.argmax(y))
        half = 0.5 * ym
        a = ip
        while a > 0 and y[a - 1] >= half:
            a -= 1
        b = ip
        while b < n - 1 and y[b + 1] >= half:
            b += 1
        half_w = float(lf[b] - lf[a])
        wl, wr = float(lf[ip] - lf[a]), float(lf[b] - lf[ip])
        skew = round(wl / max(wr, 1e-9), 3)
    # 低频尾（最低 25% 点）
    try:
        slope_logZ = float(np.polyfit(lf[:klf],
                                      np.log10(np.maximum(az[:klf], 1e-300)),
                                      1)[0])
    except Exception:
        slope_logZ = None
    re_l = z.real[:klf]
    if float(re_l.max() - re_l.min()) > 1e-9 * max(zmax, 1.0):
        try:
            nyq_slope = float(np.polyfit(re_l, y[:klf], 1)[0])
        except Exception:
            nyq_slope = None
    else:
        nyq_slope = None
    tail_phase = lf_phase
    peak_low_frac = (round(float(max(y[0], 0.0) / max(ym, 1e-300)), 3)
                     if (n and ym > 0) else None)
    return dict(
        n=int(n), decades=round(dec, 2),
        max_gap_dec=round(float(np.max(np.diff(lf))), 3) if n > 1 else None,
        noise_est=(round(ne, 3) if ne is not None else None),
        hf_phase=round(hf_phase, 1), hf_im_frac=round(hf_im_frac, 2),
        hf_im_med=round(hf_im_med, 4),
        lf_phase=round(lf_phase, 1), lf_im_frac=round(lf_im_frac, 2),
        lf_im_med=round(lf_im_med, 4),
        loop_amp=round(loop_amp, 4), loop_pts=int(loop_pts),
        loop_band=loop_band,
        n_peaks=int(len(pk)), peak_u=pk_u,
        raw_peak_u=float(round(u[int(np.argmax(y))], 3)) if n else None,
        peak_half_width_dec=(round(half_w, 3) if half_w is not None else None),
        peak_skew=skew,
        peak_low_frac=peak_low_frac,
        tail_slope_logZ=(round(slope_logZ, 3)
                         if slope_logZ is not None else None),
        tail_nyq_slope=(round(nyq_slope, 3) if nyq_slope is not None else None),
        tail_phase=round(tail_phase, 1),
        zmin_over_zmax=round(zmin / max(zmax, 1e-300), 4),
    )


# ---------------------------------------------------------------------------
# 规则路由 v2
# ---------------------------------------------------------------------------
def suggest_models(ft, union=None):
    """返回 (sel, why, flags)。`sel` 只给候选短名单（最终由拟合证据裁决）。"""
    U = list(union or UNION)
    sel = []
    why = []

    def add(*ms):
        new = []
        for m in ms:
            if m in U and m not in sel and m not in new:
                new.append(m)
        if new:
            sel.extend(new)
        return new

    npk = int(ft.get('n_peaks') or 0)
    ne = float(ft.get('noise_est') or 0.8)
    tsp = ft.get('tail_slope_logZ')
    tph = ft.get('tail_phase')
    nyq = ft.get('tail_nyq_slope')
    flags = {}

    # --- 基座 V 族 ---
    if npk >= 1:
        add('V-K1-ZARC', 'V-K2-ZARC', 'V-K3-ZARC')
        why.append(f'可见弧（峰 {npk}）→ V-K1/K2/K3-ZARC 基座')
        flags['arc'] = True
    else:
        add('V-K1-ZARC')
        flags['arc'] = False

    # --- Warburg 尾 ---
    warb = False
    if tsp is not None and tph is not None:
        cond_slope = (-0.62 < tsp < -0.15) and (-58 < tph < -8)
        cond_nyq = (nyq is not None and 0.65 < nyq < 1.45
                    and -30 < tph < -5)
        if cond_slope or cond_nyq:
            warb = True
    if warb:
        new = add('V-K1-ZARC-W', 'P-RW')
        if new:
            why.append(f'Warburg 尾（log|Z| 斜率 {tsp}、相位 {tph}°、'
                       f'Nyq 斜率 {nyq}）→ 加 -W / P-RW')
        flags['warb'] = True

    # --- 串联感抗（高频相位，稳健）---
    if float(ft.get('hf_phase') or 0) > 8:
        new = add('V-K1-ZARC-L', 'V-K2-ZARC-L')
        if new:
            why.append(f'高频相位 {ft.get("hf_phase")}°（>8°）→ 加 V-K*-L')
        flags['series_L'] = True

    # --- 有界回环（弧内感抗）---
    thr_loop = max(0.02, 3.0 * ne / 100.0)
    if (float(ft.get('loop_amp') or 0) > thr_loop
            and (int(ft.get('loop_pts') or 0) >= 2
                 or float(ft.get('loop_amp') or 0) >= 0.05)):
        new = add('P-arcRL', 'P-3arcRL')
        if new:
            why.append(f'有界 Im>0 回环带 {ft.get("loop_band")}'
                       f'（幅 {ft.get("loop_amp")} > {thr_loop:.3f}，'
                       f'{ft.get("loop_pts")} 点）→ 加 P-arcRL/P-3arcRL')
        flags['loop'] = True

    # --- 低频感抗 ---
    thr_lf = max(0.01, 2.0 * ne / 100.0)
    if (float(ft.get('lf_im_frac') or 0) >= 0.7
            and float(ft.get('lf_im_med') or 0) > thr_lf):
        new = add('P-3branch', 'P-ads', 'P-arcRL', 'P-3arcRL')
        if new:
            why.append(f'低频 Im>0 占比 {ft.get("lf_im_frac")}、'
                       f'中位幅 {ft.get("lf_im_med")} → 加 P 族并列候选')
        flags['lf_ind'] = True

    # --- 阻塞/电容性尾 ---
    if tph is not None and (tph < -72 or (tsp is not None and tsp < -0.82)):
        new = add('N-nested1-Wo', 'N-nested1-Ws')
        if new:
            why.append(f'阻塞/电容性尾（相位 {tph}°、斜率 {tsp}）→ 加 N 族')
        flags['blocked'] = True

    # --- 多弧嵌套 ---
    if npk >= 2 and float(ft.get('zmin_over_zmax', 1)) < 0.25:
        new = add('T16_bmdrt_nested2')
        if new:
            why.append('多峰且 |Z| 跨数量级 → 加 T16 嵌套候选')
        flags['nested'] = True

    return sel, why, flags


# ---------------------------------------------------------------------------
# 评估
# ---------------------------------------------------------------------------
def _truth_noise(r):
    try:
        return float(r.get('noise')) * 100.0
    except Exception:
        return None


def _fam(m):
    """模型 → 所属族（V / P / NA / X），与 fit_models.name_family 同口径。"""
    s = str(m or '')
    if s.startswith('V-K') or s.startswith('V-') or s.startswith('T0') \
            or s.startswith('T1') and s not in ('T15_bmdrt_adr',):
        # T0x/T1x 旧模板属 V；T15 属 P；T16–T18 属 NA（下面先判）
        if s.startswith(('T15', 'T16', 'T17', 'T18')):
            return 'P' if s.startswith('T15') else 'NA'
        return 'V'
    if s.startswith('P-'):
        return 'P'
    if s.startswith('N-'):
        return 'NA'
    return 'X'


def _oracle_of(entry):
    fits = entry.get('fits') or {}
    adm = [(m, d) for m, d in fits.items()
           if isinstance(d, dict) and d.get('rwp_w') is not None
           and not d.get('hard')]
    if adm:
        m, d = min(adm, key=lambda t: (t[1].get('bic')
                                       if t[1].get('bic') is not None
                                       else 1e18))
        return m, float(d['rwp_w']), True
    vals = [(m, d['rwp_w']) for m, d in fits.items()
            if isinstance(d, dict) and d.get('rwp_w') is not None]
    if not vals:
        return None, None, False
    m, v = min(vals, key=lambda t: t[1])
    return m, float(v), False


def evaluate(oracle_path=ORACLE, out_path=EVAL, fp_path=FP):
    rows = {r['id']: r for r in _load_rows()}
    fits = json.loads(Path(oracle_path).read_text(encoding='utf-8'))
    out_rows = []
    for rid, r in rows.items():
        if rid not in fits or not (fits[rid].get('fits')):
            continue
        fmap = fits[rid]['fits']
        oracle_m, oracle, oracle_adm = _oracle_of(fits[rid])
        if oracle is None:
            continue
        ft = extract_features(np.asarray(r['f'], float),
                              np.asarray(r['zre'], float)
                              + 1j * np.asarray(r['zim'], float))
        sel, why, flags = suggest_models(ft)
        # 只统计实际存在于 oracle 并集、且有拟合结果的模型
        sel_avail = [m for m in sel if m in fmap and fmap[m].get('rwp_w') is not None]
        sel_adm = [m for m in sel_avail if not fmap[m].get('hard')]
        if sel_adm:
            pool_rwp = min(float(fmap[m]['rwp_w']) for m in sel_adm)
            pool_model = min(sel_adm, key=lambda m: (fmap[m].get('bic')
                                                     if fmap[m].get('bic') is not None
                                                     else 1e18))
            pool_adm = True
        else:
            pool_rwp, pool_model, pool_adm = None, None, False
        # 通过条件：池内存在可采纳候选且质量在 oracle 的 1.10× / +0.10 内
        if pool_rwp is None:
            ok = False
            regret = None
        else:
            regret = round(pool_rwp / oracle, 3) if oracle > 0 else None
            ok = bool(pool_rwp <= max(oracle * 1.10, oracle + 0.10))
        tn = _truth_noise(r)
        # oracle 本身是否到噪声底（有效样本）
        oracle_ok = bool(oracle <= max(0.8, 2.0 * (tn or 0.3)))
        # 二级扩池：首轮 rwp 超阈值或池内无可采纳候选
        ne = float(ft.get('noise_est') or 0.8)
        thr = max(1.25 * ne, 0.55)
        esc_trigger = bool((pool_rwp is None) or (pool_rwp > thr))
        fams = sorted({_fam(m) for m in sel})
        out_rows.append(dict(
            id=rid, circuit=r['circuit'], noise_true=tn,
            oracle=round(oracle, 4), oracle_model=oracle_m,
            oracle_adm=oracle_adm, oracle_ok=oracle_ok,
            pool=sel, n_pool=len(sel), n_pool_avail=len(sel_avail),
            families=fams, n_families=len(fams),
            n_sel_adm=len(sel_adm), pool_model=pool_model,
            rwp_pool=(round(pool_rwp, 4) if pool_rwp is not None else None),
            regret=regret, pool_ok=ok, why=why, flags=flags,
            esc_threshold=round(thr, 3), esc_trigger=esc_trigger,
            esc_ok=bool(ok or esc_trigger),
            fp=ft,
        ))
    n = len(out_rows)
    if not n:
        print('no rows')
        return

    def _summ(rs):
        rr = [x['regret'] for x in rs if x['regret'] is not None]
        return dict(
            n=len(rs),
            recall=round(sum(1 for x in rs if x['pool_ok']) / len(rs), 3),
            regret_mean=round(float(np.mean(rr)), 3) if rr else None,
            regret_median=round(float(np.median(rr)), 3) if rr else None,
            regret_max=round(float(np.max(rr)), 3) if rr else None,
            mean_pool=round(float(np.mean([x['n_pool'] for x in rs])), 2),
            mean_families=round(float(np.mean([x['n_families'] for x in rs])), 2),
            no_adm=sum(1 for x in rs if x['rwp_pool'] is None),
            esc_triggered=sum(1 for x in rs if x['esc_trigger']),
            esc_recall=round(sum(1 for x in rs if x['esc_ok']) / len(rs), 3),
            mean_pool_esc=round(float(np.mean([
                len(UNION) if x['esc_trigger'] else x['n_pool'] for x in rs])), 2),
            mean_families_esc=round(float(np.mean([
                len({_fam(m) for m in UNION}) if x['esc_trigger']
                else x['n_families'] for x in rs])), 2),
        )

    valid = [x for x in out_rows if x['oracle_ok']]
    hop = [x for x in out_rows if not x['oracle_ok']]
    payload = dict(
        generated=time.strftime('%Y-%m-%d %H:%M:%S'),
        union=UNION, n_eval=n,
        all=_summ(out_rows), valid_oracle=_summ(valid),
        poor_oracle=dict(n=len(hop),
                         ids=[x['id'] for x in hop],
                         oracle=[x['oracle'] for x in hop]),
        rows=out_rows,
    )
    Path(out_path).write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                              encoding='utf-8')
    print('== all:', payload['all'])
    print('== valid_oracle:', payload['valid_oracle'])
    print('== poor_oracle:', payload['poor_oracle'])
    print('wrote', out_path)
    return payload


def run_features(out_path=FP):
    rows = _load_rows()
    out = {}
    for r in rows:
        ft = extract_features(np.asarray(r['f'], float),
                              np.asarray(r['zre'], float)
                              + 1j * np.asarray(r['zim'], float))
        out[r['id']] = ft
    Path(out_path).write_text(json.dumps(out, ensure_ascii=False, indent=1),
                              encoding='utf-8')
    print('wrote', out_path, len(out))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--features', action='store_true')
    ap.add_argument('--eval', action='store_true')
    ap.add_argument('--oracle', default=str(ORACLE))
    args = ap.parse_args(argv)
    if args.features:
        run_features()
    if args.eval:
        evaluate(oracle_path=args.oracle)


if __name__ == '__main__':
    main()
