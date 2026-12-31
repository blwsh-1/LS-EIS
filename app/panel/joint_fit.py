# -*- coding: utf-8 -*-
"""多谱联合分析（第一阶段：共享拓扑，参数独立）。

独立的分析层，不改写 fit_core / fit_pipeline 的判据；它只组合生产拟合入口，
把「同一条电路拓扑 T 能否解释一组谱」变成可汇总、可对比的对象。

第一阶段模型（对应设计讨论）：

    Z_i(ω) = Z(ω; T, θ_i),   i = 1..N
    L(T) = Σ_i L_i(T, θ_i)

因为各谱参数 θ_i 相互独立，这个阶段的最优解在每个谱上与「固定拓扑 T 的
单谱拟合」逐位一致；联合层真正新增的是**跨谱一致性判据**：

  - 同一个 T 在 N 条谱上分别过多少条数值硬门（`passed`）；
  - 有没有一个 T 能同时解释整组（`n_pass == n`）；
  - 单谱 AUTO 是否频繁选不同拓扑（对照 `single_auto_baseline`）；
  - 哪些谱对某个 T 失败、失败在哪个门（`fail_reasons`）。

后续阶段（部分共享参数 / 层级模型）才需要跨谱耦合目标函数；本模块不实现
它们，也不把「共享拓扑」当成「强迫所有谱用同一组参数」。
"""
from __future__ import annotations

import numpy as np


def _norm_series(series):
    """把输入序列统一成 [{'id','f','z','mask'}]（f 升序、z 真虚部 <0 容性）。"""
    out = []
    for i, it in enumerate(series or []):
        if isinstance(it, dict):
            sid = str(it.get('id', i))
            f = np.asarray(it['f'], float)
            z = np.asarray(it['z'], complex)
            mask = it.get('mask')
        elif len(it) >= 3:
            sid = str(it[0])
            f = np.asarray(it[1], float)
            z = np.asarray(it[2], complex)
            mask = it[3] if len(it) > 3 else None
        else:
            raise ValueError('series 项需要是 dict 或 (id, f, z[, mask])')
        if f.size < 3 or f.size != z.size:
            raise ValueError(f'{sid}: f/z 长度不匹配或点数 < 3')
        out.append(dict(id=sid, f=f, z=z, mask=mask))
    if not out:
        raise ValueError('series 为空')
    return out


def fit_topology_one(f, z, model, *, sid='', n_starts=None, mask=None,
                     allow_extrapolate=False, seed_basis=None):
    """单谱 + 固定拓扑 T 的独立拟合；返回可汇总的只读结果行。

    - 走生产 `fit_spectrum(models=[T], auto_L=False)` 与 decision 门控：
      `hard` 为空且拟合完成即 `passed=True`；
    - `decided_as` 是生产决策在这一个模型的池里最终选中的模型名（可能因
      ZARC→RC 降维改名；`passed` 仍针对传入的 T 本身）；
    - 参数 θ 只属于这条谱，不跨谱共享；本函数不修改任何全局状态。
    """
    import fit_engine as fe
    f = np.asarray(f, float)
    z = np.asarray(z, complex)
    row = dict(sid=str(sid), model=str(model), ok=False, passed=False,
               skipped=False, error=None, state=None, decided_as=None,
               rwp_w=None, rwp=None, bic=None, rmse=None, k=None,
               params={}, rel_se={}, frac_best=None, hard=[], warn=[],
               reason='')
    out = fe.fit_spectrum(
        f, z.real, z.imag, models=[model], n_starts=n_starts, auto=True,
        auto_L=False, allow_extrapolate=bool(allow_extrapolate), mask=mask,
        seed_basis=(seed_basis if seed_basis is not None else [model]))
    fits = out.get('fits') or {}
    r = fits.get(model)
    if not isinstance(r, dict):
        row['error'] = '模型未进入拟合结果（未知模型名？）'
        return row
    dec = out.get('dec') or {}
    dg = ((dec.get('gates') or {}).get(model) or {})
    row['skipped'] = bool(r.get('skipped'))
    row['error'] = r.get('error')
    row['decided_as'] = out.get('chosen')
    row['state'] = dec.get('state')
    row['reason'] = str(dec.get('reason') or '')
    row['hard'] = list(dg.get('hard') or [])
    row['warn'] = list(dg.get('warn') or [])
    row['frac_best'] = (float(r['frac_best'])
                        if isinstance(r.get('frac_best'), (int, float))
                        and np.isfinite(r['frac_best']) else None)
    if r.get('p') is not None:
        try:
            from fit_models import MODELS
            md = MODELS.get(model) or {}
            pn = list(md.get('param_names') or [])
            raw = r.get('params') or {}
            row['params'] = {k: float(raw[k]) for k in pn
                             if k in raw and isinstance(
                                 raw[k], (int, float, np.floating))
                             and np.isfinite(raw[k])}
            row['k'] = len(pn)
        except Exception:
            pass
        rs = r.get('rel_se') or {}
        row['rel_se'] = {str(k): (float(v) if isinstance(
            v, (int, float, np.floating)) and np.isfinite(v) else None)
            for k, v in rs.items()}
        for src, dst in (('rwp_w', 'rwp_w'), ('rwp', 'rwp'),
                         ('bic', 'bic'), ('rmse', 'rmse')):
            v = r.get(src)
            if isinstance(v, (int, float, np.floating)) and np.isfinite(v):
                row[dst] = float(v)
        row['ok'] = bool(row['rwp_w'] is not None and row['bic'] is not None)
        row['passed'] = bool(row['ok'] and not row['skipped']
                             and not row['hard'])
    return row


def fit_shared_topology(series, model, *, n_starts=None,
                        allow_extrapolate=False, progress=None):
    """对一组谱逐条拟合同一拓扑 T（参数独立），返回跨谱汇总字典。

    汇总字段：
      n / n_ok / n_pass / n_error / n_skipped
      bic_sum            各谱 BIC 之和（同谱同 n，可跨拓扑比较）
      rwp_w_mean / rwp_w_max
      fail_reasons       未过门/失败原因 → 次数（取 hard 第一条或 error）
      passed_ids / failed_ids
      rows               逐谱明细
    """
    items = _norm_series(series)
    rows = []
    for i, it in enumerate(items):
        if progress is not None:
            try:
                progress(i, len(items), it['id'], model)
            except Exception:
                pass
        rows.append(fit_topology_one(
            it['f'], it['z'], model, sid=it['id'], n_starts=n_starts,
            mask=it['mask'], allow_extrapolate=allow_extrapolate))
    if progress is not None:
        try:
            progress(len(items), len(items), '', model)
        except Exception:
            pass
    return summarize_rows(rows, model)


def summarize_rows(rows, model):
    """把若干 `fit_topology_one` 行汇总成跨谱摘要（纯函数，不改 rows）。"""
    rows = list(rows or [])
    fails = {}
    passed_ids, failed_ids = [], []
    bics, rwps = [], []
    for r in rows:
        if r.get('ok') and r.get('bic') is not None:
            bics.append(float(r['bic']))
        if r.get('ok') and r.get('rwp_w') is not None:
            rwps.append(float(r['rwp_w']))
        if r.get('passed'):
            passed_ids.append(r['sid'])
        else:
            failed_ids.append(r['sid'])
            if r.get('error'):
                key = 'error:' + str(r['error'])[:60]
            elif r.get('skipped'):
                key = 'skipped（剪枝）'
            elif r.get('hard'):
                key = str(r['hard'][0])[:80]
            else:
                key = '未完成拟合'
            fails[key] = fails.get(key, 0) + 1
    return dict(model=str(model), n=len(rows),
                n_ok=sum(1 for r in rows if r.get('ok')),
                n_pass=len(passed_ids),
                n_error=sum(1 for r in rows if r.get('error')),
                n_skipped=sum(1 for r in rows if r.get('skipped')),
                bic_sum=(float(np.sum(bics)) if len(bics) == len(rows)
                         else None),
                rwp_w_mean=(float(np.mean(rwps)) if rwps else None),
                rwp_w_max=(float(np.max(rwps)) if rwps else None),
                fail_reasons=fails,
                passed_ids=passed_ids, failed_ids=failed_ids,
                rows=rows)


def search_shared_topologies(series, models, *, n_starts=None,
                             allow_extrapolate=False, progress=None):
    """在一组候选拓扑上做第一阶段搜索。

    返回列表（已排序：先按 n_pass 降序，再按 bic_sum 升序，再按模型名），
    每项是 `fit_shared_topology` 的汇总加 `rank` 字段。
    """
    items = _norm_series(series)
    seen, ordered = set(), []
    for m in models or []:
        if m in seen:
            continue
        seen.add(m)
        ordered.append(m)
    out = []
    for j, m in enumerate(ordered):
        if progress is not None:
            try:
                progress(j, len(ordered), 'model', m)
            except Exception:
                pass
        out.append(fit_shared_topology(
            items, m, n_starts=n_starts,
            allow_extrapolate=allow_extrapolate))
    out.sort(key=lambda s: (-int(s['n_pass']),
                            float(s['bic_sum']) if s['bic_sum'] is not None
                            else float('inf'), s['model']))
    for i, s in enumerate(out):
        s['rank'] = i + 1
    return out


def best_shared_topology(summaries):
    """在 search 结果里给出「共同拓扑」判定：全过门且 BIC 最小者优先。"""
    if not summaries:
        return None
    full = [s for s in summaries
            if s['n_pass'] == s['n'] and s['n'] > 0
            and s.get('bic_sum') is not None]
    if full:
        best = min(full, key=lambda s: s['bic_sum'])
        return dict(model=best['model'], n=best['n'], n_pass=best['n_pass'],
                    bic_sum=best['bic_sum'], covers_all=True,
                    note='存在一条拓扑在全部谱上过数值硬门')
    top = summaries[0]
    return dict(model=top['model'], n=top['n'], n_pass=top['n_pass'],
                bic_sum=top.get('bic_sum'), covers_all=False,
                note='没有拓扑能解释全部谱；仅报告过门数最多者')


def single_auto_baseline(series, *, n_starts=None, allow_extrapolate=False,
                         progress=None):
    """单谱独立 AUTO 基线（当前生产路径），用于与共享拓扑对照。

    返回每谱 chosen/state/rwp_w/bic 与拓扑分布统计。
    """
    import fit_engine as fe
    items = _norm_series(series)
    rows = []
    for i, it in enumerate(items):
        if progress is not None:
            try:
                progress(i, len(items), it['id'], 'AUTO')
            except Exception:
                pass
        f, z = it['f'], it['z']
        out = fe.fit_spectrum(
            f, z.real, z.imag, models=['AUTO'], n_starts=n_starts, auto=True,
            allow_extrapolate=bool(allow_extrapolate), mask=it['mask'])
        dec = out.get('dec') or {}
        cm = out.get('chosen')
        rf = (out.get('fits') or {}).get(cm) or {}
        rows.append(dict(
            sid=it['id'], chosen=cm, state=dec.get('state'),
            rwp_w=(float(rf['rwp_w']) if isinstance(
                rf.get('rwp_w'), (int, float, np.floating))
                and np.isfinite(rf['rwp_w']) else None),
            bic=(float(rf['bic']) if isinstance(
                rf.get('bic'), (int, float, np.floating))
                and np.isfinite(rf['bic']) else None),
            reason=str(dec.get('reason') or '')[:400],
        ))
    chosen = [r['chosen'] for r in rows]
    distinct = sorted({c for c in chosen if c})
    return dict(n=len(rows), rows=rows, n_distinct=len(distinct),
                distinct_topologies=distinct,
                states={s: sum(1 for r in rows if r['state'] == s)
                        for s in sorted({str(r['state']) for r in rows})})
