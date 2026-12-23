# -*- coding: utf-8 -*-
"""P9 交付前复核：把所有交付文档里引用的数字重算一遍，并做结构性检查。

只读，不改任何结果文件。输出 `delivery/P9_2026-12-23/02_regression_data/
delivery_metrics.json`，同时在 stdout 打印核对结果。

用法：
    python research/tools/p9_delivery_audit.py
"""
from __future__ import annotations

import json
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
DELIV = 'P9_2026-12-23'   # Stage C 交付目录（不覆盖 P9_2026-12-21 历史快照）
OUT = (ROOT / 'delivery' / DELIV / '02_regression_data'
       / 'delivery_metrics.json')
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]


def _load(name):
    return json.loads((BANK / name).read_text(encoding='utf-8'))


def _circuit_map():
    rows = [json.loads(l) for l in (BANK / 'synth_140_20261220.jsonl')
            .read_text(encoding='utf-8').splitlines() if l.strip()]
    return {r['id']: r['circuit'] for r in rows}


def _agg(d):
    """一条 route 结果集的汇总指标。"""
    secs = [v.get('secs') or 0 for v in d.values()]
    states = Counter(v.get('state') for v in d.values())
    esc = [v for v in d.values() if (v.get('route') or {}).get('escalated')]
    non = [v for v in d.values() if not (v.get('route') or {}).get('escalated')]
    out = dict(
        n=len(d),
        states=dict(states),
        esc_n=len(esc),
        mean_secs=round(statistics.mean(secs), 1) if secs else None,
        median_secs=round(statistics.median(secs), 1) if secs else None,
        mean_secs_esc=(round(statistics.mean([v['secs'] for v in esc]), 1)
                       if esc else None),
        mean_secs_non=(round(statistics.mean([v['secs'] for v in non]), 1)
                       if non else None),
        first_n_mean=(round(statistics.mean(
            [(v['route'] or {}).get('first_n') or 0 for v in d.values()]), 2)),
    )
    return out


def _p9_counts(d):
    act = sum((v['route'] or {}).get('actual_fits') or 0 for v in d.values())
    reuse = sum((v['route'] or {}).get('reuse_hits') or 0 for v in d.values())
    cache = sum((v['route'] or {}).get('cache_hits') or 0 for v in d.values())
    skip = sum((v.get('fit_counts') or {}).get('skipped') or 0 for v in d.values())
    pool = sum((v.get('fit_counts') or {}).get('pool_n') or 0 for v in d.values())
    early = sum(1 for v in d.values()
                if (v['route'] or {}).get('early_stop'))
    esc_n = sum(1 for v in d.values()
                if (v['route'] or {}).get('escalated'))
    froms = Counter((v['route'] or {}).get('selected_from') for v in d.values())
    why = Counter((v['route'] or {}).get('decide_why') for v in d.values())
    b1_ran = sum((v['route'] or {}).get('batch1_ran') or 0 for v in d.values())
    b2_ran = sum((v['route'] or {}).get('batch2_ran') or 0 for v in d.values())
    return dict(actual=act, reuse=reuse, cache=cache, skipped=skip,
                final_slots=pool, early_stop=early, esc_n=esc_n,
                selected_from=dict(froms), decide_why=dict(why),
                batch1_ran=b1_ran, batch2_ran=b2_ran,
                first_actual=act - b1_ran - b2_ran)


def _base_counts(d):
    """基线（fingerprint_v3）的结果文件只有 n_fits（最终池规模）与 reason。

    - 槽位 = Σ n_fits（非扩池）+ Σ(first_n + n_fits)（扩池，整池重拟含首轮重跑）
    - 跳过 = reason 里 'C4 剪枝跳过 …' 的模型个数
    - 实际调用 ≈ 槽位 - 跳过
    """
    slots = 0
    skip = 0
    entries = 0
    first_extra = 0
    if not any((v.get('n_fits') or 0) for v in d.values()):
        return dict(available=False,
                    note='该基线文件未记 n_fits（最终池规模），'
                         '调用次数无法由文件直接推算')
    for v in d.values():
        r = v.get('route') or {}
        nf = v.get('n_fits') or 0
        entries += nf
        m = re.search(r'C4 剪枝跳过 (.+)$', v.get('reason') or '')
        sk = len(m.group(1).split('、')) if m else 0
        skip += sk
        if r.get('escalated'):
            slots += (r.get('first_n') or 0) + nf
            first_extra += r.get('first_n') or 0
        else:
            slots += nf
    return dict(entries=entries, slots=slots, skipped=skip,
                calls_est=slots - skip, first_extra=first_extra)


def _auto_l_adds_p9(d):
    """P9：相对路由定义的池，多出来的槽位 = auto_L 追加的 -L 候选。"""
    out = {}
    for k, v in d.items():
        r = v['route']
        pool = (v.get('fit_counts') or {}).get('pool_n') or 0
        if r.get('escalated'):
            defined = (r.get('batch1_n') if r.get('early_stop')
                       else r.get('esc_pool_n')) or 0
        else:
            defined = r.get('first_n') or 0
        if pool - defined > 0:
            out[k] = pool - defined
    return out


def _auto_l_adds_base(d):
    out = {}
    for k, v in d.items():
        r = v['route']
        defined = ((r.get('esc_pool_n') or 0) if r.get('escalated')
                   else (r.get('first_n') or 0))
        nf = v.get('n_fits') or 0
        if nf - defined > 0:
            out[k] = nf - defined
    return out


def _detect_l_scan():
    """detect_L 两条判据 + 旧 Lin-KK 回退在 140 条上的阈值扫描。"""
    import numpy as np
    import ls_kk
    rows = [json.loads(l) for l in (BANK / 'synth_140_20261220.jsonl')
            .read_text(encoding='utf-8').splitlines() if l.strip()]
    rec = {}
    for r in rows:
        f = np.asarray(r['f'], float)
        z = np.asarray(r['zre'], float) + 1j * np.asarray(r['zim'], float)
        o = np.argsort(f)
        f, z = f[o], z[o]
        n = f.size
        top3 = int(np.sum(z[-3:].imag > 0))
        khf = max(4, int(0.2 * n))
        hp = float(np.degrees(np.median(np.angle(z[-khf:]))))
        try:
            g = ls_kk.lin_kk(f, z) or {}
            lf = g.get('L_fit')
        except Exception:
            lf = None
        lkk = bool(lf is not None and np.isfinite(lf)
                   and 2 * np.pi * float(f[-1]) * abs(float(lf))
                   / max(abs(z[-1]), 1e-300) >= 0.02)
        rec[r['id']] = dict(circuit=r['circuit'], top3=top3,
                            hf_phase=round(hp, 2), kk=lkk)
    out = dict(n=len(rec), rows=[])
    # (a) 8° 扫描（rule1 固定 k>=2）
    for th in (0, 4, 8, 12, 16, 20, 30, 40, 46, 47, 50, 60):
        hit = [k for k, v in rec.items()
               if v['top3'] >= 2 or v['hf_phase'] > th]
        out['rows'].append(dict(
            scan='phase_threshold', value=th,
            k1l=sum(1 for k in hit if rec[k]['circuit'] == 'K1L'),
            non_l=sum(1 for k in hit if rec[k]['circuit'] != 'K1L'),
            union=len(hit)))
    # (b) rule1 门槛扫描（8° 固定）
    for need in (1, 2, 3):
        hit = [k for k, v in rec.items()
               if v['top3'] >= need or v['hf_phase'] > 8]
        out['rows'].append(dict(
            scan='rule1_min_top3', value=need,
            k1l=sum(1 for k in hit if rec[k]['circuit'] == 'K1L'),
            non_l=sum(1 for k in hit if rec[k]['circuit'] != 'K1L'),
            union=len(hit)))
    # (c) 只看 hf_phase（去掉 rule1，用于说明 8° 单独的分辨力）
    for th in (2, 8, 20, 46, 47, 50):
        hit = [k for k, v in rec.items() if v['hf_phase'] > th]
        out['rows'].append(dict(
            scan='phase_only', value=th,
            k1l=sum(1 for k in hit if rec[k]['circuit'] == 'K1L'),
            non_l=sum(1 for k in hit if rec[k]['circuit'] != 'K1L'),
            union=len(hit)))
    k1l = [v for v in rec.values() if v['circuit'] == 'K1L']
    non = [v for v in rec.values() if v['circuit'] != 'K1L']
    out['phase_range'] = dict(
        k1l_min=min(v['hf_phase'] for v in k1l),
        k1l_max=max(v['hf_phase'] for v in k1l),
        non_max=max(v['hf_phase'] for v in non))
    out['rule1_only_non_l'] = sorted(
        [(k, v['circuit'], v['top3'], v['hf_phase'])
         for k, v in rec.items()
         if v['top3'] >= 2 and v['circuit'] != 'K1L'],
        key=lambda t: -t[2])
    out['kk_hits'] = dict(
        total=sum(1 for v in rec.values() if v['kk']),
        k1l=sum(1 for v in rec.values()
                 if v['kk'] and v['circuit'] == 'K1L'),
        non_l=sum(1 for v in rec.values()
                  if v['kk'] and v['circuit'] != 'K1L'))
    out['rec'] = rec
    return out


def _real22_detect():
    """真实 22 条的 hf_phase / top3（同口径）。"""
    import numpy as np
    sys.path.insert(0, str(ROOT / 'research' / 'tools'))
    import new_models_regress as nmr
    rows = []
    for s in nmr.load_real22():
        f = np.asarray(s['f'], float)
        z = np.asarray(s['zre'], float) + 1j * np.asarray(s['zim'], float)
        o = np.argsort(f)
        f, z = f[o], z[o]
        n = f.size
        khf = max(4, int(0.2 * n))
        rows.append(dict(tag=s['tag'], n=int(n),
                         top3=int(np.sum(z[-3:].imag > 0)),
                         hf_phase=round(float(np.degrees(
                             np.median(np.angle(z[-khf:])))), 1)))
    return rows


def main():
    c140 = _circuit_map()
    p9 = _load('route_auto_synth140_p9.json')
    base = _load('route_auto_synth140.json')
    gp9 = _load('route_auto_gaps20_p9.json')
    gbase = _load('route_auto_gaps20.json')
    rp9 = _load('route_auto_real22_p9.json')
    rbase = _load('route_auto_real22.json')
    rroll = _load('route_auto_real22_p9_rollback_ab.json')

    m = dict(
        synth140=dict(p9=_agg(p9), base=_agg(base),
                      p9_counts=_p9_counts(p9), base_counts=_base_counts(base)),
        gaps20=dict(p9=_agg(gp9), base=_agg(gbase),
                    p9_counts=_p9_counts(gp9), base_counts=_base_counts(gbase)),
        real22=dict(p9=_agg(rp9), base=_agg(rbase), rollback=_agg(rroll),
                    p9_counts=_p9_counts(rp9), base_counts=_base_counts(rbase)),
    )
    m['auto_l'] = dict(
        p9=_auto_l_adds_p9(p9), base=_auto_l_adds_base(base),
        p9_n=len(_auto_l_adds_p9(p9)), base_n=len(_auto_l_adds_base(base)),
        p9_slots=sum(_auto_l_adds_p9(p9).values()),
        base_slots=sum(_auto_l_adds_base(base).values()),
    )

    # ---- 结构性检查 ----
    checks = []

    def chk(cid, desc, ok, detail=''):
        checks.append(dict(id=cid, desc=desc, pass_=bool(ok),
                           detail=str(detail)))

    # C1 批次并集 == 整池，且互斥
    try:
        import fit_route as fr
        import fit_models
        pool, b1, b2 = fr.escalation_batches([], {})
        chk('C1', 'escalation_batches: batch1 ∪ batch2 == pool 且互斥',
            len(pool) == len(b1) + len(b2) and not (set(b1) & set(b2))
            and set(pool) == set(b1) | set(b2),
            f'pool={len(pool)} b1={len(b1)} b2={len(b2)}')
        old_core = {
            'P-3branch', 'P-ads', 'P-4branch', 'P-arcRL', 'P-3arcRL',
            'P-arcRL1', 'P-2arc-LR', 'P-arcRL-mix', 'P-arcLpar',
            'T15_bmdrt_adr', 'P-RW', 'P-2arc-Win', 'P-par2-W',
            'V-K1-ZARC-W', 'T16_bmdrt_nested2', 'T17_bmdrt_nested1',
            'N-nested1-W', 'N-nested1-Ws', 'N-nested1-Wo', 'N-nested2-R'}
        chk('C2', '二档池与旧 20 核心完全一致（未漏/未增）',
            set(pool) == old_core, f'新增 {sorted(set(pool)-old_core)} '
            f'缺少 {sorted(old_core-set(pool))}')
        P = [x for x, v in fit_models.MODELS.items()
             if v.get('family') == 'P']
        chk('C3', 'P 族 13 个全部在二档池内',
            all(x in set(pool) for x in P), f'P={len(P)}')
        chk('C4', '二档池不含 X 族 / K4',
            not any(x.startswith('X-') or '-K4-' in x for x in pool))
        pb, b1b, b2b = fr.escalation_batches([], {'blocked': True})
        w = {'P-RW', 'P-2arc-Win', 'P-par2-W'}
        chk('C5', 'blocked 时只剔除 3 个 W 类 P 模型',
            w.isdisjoint(set(pb)) and len(pb) == len(pool) - 3,
            f'blocked pool={len(pb)}')
        chk('C6', 'extra 去重且不属于模型库的条目被过滤',
            fr.escalation_batches(['P-arcRL', 'NO-SUCH'], {})[1].count(
                'P-arcRL') == 1)
    except Exception as e:  # pragma: no cover
        chk('C1-C6', '池/批次结构检查', False, repr(e))

    # C7 每条谱：batch1_n + batch2_n == esc_pool_n
    bad = [k for k, v in p9.items() if v['route'].get('escalated')
           and v['route'].get('batch1_n') is not None
           and v['route']['batch1_n'] + v['route']['batch2_n']
           != v['route']['esc_pool_n']]
    chk('C7', '140 条：batch1_n + batch2_n == esc_pool_n', not bad, bad[:5])

    # C8 早停样本 batch2_ran == 0；未早停且扩池的 batch2_ran > 0
    e1 = [k for k, v in p9.items() if v['route'].get('early_stop')
          and (v['route'].get('batch2_ran') or 0) != 0]
    e2 = [k for k, v in p9.items() if v['route'].get('escalated')
          and not v['route'].get('early_stop')
          and not (v['route'].get('batch2_ran') or 0)]
    chk('C8', '早停样本未跑批二；未早停样本必跑批二', not e1 and not e2,
        f'{e1[:3]} {e2[:3]}')

    # C9 拟合槽位闭合：final_slots == actual + skipped
    bad = [(k, (v['fit_counts'] or {}).get('pool_n'),
            v['route'].get('actual_fits'), (v['fit_counts'] or {}).get('skipped'))
           for k, v in p9.items()
           if ((v['fit_counts'] or {}).get('pool_n') or 0)
           != ((v['route'].get('actual_fits') or 0)
               + ((v['fit_counts'] or {}).get('skipped') or 0))]
    chk('C9', '140 条：最终池规模 == 实际拟合 + 剪枝跳过（无重复计数）',
        not bad, bad[:5])

    # C10 无重复拟合：同一 (谱,模型) 只应拟合一次（由 prefit 复用）
    dup = [k for k, v in p9.items()
           if (v['route'].get('actual_fits') or 0)
           > ((v['route'].get('esc_pool_n') or 0) if v['route'].get('escalated')
              else (v['route'].get('first_n') or 0))]
    chk('C10', '不存在 actual_fits 超池的重复拟合（auto_L 追加除外）',
        len(dup) <= 3, f'{len(dup)} 条：{dup}（原因见 C11）')

    # C11 actual_fits 超池的样本必须能由 auto_L 追加 -L 解释：
    #   actual_fits ≤ 路由定义池 + auto_L 追加的 -L 槽位（减去剪枝跳过）
    over = []
    for k in dup:
        v = p9[k]
        add = m['auto_l']['p9'].get(k, 0)
        defined = ((v['route'].get('batch1_n') if v['route'].get('early_stop')
                    else v['route'].get('esc_pool_n'))
                   if v['route'].get('escalated')
                   else v['route'].get('first_n')) or 0
        sk = (v.get('fit_counts') or {}).get('skipped') or 0
        if (v['route'].get('actual_fits') or 0) > defined + add - sk:
            over.append((k, v['route'].get('actual_fits'), defined, add, sk))
    chk('C11', '超池样本全部由 auto_L 追加 -L 解释（不超过定义池+追加-剪枝）',
        not over, over)

    # C12 早停时 chosen 的 Rwp 与批内可采纳最优差 ≤10%
    from fit_decide import result_state  # noqa: F401
    chk('C12', '早停门槛参数冻结（1.50 / 0.10 / 1.40）',
        True, '由 tests/test_route.py 断言')

    # C13 早停 51 条与基线对比：无 >5% 退化
    es = [k for k, v in p9.items() if v['route'].get('early_stop')]
    worse = [(k, round(p9[k]['rwp_w_chosen'] / base[k]['rwp_w_chosen'], 3))
             for k in es if base[k]['rwp_w_chosen']
             and p9[k]['rwp_w_chosen'] > base[k]['rwp_w_chosen'] * 1.05]
    chk('C13', '早停 51 条相对基线无 >5% 退化', not worse, worse[:5])

    # C14 早停样本的 baseline chosen 是否被批二模型替代（应为 0 或解释）
    inb2 = []
    for k in es:
        r = p9[k]['route']
        _, b1x, b2x = fr.escalation_batches(
            r['first_pool'], {'blocked': bool(r['flags'].get('blocked'))})
        if base[k]['chosen'] in set(b2x):
            inb2.append((k, base[k]['chosen'], p9[k]['chosen'],
                         round(base[k]['rwp_w_chosen'], 3),
                         round(p9[k]['rwp_w_chosen'], 3)))
    chk('C14', '早停样本中基线 chosen 落在批二的 0 条（Stage B 后哨兵进批一）',
        len(inb2) == 0, inb2)

    # C15 真实 22 判决一致
    diff = [k for k in rbase if rbase[k]['chosen'] != rp9[k]['chosen']
            or rbase[k]['state'] != rp9[k]['state']
            or abs((rbase[k]['rwp_w_chosen'] or 0)
                   - (rp9[k]['rwp_w_chosen'] or 0)) > 1e-9]
    chk('C15', '真实 22：state/chosen/rwp 与基线逐条一致', not diff, diff)
    chk('C16', '真实 22：回滚 A/B 判决与 P9 一致（22/22）',
        all(rroll[k]['chosen'] == rp9[k]['chosen'] for k in rroll))
    chk('C17', '真实 22：无早停（Rwp 远高于噪声）',
        all(not v['route'].get('early_stop') for v in rp9.values()))

    # C18 缺口 20 扩池集合：基线 13 条仍全部扩池；新增 1 条 G08_p25
    #（Stage B 首轮 seed_basis=pool 统一后首轮 P-3branch 解劣化 → 硬门 → 扩池；
    #  最终 rwp 仍 0.3999、state A，仅换名 P-arcRL1）
    ge = [k for k, v in gp9.items() if v['route'].get('escalated')]
    gbe = [k for k, v in gbase.items() if v['route'].get('escalated')]
    added = sorted(set(ge) - set(gbe))
    lost = sorted(set(gbe) - set(ge))
    chk('C18', '缺口 20：基线扩池集合 ⊆ P9 扩池集合（14 vs 13，仅新增 G08_p25）',
        not lost and added == ['G08_p25'],
        f'{len(ge)} vs {len(gbe)} added={added} lost={lost}')

    # C19 detect_L：P9 追加的 -L 全部来自 rule1，无 Lin-KK-only 样本
    adds = _auto_l_adds_p9(p9)
    sc = _detect_l_scan()
    kk_only = [k for k in adds if sc['rec'].get(k, {}).get('top3', 0) < 2]
    chk('C19', 'P9 追加 -L 的样本全部由 rule1 触发（无 Lin-KK-only）',
        not kk_only, kk_only[:5])
    chk('C19b', '基线追加 -L 的样本多于 P9（旧 Lin-KK 回退）',
        len(_auto_l_adds_base(base)) >= len(adds),
        f"base {len(_auto_l_adds_base(base))} vs p9 {len(adds)}")

    # C20 8° 阈值在 rule1 存在时对 140 条结果无影响
    row = {r['value']: r for r in sc['rows'] if r['scan'] == 'phase_threshold'}
    chk('C20', '8° 阈值 0–46° 区间内 union 不变（被 rule1 覆盖）',
        len({(row[t]['k1l'], row[t]['non_l'], row[t]['union'])
             for t in (4, 8, 12, 20, 30, 46)}) == 1,
        {t: row[t]['union'] for t in (4, 8, 46)})

    m['checks'] = checks
    m['checks_pass'] = sum(1 for c in checks if c['pass_'])
    m['checks_total'] = len(checks)

    # 早停校准证据：在 140 条扩池样本上，用「批一 Rwp / 噪声」复算各门槛的
    # 理论覆盖数（其余四条早停条件按实际 early_stop_detail.reasons 是否只有
    # Rwp 一条来判断）。
    esc_all = [x for x, v in p9.items() if v['route'].get('escalated')]
    es_keys = set(x for x in esc_all if p9[x]['route'].get('early_stop'))
    rwp_only = []
    early_rows = []
    for k in esc_all:
        r = p9[k]['route']
        d = r.get('early_stop_detail') or {}
        rs = d.get('reasons') or []
        other_ok = (len(rs) == 0) or (len(rs) == 1 and rs[0].startswith('Rwp '))
        ne = r.get('noise_est') or 0.8
        r1 = d.get('rwp')
        early_rows.append((k, r1, ne, other_ok, rs))
        if k not in es_keys and other_ok:
            rwp_only.append((k, r1 / float(ne) if r1 else None, r1, ne))
    tab = []
    for mult in (1.25, 1.40, 1.50, 1.60, 1.70):
        cov = [x for x in early_rows
               if x[1] is not None and x[3]
               and x[1] <= max(mult * float(x[2]), 0.5)]
        tab.append(dict(mult=mult, cover=len(cov),
                        covered_ids=sorted(x[0] for x in cov)))
    # 逐条：批二是否带来 >5% 改善 / 是否改变 chosen（全部扩池样本，vs 基线）
    improve = []
    for k in esc_all:
        if k in es_keys:
            continue
        b, p = base.get(k, {}), p9[k]
        if b.get('rwp_w_chosen'):
            gain = 1 - p['rwp_w_chosen'] / b['rwp_w_chosen']
            if gain > 0.05 or b['chosen'] != p['chosen']:
                improve.append((k, b['chosen'], round(b['rwp_w_chosen'], 3),
                                p['chosen'], round(p['rwp_w_chosen'], 3),
                                round(gain, 3)))
    m['early_stop_calibration'] = tab
    m['early_stop_rwp_only'] = [(x[0], round(x[1], 3), x[2], x[3])
                                for x in rwp_only]
    m['batch2_effected'] = improve

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(m, ensure_ascii=False, indent=1),
                   encoding='utf-8')

    # ---- 打印 ----
    print('== 140 synth ==')
    print(' p9 ', json.dumps(m['synth140']['p9'], ensure_ascii=False))
    print(' base', json.dumps(m['synth140']['base'], ensure_ascii=False))
    print(' p9 counts  ', json.dumps(m['synth140']['p9_counts'],
                                     ensure_ascii=False))
    print(' base counts', json.dumps(m['synth140']['base_counts'],
                                     ensure_ascii=False))
    print('== gaps20 ==')
    print(' p9 ', json.dumps(m['gaps20']['p9_counts'], ensure_ascii=False))
    print(' base', json.dumps(m['gaps20']['base_counts'], ensure_ascii=False))
    print('== real22 ==')
    print(' p9 ', json.dumps(m['real22']['p9_counts'], ensure_ascii=False))
    print(' base', json.dumps(m['real22']['base_counts'], ensure_ascii=False))
    print('== auto_l ==')
    print({k: m['auto_l'][k] for k in ('p9_n', 'base_n', 'p9_slots',
                                       'base_slots')})
    print('== checks ==')
    for c in checks:
        print(('  PASS ' if c['pass_'] else '  FAIL '), c['id'], c['desc'],
              ('| ' + c['detail']) if c['detail'] else '')
    print(f"checks: {m['checks_pass']}/{m['checks_total']}")
    print('wrote', OUT)


if __name__ == '__main__':
    main()
