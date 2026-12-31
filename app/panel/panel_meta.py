# -*- coding: utf-8 -*-
"""结果元数据与候选/门判逻辑：adopt 补算与缓存、候选表、DRT 参数清洗、
特征量（Rpol/Rct）、分组/电流推断、候选排序、模型选取。

从 server.py 拆出（P1-1 第 2 步，只搬不改）。server.py 显式导入这些名字并沿用原名。
本模块只依赖 panel_state（STATE/LOCK）与 fit_engine；不 import server，不接触 HTTP。
"""
from __future__ import annotations

import math
import re

import numpy as np

from fit_engine import (MODELS, adopt_gate,
                        n_free_params as _fe_n_free_params,
                        _CAND_META as _fe_CAND_META,
                        _CAND_PARAM_RE as _fe_CAND_PARAM_RE)
from panel_state import LOCK, STATE, _data_rev
from panel_cache import CALC_CACHE


def _canon_cond(text):
    """把条件名归一到 OER / 环氧化；认不出就保留原名。"""
    s = str(text or '').strip()
    low = s.lower()
    if any(k in low for k in ('oer', 'oxygen evolution', '析氧')):
        return 'OER'
    if any(k in low for k in ('环氧化', 'epox', 'epoxidation')):
        return '环氧化'
    return s.strip('-_ .') or '未分组'


def _infer_cond_pot(name):
    """从文件名猜 (条件, 电位)；支持 0.7V / 0.7v / 0,7V / 0.7 伏 / 末尾 _0.7。

    条件名统一走 _canon_cond：OER/环氧化 无论写在前缀、后缀还是中文别名，
    Tafel / Rpol 图都按这两个组分开，不再因前缀不同而拆成多组。
    """
    # 不用 Path.stem：像 "MoO3-OER-1.2V" 无扩展名时会把 ".2V" 当后缀，电位读成 1.0。
    stem = re.sub(r'\.(?:csv|tsv|txt|dat|log|exp|z|imp|tab|xlsx|xlsm)$', '',
                  str(name), flags=re.I)
    m = re.search(r'(\d+(?:[.,]\d+)?)\s*[Vv伏]', stem)
    if not m:
        m = re.search(r'[-_\s](\d+(?:[.,]\d+)?)\s*$', stem)
    pot = float(m.group(1).replace(',', '.')) if m else np.nan
    if m:
        cond = (stem[:m.start()] + stem[m.end():]).strip('-_ .') or stem
    else:
        cond = stem
    return _canon_cond(cond), pot


def _infer_current(name):
    """从文件名猜电流 (mA)：`2EMC1-1_0005mA.csv` → 5.0，`0.5mA` → 0.5。

    文件名里的 `0005mA` 是补零的 mA 整数，不是 0.005 mA；直接 float() 即可。
    失败返回 nan，调用方按「无电流」处理。
    """
    stem = re.sub(r'\.(?:csv|tsv|txt|dat|log|exp|z|imp|tab|xlsx|xlsm)$', '',
                  str(name), flags=re.I)
    m = re.search(r'(\d+(?:[.,]\d+)?)\s*mA', stem, flags=re.I)
    if not m:
        return np.nan
    try:
        return float(m.group(1).replace(',', '.'))
    except ValueError:
        return np.nan


def _rpol_01hz(rec):
    """模型无关量：Zre(0.1 Hz) − Rs(HF 三点中位数)。

    频点先按 f 升序排：np.interp 要求 x 升序，且 Rs 必须取最高频末三点。
    原始 xlsx 常按 HF→LF 降序存盘，不排序时 Rs 会取到 0.1 Hz 点、
    interp 也会给出负值（实测 MoO3 OER 0.7V 得 -2154 Ω，实为 2535 Ω）。
    """
    f = np.asarray(rec['f'], float)
    z = np.asarray(rec['z'], float) + 1j*np.asarray(rec['zi'], float)
    if len(f) == 0:
        return np.nan
    o = np.argsort(f)
    f, z = f[o], z[o]
    rs = float(np.median(z.real[-3:]))
    z01 = float(np.interp(0.1, f, z.real)) if f.min() <= 0.1 <= f.max() else float(z.real[0])
    return z01 - rs


def _rct_of(rec):
    """采纳模型的电荷转移电阻 Rct（Ω）。

    - adr（T15）等模型直接给 Rct 参数；
    - V/X/N 模型用 R1 表示第一个弧的电阻（文档口径 R1/Rct）。
      K≥2 的多弧模型没有单一 Rct 定义，这里取 R1（首弧）并在图上注明。

    未采纳、缺少拟合参数，或值非正/非有限（对数轴不可画）时返回 nan。
    """
    chosen = rec.get('chosen')
    if not chosen or chosen == 'NONE':
        return np.nan
    row = next((q for q in (rec.get('fits') or [])
                if isinstance(q, dict) and q.get('model') == chosen), None)
    if not isinstance(row, dict):
        return np.nan
    pr = row.get('params')
    if not isinstance(pr, dict):
        return np.nan
    for key in ('Rct', 'R1'):
        try:
            v = float(pr.get(key))
        except (TypeError, ValueError):
            continue
        if np.isfinite(v) and v > 0:
            return v
    return np.nan


def _drt_gauss_curve(f, z, order=1, mode='pyDRTtools', lambda_method='manual',
                     lam=1e-3, shape_coeff=0.5, include_L=False,
                     fast_dec=2, slow_dec=1, cv_k=3, cv_robust=False,
                     basis='gaussian'):
    """DRTtools-Lite / pyDRTtools 同款 DRT。

    basis='gaussian'：Gaussian-RBF 基 + 精确导数内积惩罚（默认）。
    basis='pwl'：三角帽（piecewise-linear）基 + 差分惩罚，对应 DRTtools
    的 `basis_type='piecewise_linear'`。两者都是 Re+Im 复数联合拟合、
    Rs(/L) 列不罚；τ 中心取 1/f（DRTtools 口径，不是 1/(2πf)）。
    """
    from drt_gaussian import drt_gaussian
    return drt_gaussian(f, z, mode=mode, lam=lam,
                        lambda_method=lambda_method, derivative_order=order,
                        shape_coeff=shape_coeff, include_L=include_L,
                        fast_dec=fast_dec, slow_dec=slow_dec,
                        cv_k=cv_k, cv_robust=cv_robust, basis=basis)


def _drt_sanitize(kw, *, default_mode='pyDRTtools'):
    """把 DRT 参数夹到数值安全区间（非法/非有限输入回落默认，不抛异常）。

    面板输入框和 URL 参数可以传任意串：负 λ 让法方程不定、shapeCoeff ≤0 让
    高斯宽度除零、cv_k=0 让交错折数取模除零、dec 非有限让 padded 的节点数
    int(nan) 崩、NaN λ 让整条导出 500。四个入口（plot/drtpeaks/drtpersist/
    export）统一走这里，保证同一组 URL 参数在屏幕与导出里落到同一组数值。
    """
    out = dict(kw or {})

    def _f(key, dflt, lo=None, hi=None):
        try:
            v = float(out.get(key, dflt))
        except (TypeError, ValueError):
            v = float(dflt)
        if not np.isfinite(v):
            v = float(dflt)
        if lo is not None and v < lo:
            v = float(lo)
        if hi is not None and v > hi:
            v = float(hi)
        out[key] = v

    _f('lam', 1e-3, 1e-15, 1e6)
    # shapeCoeff 下界 0.05：再小高斯宽度趋 0，_quadrature 积分网格会要几万到
    # 几百万点（>200000 直接报「频率跨度过大」）——夹到物理合理区间内。
    _f('shape_coeff', 0.5, 0.05, 10.0)
    _f('fast_dec', 2, 0.0, 20.0)
    _f('slow_dec', 1, 0.0, 20.0)
    try:
        od = int(out.get('derivative_order', 1))
    except (TypeError, ValueError, OverflowError):
        od = 1
    out['derivative_order'] = od if od in (1, 2) else 1
    try:
        ck = int(out.get('cv_k', 3))
    except (TypeError, ValueError, OverflowError):
        ck = 3
    out['cv_k'] = min(max(ck, 2), 20)
    out['cv_robust'] = bool(out.get('cv_robust', False))
    out['include_L'] = bool(out.get('include_L', False))
    out['lambda_method'] = str(out.get('lambda_method') or 'cv1se').lower()
    out['mode'] = str(out.get('mode') or default_mode)
    out['basis'] = ('pwl' if str(out.get('basis', 'gaussian')).lower()
                    in ('pwl', 'piecewise', 'piecewise_linear') else 'gaussian')
    if out['basis'] == 'pwl' and out['mode'] not in ('padded',):
        out['mode'] = 'pyDRTtools'
    return out


def _result(rec_id):
    with LOCK:
        return STATE['results'].get(rec_id)


def _adopt_of(rec):
    """采纳门槛标记：adopt=None 表示「可采纳」，dict(ok=False) 表示超门槛。

    旧结果（这道门槛之前拟合的）没有该字段，读取时按已存 rwp_w 补算，**不写回
    state**——重拟合后自然带字段；这样面板一刷新就能看到红标，不用重跑。

    两道门（2026-12-07）：全谱加权 Rwp 超 1.5×，**或**中段（结构证据）被侧翼
    碾压 1.8× 而全谱几乎打平。旧结果没有 band 字段，这里用落盘的拟合曲线现算
    （与候选表「低/中/高%」列同一口径），保证补算结论与表里显示一致。
    """
    if not rec or rec.get('adopt') is not None:
        return rec.get('adopt') if rec else None
    ch = rec.get('chosen')
    fits = rec.get('fits') or []
    if not ch or ch == 'NONE' or not fits:
        return None
    band_of = {}
    try:
        N = len(rec.get('f') or [])
        zf = rec.get('zfits') or {}
        if N:
            f = np.asarray(rec['f'][:N], float)
            z = (np.asarray(rec['z'][:N], float)
                 + 1j*np.asarray(rec['zi'][:N], float))
            for fit in fits:
                nm = fit.get('model')
                if fit.get('band'):
                    band_of[nm] = fit['band']
                    continue
                pair = zf.get(nm)
                if not pair:
                    continue
                zr, zi_ = pair
                zm = (np.asarray(zr[:N], float)
                      + 1j*np.asarray(zi_[:N], float))
                band_of[nm] = _band_resid_rows(f, zm, z)
    except Exception:
        band_of = {}
    # 与 decide() 的 adopt_pool 同口径：未收敛候选不参与「全池最优」基准。
    # 否则一个未收敛链的假性小残差会把 chosen 连累成"不可采纳"。
    conv_fits = [f for f in fits
                 if not (f.get('params') or {}).get('unconverged')]
    if not conv_fits:          # 全部未收敛：退回全池（兜底，不让 chosen 裸奔）
        conv_fits = fits
    return adopt_gate(ch, {f.get('model'): f.get('rwp_w') for f in conv_fits},
                      band_by_model=band_of)


#: /api/results 的旧结果（adopt=None）每次刷新都会现算 _adopt_of（含中段残差）。
#: 面板每 5 秒刷新一次，结果条数一多就是重复计算；这里按"决定 adopt 的字段
#: 签名"做一个小内存缓存，重拟合换掉结果后签名变化自然失效。
_ADOPT_MEMO = {}
_ADOPT_MEMO_MAX = 512


def _adopt_memo_key(rec):
    fits = rec.get('fits') or []
    sig = []
    for ft in fits:
        if isinstance(ft, dict):
            p = ft.get('params')
            unc = bool(p.get('unconverged')) if isinstance(p, dict) else False
            sig.append((ft.get('model'), ft.get('rwp_w'), unc))
        else:
            sig.append(None)
    return (rec.get('id'), rec.get('chosen'), tuple(sig),
            len(rec.get('f') or []), len(rec.get('z') or []))


def _adopt_of_memo(rec):
    """_adopt_of 的内存缓存版（只给 /api/results 补算用；异常不缓存）。"""
    try:
        key = _adopt_memo_key(rec)
    except Exception:
        return _adopt_of(rec)
    try:
        if key in _ADOPT_MEMO:
            return _ADOPT_MEMO[key]
        val = _adopt_of(rec)
    except Exception:
        return _adopt_of(rec)
    if len(_ADOPT_MEMO) >= _ADOPT_MEMO_MAX:
        _ADOPT_MEMO.clear()
    _ADOPT_MEMO[key] = val
    return val


#: params 里混着的元信息 / 别名 / 派生量，不算独立拟合参数。
#: 实现已移到 `fit_engine.n_free_params`（跨族比较与候选表要共用同一口径），
#: 这里保留名字只为旧引用不断裂。
_CAND_META = _fe_CAND_META
_CAND_PARAM_RE = _fe_CAND_PARAM_RE


def _n_free_params(params, model=''):
    """数真正独立的拟合参数（委托 fit_engine.n_free_params）。

    保留这个薄壳而不是全仓改名：`_cand_rows`、BIC/AICc 反推、导出都用
    这个名字，改名会牵动几条互不相干的路径。语义见引擎层的 docstring。
    """
    return _fe_n_free_params(params, model)


def _band_resid_rows(f, zm, z):
    """低/中/高三段相对残差 RMS（%），口径同 `fit_engine._band_resid`。

    与 bm_kk 的 `_band_rms` 一起构成同一套口径：按 **log f 三分位**切段
    （不是按索引），频点疏密不均时仍按十倍频程切。端部偏差常来自电感 L /
    窗口外扩散尾这类「模型表达不了但物理正常」的东西，中段才是结构证据。
    只做展示，不参与任何判据。
    """
    f = np.asarray(f, float)
    zm = np.asarray(zm)
    z = np.asarray(z, complex)
    if f.size < 9 or not (f.size == z.size == zm.size):
        return None
    rel = np.abs(zm - z) / np.maximum(np.abs(z), 1e-30)
    lf = np.log10(f)
    q1, q2 = (float(x) for x in np.quantile(lf, [1.0/3.0, 2.0/3.0]))
    masks = {'low': lf <= q1, 'mid': (lf > q1) & (lf <= q2), 'high': lf > q2}
    if not all(bool(v.any()) for v in masks.values()):
        return None
    out = {k: round(float(np.sqrt(np.mean(rel[v] ** 2)) * 100), 3)
           for k, v in masks.items()}
    out['n'] = {k: int(v.sum()) for k, v in masks.items()}
    out['f_low_max'] = round(float(10 ** q1), 6)
    out['f_mid_max'] = round(float(10 ** q2), 6)
    return out


def _cand_rows(rec):
    """把一条结果的全部候选整理成「候选模型」页的表格行。

    设计要点（与「EIS Battery Intelligence」的候选表对齐，但多两列它没有的）：
      1. AICc 不重跑拟合，直接从 BIC 反推——两者同源同一个加权残差：
             BIC  = n·ln(RSS_w/n) + k·ln n
             AICc = n·ln(RSS_w/n) + 2k + 2k(k+1)/(n-k-1)
         所以 AICc = BIC - k·ln n + 2k + 2k(k+1)/(n-k-1)。旧结果也能立刻显示。
      2. RSS/RMSE 用 Ω²/Ω（对方的单位），从已存的归一化 rmse 反算：
             rmse_stored = sqrt(mean|r|² / mean|Z|²)  →  RSS = N·rmse²·mean|Z|²
      3. 「贴界」不是听描述，是拿参数跟 bounds 直接比；「最差 ±」来自 rel_se。
      4. 等价类：rwp_w 差 <0.005pp 的候选标成同一解——不同拓扑给出逐位相同的
         残差时，数据无法区分它们，18 行并列会误导成「在挑模型」。
    """
    fits = [d for d in (rec.get('fits') or []) if (d.get('params') or {})]
    f = rec.get('f') or []
    zre = rec.get('z') or []
    zim = rec.get('zi') or []
    N = min(len(f), len(zre), len(zim))
    n = 2 * N
    z = w = None
    mz2 = 1.0
    if N:
        z = np.asarray(zre[:N], float) + 1j * np.asarray(zim[:N], float)
        w = 2 * np.pi * np.asarray(f[:N], float)
        mz2 = float(np.mean(np.abs(z) ** 2)) or 1.0
    rk = {x.get('model'): x for x in (rec.get('ranking') or [])}
    chosen = rec.get('chosen')
    adopt = _adopt_of(rec)

    rows = []
    zfits = rec.get('zfits') or {}
    masked = bool(rec.get('nmask'))
    for d in fits:
        m = d.get('model')
        params = d.get('params') or {}
        k = int(d['k']) if d.get('k') else _n_free_params(params, m)
        bic = d.get('bic')
        rwp_w = d.get('rwp_w')
        # ---- RSS / RMSE（Ω²/Ω，与文献、其它软件同单位）与加权 BIC ----
        # 优先用落盘的拟合曲线现算：这样 BMDRT/贝叶斯引擎（不报 BIC）也能有
        # 同一口径的 BIC，且 BIC_w 与 decide() 的加权口径一致。
        # 有屏蔽点时曲线覆盖全网格、与拟合用的点子集不同，退回引擎报的值。
        rss = rss_w = rmse_ohm = None
        if zfits.get(m) and N:
            try:
                zr, zi_ = zfits[m]
                zf = (np.asarray(zr[:N], float)
                      + 1j * np.asarray(zi_[:N], float))
                err = zf - z
                rss = float(np.sum(np.abs(err) ** 2))
                rss_w = float(np.sum(np.abs(err) ** 2 / np.abs(z) ** 2))
                rmse_ohm = math.sqrt(rss / n)
            except Exception:
                rss = rss_w = rmse_ohm = None
        if rss is None and d.get('rmse') is not None and N:
            rss = N * float(d['rmse']) ** 2 * mz2
            rmse_ohm = math.sqrt(rss / n)
        if bic is None and rss_w and not masked:
            bic = n * math.log(max(rss_w / n, 1e-30)) + k * math.log(n)
        # ---- AICc（与 BIC 同源，不必重跑）：BIC − k·ln n + 2k + 2k(k+1)/(n−k−1) ----
        aicc = None
        if bic is not None and n > k + 1:
            try:
                aicc = (float(bic) - k * math.log(n) + 2 * k
                        + 2.0 * k * (k + 1) / (n - k - 1))
            except Exception:
                aicc = None
        # ---- 贴界：R 类参数离上下界 <0.1% 即算贴上/下界 ----
        at_bound = []
        if w is not None and m in MODELS:
            md = MODELS[m]
            try:
                b = (md['bounds'](w, z) if callable(md['bounds'])
                     else md['bounds'])
                lo = np.asarray(b[0], float)
                hi = np.asarray(b[1], float)
                for i, nm in enumerate(md.get('param_names') or []):
                    if not (nm == 'Rs' or nm.startswith('R')):
                        continue
                    v = params.get(nm)
                    if v is None or i >= len(lo):
                        continue
                    v = float(v)
                    if not np.isfinite(v) or not (hi[i] > lo[i] > 0):
                        continue
                    # 相对容差：R 的上下界是 0.01/10 × |Z|max，跨几个数量级，
                    # 用绝对容差会把 0.83 Ω 也当成「下界」。
                    if v >= hi[i] * 0.999:
                        at_bound.append(nm + '=上界')
                    elif v <= lo[i] * 1.001:
                        at_bound.append(nm + '=下界')
            except Exception:
                pass
        # ---- 最差电阻相对标准误 ----
        rel = d.get('rel_se') or {}
        worst = None
        for nm, v in rel.items():
            if v is None or not (nm == 'Rs' or nm.startswith('R')):
                continue
            if worst is None or float(v) > worst[1]:
                worst = (nm, float(v))
        # ---- 参数级可信度诊断（task 1）：优先读落盘 diag；旧结果按 rel_se
        #      ≥50% / |ρ|≥0.995 的同口径回退（fit_core._diag_from_p 的定义）----
        dg = d.get('diag') if isinstance(d.get('diag'), dict) else {}
        ident_map = dg.get('identifiable') if isinstance(
            dg.get('identifiable'), dict) else {}
        ident_bad = [k for k, v in ident_map.items() if v is False]
        if not ident_map:
            ident_bad = [k for k, v in rel.items()
                         if isinstance(v, (int, float)) and v > 0.5]
            _ct = d.get('corr_top')
            if (isinstance(_ct, (list, tuple)) and len(_ct) == 3
                    and isinstance(_ct[2], (int, float))
                    and _ct[2] >= 0.995):
                for _nm in (_ct[0], _ct[1]):
                    if _nm not in ident_bad:
                        ident_bad.append(_nm)
        cond_num = dg.get('cond') if dg else d.get('cond_number')
        if isinstance(cond_num, (int, float)) and not np.isfinite(cond_num):
            cond_num = None
        frac_best = dg.get('frac_best') if dg else d.get('frac_best')
        corr_pairs = dg.get('corr') if dg else None
        if not corr_pairs and d.get('corr_top'):
            _ct = d.get('corr_top')
            if isinstance(_ct, (list, tuple)) and len(_ct) == 3:
                corr_pairs = [list(_ct)]
        acf = d.get('acf')
        band = d.get('band') or None
        # 旧结果没有 band 字段：拿落盘的拟合曲线现算（不重跑拟合）。
        # 分段口径必须与 fit_engine._band_resid / bm_kk._band_rms 一致——
        # 按 log f 三分位切，不按索引——否则同一条谱在 KK 页和候选页会给出
        # 两个数，比不显示更糟。
        if band is None and N and zfits.get(m):
            try:
                zr, zi_ = zfits[m]
                band = _band_resid_rows(
                    np.asarray(f[:N], float),
                    np.asarray(zr[:N], float) + 1j*np.asarray(zi_[:N], float), z)
            except Exception:
                band = None
        # ---- 判定：三档短标签（详情进 note），和「对方只给诊断、不给结论」区分开 ----
        vfull = (rk.get(m) or {}).get('verdict') or ''
        if m == chosen:
            verdict = '不可引用' if (adopt and adopt.get('ok') is False) else '采纳'
        elif vfull.startswith('剔除') or vfull == '回退':
            verdict = '不可用' if vfull.startswith('剔除') else '回退'
        elif (worst and worst[1] > 0.5) or at_bound:
            verdict = '不可用'
        else:
            verdict = '候选'
        # ---- 诊断：可核对的数字，不用「弱可辨识/协方差病态」这种笼统话 ----
        notes = []
        if at_bound:
            notes.append('、'.join(at_bound))
        if worst and worst[1] > 0.2:
            notes.append('%s ±%.0f%%' % (worst[0], worst[1] * 100))
        ct = d.get('corr_top')
        if (ct and len(ct) == 3 and isinstance(ct[2], (int, float, np.floating))
                and np.isfinite(ct[2]) and ct[2] >= 0.99):
            notes.append('%s↔%s ρ=%.4f' % (ct[0], ct[1], ct[2]))
        if ident_bad:
            notes.append('不可辨识：' + '、'.join(str(x) for x in ident_bad[:4]))
        if acf is not None:
            notes.append('|r1|=%.2f' % float(acf))
        # T03：贝叶斯候选的采样可信度进候选页诊断列（与误差判定分列）。
        _sv = (rk.get(m) or {}).get('sample_verdict')
        if _sv and _sv not in ('采样可用',):
            notes.append(_sv)
        # bmdrt / 贝叶斯候选：把可核对的采样数字展开给用户，
        # 之前只有一句「未收敛对照」，展开和收起看到的一样多。
        _rk = rk.get(m) or {}
        for _key, _label in (('rhat_max', 'R̂max'), ('ess_min', 'ESS'),
                             ('ess_tail', 'ESS尾'), ('divergences', 'div'),
                             ('n_draw', 'draw')):
            _v = _rk.get(_key)
            if _v is None:
                continue
            if isinstance(_v, (int, float, np.floating)) and not np.isfinite(_v):
                continue
            notes.append('%s=%s' % (_label,
                         ('%g' % _v) if isinstance(_v, (int, float, np.floating))
                         else str(_v)))
        _stt = _rk.get('selection_status')
        if _stt:
            _gr = _rk.get('grade')
            notes.append('门禁=%s%s' % (_stt, ('/grade=%s' % _gr)
                                        if _gr is not None else ''))
        _cr = _rk.get('cmp_rank')
        if _cr is not None:
            try:
                _cr = int(_cr)
            except (TypeError, ValueError):
                pass
            notes.append('LOO配对#%s' % _cr)
        # 配对差与权重：ranking 行里早就有，但表里只展示名次（#0/#1），
        # 读者看不到「差多少」。名次差 1 可能是 dse 内的随机波动，也可能是
        # 实打实的一个 LOO 单位——不写数值就只能靠猜。
        # 口径照 bm_real.select_k：elpd_diff 以全局最优为基准、正数=更差；
        # dse 是逐点差的标准误，|Δ|<dse 时名次本身不成立。
        _ed, _dse = _rk.get('elpd_diff'), _rk.get('dse')
        if _ed is not None:
            try:
                _eds = ('%+.1f' % float(_ed))
            except (TypeError, ValueError):
                _eds = str(_ed)
            _dses = ''
            try:
                if _dse is not None and np.isfinite(float(_dse)):
                    _dses = '±%.1f' % float(_dse)
            except (TypeError, ValueError):
                _dses = ''
            notes.append('ΔELPD=%s%s' % (_eds, _dses))
        _wt = _rk.get('cmp_weight')
        if _wt is not None:
            try:
                _wt = float(_wt)
                if np.isfinite(_wt):
                    # 权重是 az.compare 的归一化 stacking 权重，长尾很多，
                    # 小于 0.1% 写成「<0.1%」比「0.000」有信息量。
                    notes.append('LOO权重=%s'
                                 % ('<0.1%' if 0 < _wt < 0.001
                                    else '%.1f%%' % (_wt * 100)))
            except (TypeError, ValueError):
                pass
        # 统一口径的自由参数个数：列里的 k 是引擎自己的 K（V 族=弧数，
        # n/a 族没有 K），跨族比较时读者要比的是"这条比那条多几个参数"，
        # 而 RMSE 同池比没有 BIC 的 ln n 惩罚替他们算这笔账。
        _knp = _rk.get('k_np')
        if _knp is not None and int(_knp) != k:
            notes.append('自由参数=%s' % _knp)
        if vfull and not vfull.startswith('采纳'):
            notes.append(vfull)
        al = (rk.get(m) or {}).get('alarm')
        if al:
            notes.append(al)
        rows.append(dict(
            model=m, k=k,
            rwp=d.get('rwp'), rwp_w=rwp_w,
            rss=None if rss is None else round(rss, 4),
            rmse=None if rmse_ohm is None else round(rmse_ohm, 5),
            bic=None if bic is None else round(float(bic), 2),
            aicc=None if aicc is None else round(aicc, 2),
            acf=None if acf is None else round(float(acf), 3),
            band=band,
            # 中段相对残差单独给一个顶层键：前端/结论卡要拿它跟采纳者对比
            # （「中段差 2 倍」这种话），埋在 band 里每次都要判空。
            mid=((band or {}).get('mid')),
            worst_se=None if not worst else dict(
                name=worst[0], pct=round(worst[1] * 100, 1)),
            at_bound=at_bound,
            # 参数级可信度摘要（task 1）：整行结论之外，逐参数是否可信、
            # 条件数、多起点一致比例与 top-3 相关对；旧结果无 diag 时为 None。
            ident_bad=ident_bad or None,
            cond=(round(float(cond_num), 2)
                  if isinstance(cond_num, (int, float))
                  and np.isfinite(cond_num) else None),
            frac_best=(round(float(frac_best), 3)
                       if isinstance(frac_best, (int, float))
                       and np.isfinite(frac_best) else None),
            corr_pairs=corr_pairs or None,
            diag=({k: dg[k] for k in ('ci95', 'ci_outside', 'q_bound',
                                      'rs_at_lo', 'arc_at_lo') if k in dg}
                  or None),
            verdict=verdict,
            note='；'.join(notes),
        ))

    # ---- ΔBIC / ΔAICc（以全池最优为基准）与等价类 ----
    bics = [r['bic'] for r in rows if r['bic'] is not None]
    aiccs = [r['aicc'] for r in rows if r['aicc'] is not None]
    b0 = min(bics) if bics else None
    a0 = min(aiccs) if aiccs else None
    for r in rows:
        r['dbic'] = (round(r['bic'] - b0, 2)
                     if (b0 is not None and r['bic'] is not None) else None)
        r['daicc'] = (round(r['aicc'] - a0, 2)
                      if (a0 is not None and r['aicc'] is not None) else None)
    rows.sort(key=lambda r: (r['rwp_w'] is None, r['rwp_w'] or 0))
    # 「拟合页模型下拉」的顺序：ranking ∪ 其余按**该引擎自己的口径**补齐。
    # 不能一律按 BIC：最小二乘 ranking 是 metric='BIC'，bmdrt 全自动是
    # metric='ELPD'（配对 LOO），贝叶斯混池是 'RMSE'——三者不可混排。
    # ranking 本身已经按引擎口径排好（采纳者置顶），原样保留其顺序；
    # 没进 ranking 的旧候选才按 ranking[0].metric 的同口径值补在后面。
    ranking = [x for x in (rec.get('ranking') or [])
               if isinstance(x, dict) and x.get('model')]
    metric = str((ranking[0].get('metric') if ranking else '') or 'BIC').upper()
    if metric == 'ELPD':
        # ELPD 越大越好，所以降序；缺失值排最后
        def _key(d):
            p = ((d.get('params') or {}).get('elpd')
                 if isinstance(d, dict) else None)
            return (p is None, -(float(p) if p is not None else 0))
    elif metric == 'RMSE':
        def _key(d):
            v = d.get('rmse') if isinstance(d, dict) else None
            return (v is None, float(v) if v is not None else 0)
    else:
        def _key(d):
            v = d.get('bic') if isinstance(d, dict) else None
            return (v is None, float(v) if v is not None else 0)
    rk = [str(x.get('model')) for x in ranking]
    fits = [d for d in (rec.get('fits') or [])
            if isinstance(d, dict) and d.get('model')]
    fits.sort(key=_key)
    sel_names = list(dict.fromkeys(
        rk + [str(d.get('model')) for d in fits]))
    sel_pos = {m: i + 1 for i, m in enumerate(sel_names)}
    for r in rows:
        r['sel_order'] = sel_pos.get(r['model'], 10 ** 6)
        r['sel_metric'] = metric      # 前端 tooltip 里写明口径，别让人误以为是 BIC
    # 排序键口径说明（fit_engine.decide 写在第 0 行上）：最小二乘的 BIC 与
    # rwp_w 同源、与不加权的 rmse 不同源，三者可以合法地给出相反次序。
    # 表头 tooltip 直接用这句，省得用户对着 rmse 列怀疑表排错了。
    # 旧结果没有 metric_note 字段——`_rebase_bic_weighted` 已经把它们的 BIC
    # 改算成加权口径了，所以这里按「LS 引擎 = 加权 BIC」补一句，别让老结果
    # 看起来像是没这个口径。
    metric_note = ''
    for x in ranking:
        if x.get('metric_note'):
            metric_note = str(x['metric_note'])
            break
    _bic_w = metric == 'BIC' and (
        any(isinstance(x.get('metric_note'), str) and '加权' in x['metric_note']
            for x in ranking)
        # 旧结果：BIC 已被 _rebase_bic_weighted 改算过（有标记即证明）
        or any((d.get('_bic_w_fixed') if isinstance(d, dict) else False)
               for d in (rec.get('fits') or [])))
    if not metric_note and _bic_w:
        metric_note = ('按加权 BIC 升序（采纳者置顶）：BIC 由模量加权残差 '
                       'Σ|Zm−Z|²/|Z|² 计算，与 Rwp_w 同源；rmse 列不加权，'
                       '两者可能给出相反次序')
    groups = []
    for i, r in enumerate(rows):
        r['rank'] = i + 1
        r['same_as'] = None
        if r['rwp_w'] is None:
            continue
        for g in groups:
            if abs(g['rwp_w'] - r['rwp_w']) < 0.005 and g['k'] == r['k']:
                r['same_as'] = g['rank']
                g['members'].append(r['model'])
                break
        else:
            groups.append(dict(rank=r['rank'], rwp_w=r['rwp_w'], k=r['k'],
                               members=[r['model']]))
    return dict(rows=rows,
                groups=[g for g in groups if len(g['members']) > 1],
                pruned=[p for p in (rec.get('pruned') or [])],
                chosen=chosen, winner=rec.get('winner'), adopt=adopt,
                sel_metric=metric, metric_note=metric_note,
                bic_weighted=bool(_bic_w))


def _kk_analyze(rec):
    """对一条谱跑 Lin-KK，返回逐点残差 / 重建曲线 / 建议坏点。

    在**全量数据**上跑（不套当前 mask）——KK 是模型无关检验，应该看到所有
    点；建议 → 屏蔽 → 再 KK 的迭代由调用方自己做。
    结果按 (sid, data_rev) 缓存：/api/kk 与 kk 出图共用；任何写状态操作会
    递增 data_rev 并清空缓存，不会返回旧谱/旧 mask 的结果。
    """
    sid = rec.get('id') if isinstance(rec, dict) else None
    ckey = ('kk', _data_rev(), sid or ('id', id(rec)))
    cached = CALC_CACHE.get(ckey)
    if cached is not None:
        return cached
    import ls_kk
    f = np.asarray(rec['f'], float)
    z = (np.asarray(rec['zre'], float)
         + 1j * np.asarray(rec['zim'], float))
    out = ls_kk.lin_kk(f, z)
    combo = np.sqrt(out['res_re'] ** 2 + out['res_im'] ** 2)
    thr = max(5.0 * float(np.median(combo)), 0.05)
    sug = [int(i) for i in np.where(combo > thr)[0]]
    res = {
        'f': f.tolist(),
        'combo': combo.tolist(),
        'res_re': np.asarray(out['res_re']).tolist(),
        'res_im': np.asarray(out['res_im']).tolist(),
        'zkk_re': np.asarray(out['Z_fit'].real).tolist(),
        'zkk_im': np.asarray(out['Z_fit'].imag).tolist(),
        'M': int(out['M']), 'mu': out['mu'],
        'M_scanned': int(out['M_scanned']),
        'L_fit': float(out['L_fit']),
        # 低/中/高三段残差（log f 三分位切段，与上游 dmdrt `_band_rms` 同口径）。
        # 端部偏差多来自 L / 窗口外扩散尾（Lin-KK 表达不了但物理正常），
        # 中段才是「数据自不自洽」的主证据——三者分列才能区分这两种情况。
        'rms_band': {k: (None if v is None or not np.isfinite(v) else float(v))
                     for k, v in (out.get('rms_band') or {}).items()},
        'band_f': out.get('band_f') or {},
        'suggested': sug, 'threshold': thr,
        'mask': list(rec.get('mask') or []),
    }
    CALC_CACHE.set(ckey, res)
    return res


def _alarm(acf, thr=0.85):
    """acf 超阈值的提示语，与 fit_engine._acf_note 同口径。"""
    try:
        a = abs(float(acf))
    except (TypeError, ValueError):
        return None
    if not np.isfinite(a) or a <= thr:
        return None
    return f'残差有结构 acf={a:.2f}>{thr}'


def _derive_ranking(fit_rows, chosen):
    """dec 没给 ranking 时（手动指定模型/旧结果）按 BIC→RMSE 补齐候选排序。

    只留残差过关的前几名：**加权** Rwp 不高于最优 1.5 倍（与拟合同源）。
    acf 只标不筛——见 fit_engine._acf_note。
    """
    if not fit_rows:
        return []
    has_bic = any(r.get('bic') is not None for r in fit_rows)
    key, metric = ('bic', 'BIC') if has_bic else ('rmse', 'RMSE')
    rows = sorted(fit_rows, key=lambda r: (r.get(key) if r.get(key) is not None
                                           else float('inf')))
    rwps = [r['rwp_w'] for r in rows if r.get('rwp_w') is not None]
    min_rwp = min(rwps) if rwps else None
    out = []
    for r in rows:
        rwp, rwp_w, acf = r.get('rwp'), r.get('rwp_w'), r.get('acf')
        if r['model'] != chosen:
            if rwp_w is not None and min_rwp is not None:
                if rwp_w > max(min_rwp*1.5, min_rwp+0.3):
                    continue
        base = rows[0].get(key)
        v = r.get(key)
        out.append(dict(model=r['model'], metric=metric,
                        value=(round(float(v), 3) if v is not None else None),
                        delta=(round(float(v)-float(base), 3)
                               if (v is not None and base is not None) else None),
                        rmse=r.get('rmse'), rwp=rwp, rwp_w=rwp_w, acf=acf,
                        alarm=_alarm(acf),
                        verdict=('采纳' if r['model'] == chosen else '候选')))
        if len(out) >= 3:
            break
    if chosen and not any(x['model'] == chosen for x in out):
        r = next((x for x in rows if x['model'] == chosen), None)
        if r is not None:
            out.insert(0, dict(model=chosen, metric=metric,
                               value=r.get(key), delta=None,
                               rmse=r.get('rmse'), rwp=r.get('rwp'),
                               rwp_w=r.get('rwp_w'), acf=r.get('acf'),
                               alarm=_alarm(r.get('acf')), verdict='采纳'))
    return out[:4]


def _effective_model(opts, st):
    """出图模型优先级：全局统一模型 > 逐条样式模型 > 自动（采纳）。

    「统一出图模型」是用户为整张图显式选的电路（跨电压比对场景），
    必须压过逐条微调；两条都没给才回落到各谱自己的采纳模型。
    """
    g = str(opts.get('model') or '')
    if g and g != 'auto':
        return g
    m = str((st or {}).get('model') or '')
    return m or 'auto'


def _picked_model(rec, picked):
    """电路图用的模型：与拟合线同一个口径（指定 → 可采纳 chosen → winner → 首候选）。

    采纳门槛不过（adopt.ok=False）时，拟合线和图标题已改用 winner；电路图
    若仍画被拦下的 chosen，同一个「自动」下会出现 Nyquist 曲线/标题是
    winner、电路图却是另一个电路（实例：MoO3-OER-1.0V，曲线
    X-QSER-K3-ZARC-Ws，电路 X-QSER-K1-ZARC-W）。直接复用 `_fit_model`
    保证曲线、标题、电路图三处永远同一模型。
    """
    return _fit_model(rec, picked)


def _fit_model(rec, picked=None):
    """拟合线专用：指定 → 可采纳的 chosen → winner → 第一个候选。

    采纳门槛（adopt.ok=False）表示 chosen 只是唯一过数值门的回退模型，
    残差明显劣于全池最优，不能拿它的 Rct/τ 当结论；画拟合线时改画
    winner，并在汇总表 fit_model 列写明实际用的是谁。
    """
    if picked and picked != 'auto' and rec.get('zfits') and picked in rec['zfits']:
        return picked
    ch = rec.get('chosen')
    if ch and ch != 'NONE' and _adopt_of(rec) is None:
        return ch
    if rec.get('winner'):
        return rec['winner']
    fits = rec.get('fits') or []
    return fits[0]['model'] if fits else None
