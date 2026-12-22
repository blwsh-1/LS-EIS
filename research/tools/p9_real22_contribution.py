# -*- coding: utf-8 -*-
"""真实 22 条谱的逐条扩池贡献分析（Stage B P2，只读，不跑拟合）。

数据来源（均为归档，只读）：
  research/synth_bank/route_auto_real22_p9.json   …… 最终池逐模型 fits（bic/rwp_w/hard）
  research/synth_bank/p9_first_round_struct.json  …… 首轮 chosen/state/rwp（kind=='real'）

逐条回答用户 P2 的 7 个问题：
  1. 首轮最佳模型
  2. 最终最佳模型
  3. 是否改变拓扑（chosen / state）
  4. ΔBIC（最终 chosen vs 首轮 chosen，同池口径）
  5. Rwp 改善（相对值 / 绝对值）
  6. 参数稳定性（chosen 是否通过硬门；hard 文本；等价集合大小）
  7. 新增候选贡献（首轮之外模型里，谁进了 admissible / 谁 rwp/BIC 优于 chosen）

输出：
  research/synth_bank/real22_contribution_analysis.json
  research/reports/REAL22_CONTRIBUTION_ANALYSIS_2026-12-22.md
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SB = ROOT / 'research' / 'synth_bank'
OUT_JSON = SB / 'real22_contribution_analysis.json'
OUT_MD = ROOT / 'research' / 'reports' / 'REAL22_CONTRIBUTION_ANALYSIS_2026-12-22.md'


def _load(p):
    return json.loads(Path(p).read_text(encoding='utf-8'))


def _hard_of(fits_rows, model):
    for x in fits_rows:
        if x['model'] == model:
            return list(x.get('hard') or [])
    return None


def _row_of(fits_rows, model):
    for x in fits_rows:
        if x['model'] == model:
            return x
    return None


def main():
    p9 = _load(SB / 'route_auto_real22_p9.json')
    f1 = _load(SB / 'p9_first_round_struct.json')
    f1 = {k: v for k, v in f1.items() if v.get('kind') == 'real'}

    rows = []
    for tag, r in p9.items():
        rt = r.get('route') or {}
        fits = r.get('fits') or []
        first_pool = list(rt.get('first_pool') or [])
        # 首轮候选可能是首轮池 + auto_L 追加的 -L；chosen 直接取归档
        f0 = f1.get(tag) or {}
        ch0 = f0.get('chosen')
        st0 = f0.get('state')
        rwp0 = f0.get('rwp_w')
        ch1 = r.get('chosen')
        st1 = r.get('state')
        rwp1 = r.get('rwp_w_chosen')
        row_ch1 = _row_of(fits, ch1) or {}
        bic1 = row_ch1.get('bic')
        row_ch0 = _row_of(fits, ch0) if ch0 else None
        bic0 = row_ch0.get('bic') if row_ch0 else None
        dbic = (round(bic0 - bic1, 2) if (bic0 is not None
                                         and bic1 is not None) else None)
        # 改善：rwp 降幅（相对/绝对）
        gain_rel = (round(1 - rwp1 / rwp0, 4)
                    if (rwp0 and rwp1) else None)
        gain_abs = (round(rwp0 - rwp1, 4)
                    if (rwp0 is not None and rwp1 is not None) else None)
        adm = list(r.get('admissible') or [])
        eq = list(r.get('equivalent') or [])
        hard1 = list(row_ch1.get('hard') or [])
        # 新增候选 = 最终池里、不在首轮池（含 -L 追加）的模型
        new_models = [x['model'] for x in fits
                      if x['model'] not in set(first_pool)]
        contrib = []
        for m in new_models:
            x = _row_of(fits, m) or {}
            h = list(x.get('hard') or [])
            v = x.get('rwp_w')
            b = x.get('bic')
            mark = []
            if m == ch1:
                mark.append('最终选中')
            if m in adm:
                mark.append('可采纳')
            if m in eq:
                mark.append('等价')
            if (v is not None and rwp0 is not None and v < rwp0):
                mark.append('rwp优于首轮')
            if (b is not None and bic1 is not None and b < bic1 - 6.0):
                mark.append('BIC优于最终(Δ>6)')
            contrib.append(dict(model=m, rwp_w=v, bic=b, hard=h,
                                admissible=(m in adm), chosen=(m == ch1),
                                marks=mark))
        contrib.sort(key=lambda d: (d['rwp_w'] if d['rwp_w'] is not None
                                    else 1e9))
        rows.append(dict(
            tag=tag,
            first=dict(chosen=ch0, state=st0, rwp_w=rwp0,
                       bic=bic0, hard=(list(row_ch0.get('hard') or [])
                                       if row_ch0 else None)),
            final=dict(chosen=ch1, state=st1, rwp_w=rwp1, bic=bic1,
                       hard=hard1, admissible=adm, equivalent=eq),
            topology_changed=(ch0 != ch1),
            state_changed=(st0 != st1),
            dbic=dbic, rwp_gain_rel=gain_rel, rwp_gain_abs=gain_abs,
            selected_from=rt.get('selected_from'),
            escalated=rt.get('escalated'),
            escalated_reason=rt.get('esc_reason'),
            pool_n=rt.get('esc_pool_n'), b1_n=rt.get('batch1_n'),
            b2_n=rt.get('batch2_n'),
            first_n=rt.get('first_n'),
            n_admissible=len(adm), n_equivalent=len(eq),
            param_stable=(not hard1),
            new_contrib=contrib,
        ))

    summary = dict(
        n=len(rows),
        escalated=sum(1 for r in rows if r['escalated']),
        topology_changed=sum(1 for r in rows if r['topology_changed']),
        state_changed=sum(1 for r in rows if r['state_changed']),
        from_first=sum(1 for r in rows if r['selected_from'] == 'first'),
        from_batch1=sum(1 for r in rows if r['selected_from'] == 'batch1'),
        from_batch2=sum(1 for r in rows if r['selected_from'] == 'batch2'),
        final_state=dict((s, sum(1 for r in rows
                                 if r['final']['state'] == s))
                         for s in ('A', 'B', 'C', 'D')),
        first_state=dict((s, sum(1 for r in rows
                                 if r['first']['state'] == s))
                         for s in ('A', 'B', 'C', 'D')),
        rwp_improved=sum(1 for r in rows
                         if r['rwp_gain_rel'] is not None
                         and r['rwp_gain_rel'] > 0),
        rwp_improved_gt5pct=sum(1 for r in rows
                                if r['rwp_gain_rel'] is not None
                                and r['rwp_gain_rel'] > 0.05),
        new_models_total=sum(len(r['new_contrib']) for r in rows),
        new_chosen=sum(1 for r in rows
                       if r['selected_from'] in ('batch1', 'batch2')),
    )
    # 新增候选的「可采纳」命中次数（哪些模型进 admissible 最多）
    hit = {}
    for r in rows:
        for c in r['new_contrib']:
            if c['admissible']:
                hit[c['model']] = hit.get(c['model'], 0) + 1
    summary['new_admissible_counts'] = dict(
        sorted(hit.items(), key=lambda t: -t[1]))

    out = dict(summary=summary, rows=rows)
    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                        encoding='utf-8')

    # ---- Markdown 报告 ----
    L = []
    A = L.append
    A('# 真实 22 条谱：扩池逐条贡献分析（Stage B P2）')
    A('')
    A('- 数据：`research/synth_bank/route_auto_real22_p9.json`（P9 最终池逐模型'
      ' fits：rwp_w/bic/hard/admissible）')
    A('  与 `research/synth_bank/p9_first_round_struct.json`（kind=real，首轮'
      ' chosen/state/rwp）')
    A('- 性质：只读归档重排，不重跑拟合；**未修改任何生产代码阈值**')
    A('- 结论口径：拓扑改变 = chosen 变；状态改变 = 四态变')
    A('')
    A('## 1. 汇总')
    A('')
    A('| 指标 | 数值 |')
    A('|---|---|')
    A('| 谱数 | %d |' % summary['n'])
    A('| 扩池 | %d / %d |' % (summary['escalated'], summary['n']))
    A('| 首轮选中（selected_from=first） | %d |' % summary['from_first'])
    A('| 批一选中 | %d |' % summary['from_batch1'])
    A('| 批二选中 | %d |' % summary['from_batch2'])
    A('| 拓扑改变（chosen 变） | %d |' % summary['topology_changed'])
    A('| 状态改变 | %d |' % summary['state_changed'])
    A('| Rwp 改善（相对首轮） | %d |' % summary['rwp_improved'])
    A('| Rwp 改善 >5%% | %d |' % summary['rwp_improved_gt5pct'])
    A('| 首轮状态分布 | %s |' % summary['first_state'])
    A('| 最终状态分布 | %s |' % summary['final_state'])
    A('')
    A('## 2. 逐条')
    A('')
    A('| 谱 | 首轮 chosen（state, Rwp） | 最终 chosen（state, Rwp） | 拓扑变 |'
      ' 状态变 | ΔBIC | Rwp 改善 | 来源 | 最终 hard |')
    A('|---|---|---|---|---|---|---|---|---|')
    for r in rows:
        A('| %s | %s（%s, %s%%） | %s（%s, %s%%） | %s | %s | %s | %s | %s | %s |'
          % (r['tag'],
             r['first']['chosen'], r['first']['state'],
             r['first']['rwp_w'],
             r['final']['chosen'], r['final']['state'],
             r['final']['rwp_w'],
             '是' if r['topology_changed'] else '否',
             '是' if r['state_changed'] else '否',
             ('%.2f' % r['dbic']) if r['dbic'] is not None else '—',
             ('%.1f%%' % (r['rwp_gain_rel'] * 100))
             if r['rwp_gain_rel'] is not None else '—',
             r['selected_from'],
             '/'.join(r['final']['hard']) or '—'))
    A('')
    A('## 3. 新增候选贡献（只列进入 admissible 或优于首轮的）')
    A('')
    A('| 谱 | 模型 | rwp | BIC | 标记 | hard |')
    A('|---|---|---|---|---|---|')
    for r in rows:
        for c in r['new_contrib']:
            if c['marks'] and (c['admissible'] or 'rwp优于首轮' in c['marks']):
                A('| %s | %s | %s | %s | %s | %s |'
                  % (r['tag'], c['model'], c['rwp_w'], c['bic'],
                     '/'.join(c['marks']),
                     '/'.join(c['hard']) or '—'))
    A('')
    A('## 4. 新增候选命中统计（进入 admissible 的次数）')
    A('')
    A('| 模型 | 次数 |')
    A('|---|---|')
    for m, n in summary['new_admissible_counts'].items():
        A('| %s | %d |' % (m, n))
    A('')
    OUT_MD.write_text('\n'.join(L) + '\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
