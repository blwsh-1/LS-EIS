# -*- coding: utf-8 -*-
"""S2 实验：adopt 门「全池最优」参考按硬门原因分类，检验剔除「数值无效」类的影响。

背景（见 P28 §4）：`fit_decide.adopt_gate` 的参考 = 本次 L1 池里所有非
unconverged 候选的最小加权 Rwp（包含硬门被剔除者）。设计意图是「明显更贴合
却被拒的候选 → 说明缺结构」。但若参考本身是数值无效的坏拟合（Rs 贴界偏差
极大 / 多起点不稳 / 未收敛），它并不构成结构证据，却会把可采纳候选压成 C 态
（如 MoO3-OER-0.8V 的 T18_bmdrt_nested3）。

本脚本用 `sched_eval_*.json` 的三张表离线复算（不改生产）：
  1) 把硬门原因分两类：
     - **A 数值无效**：多起点不稳 / 优化未收敛 / Rs 偏差 / 各类参数贴界
       （贴下界/贴上界/Q 贴界/CPE 指数贴界）；
     - **B 不可辨识/结构/窗口**：R 标准误 / 弧尾外推 / τ 间距重合 /
       扩散项顶替一个弧 / 其它未归入 A 的硬门原因。
  2) 对每条 sched 结果：old_ref = min rwp（非 skipped）；new_ref = min rwp
     （非 skipped 且不含 A 类硬门）；比较 `rwp ≤ max(1.5×ref, ref+0.8)` 的
     adopt 通过性变化。
  3) 交叉观察 state：old 失败且 new 通过的 C 态 = 会被放行的候选。

说明与局限：
  - 硬门原因取 `oracle_policy`（无则 `oracle`）的 `models[m]['hard']`
    （每模型最多前 3 条、60 字截断）；同模型在 sched L1 的 BIC/Rwp 与 oracle
    应逐位一致（同 seed 口径），脚本先校验匹配率。
  - adopt_gate 还有「中段侧翼」第二道，本脚本只复算全谱 Rwp 第一道；最终
    判决仍需真实重跑（P29 式）。
输出：research/synth_bank/adopt_ref_classify.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
DATASETS = ('moo3', 'real22', 'stress')

# A：数值无效 / 坏盆地（不作为「结构缺失」证据的参考）
_A_PATTERNS = ('多起点不稳', '未收敛', 'Rs 偏差', '贴下界', '贴上界',
               '贴界')
# B（其余）：不可辨识 / 结构 / 窗口；此列表仅用于展示
_B_PATTERNS = ('标准误', '弧尾外推', 'τ 间距', '扩散项顶替')


def classify(flags):
    """硬门原因 → 细类集合 + ('A'|'B') 归并。

    细类：unstable（多起点不稳）/ noconv（未收敛）/ rsdev（Rs 偏差）/
    bound（参数贴界：贴下界/贴上界/CPE/ Q）/ se（R 标准误）/ tail（弧尾外推）/
    tau（τ 间距）/ diff（扩散项顶替）/ other。
    A = unstable|noconv|rsdev|bound（数值无效/退化）；其余为 B（不可辨识/结构/窗口）。
    """
    cats, fine = set(), set()
    for h in (flags or []):
        s = str(h)
        if '多起点不稳' in s:
            fine.add('unstable')
        elif '未收敛' in s:
            fine.add('noconv')
        elif 'Rs 偏差' in s:
            fine.add('rsdev')
        elif '贴下界' in s or '贴上界' in s or '贴界' in s:
            fine.add('bound')
        elif '标准误' in s:
            fine.add('se')
        elif '弧尾外推' in s:
            fine.add('tail')
        elif 'τ 间距' in s:
            fine.add('tau')
        elif '扩散项' in s:
            fine.add('diff')
        else:
            fine.add('other')
    if fine & {'unstable', 'noconv', 'rsdev', 'bound'}:
        cats.add('A')
    if fine - {'unstable', 'noconv', 'rsdev', 'bound'}:
        cats.add('B')
    return cats, fine


# S2 候选规则：参考池排除哪些细类
RULES = {
    'broad': ('unstable', 'noconv', 'rsdev', 'bound'),
    'unstable_noconv': ('unstable', 'noconv'),
    'unstable_rsdev': ('unstable', 'noconv', 'rsdev'),
    'bound': ('bound',),
}


def _flags_of(op_models, m):
    v = (op_models or {}).get(m)
    if not isinstance(v, dict):
        return None
    return list(v.get('hard') or [])


def analyze(datasets=DATASETS):
    rows = []
    match_n = match_bad = 0
    for ds in datasets:
        p = BANK / ('sched_eval_%s.json' % ds)
        if not p.exists():
            continue
        res = json.loads(p.read_text(encoding='utf-8')).get('results') or {}
        for tag, rec in res.items():
            sc = rec.get('sched') or {}
            if not sc or not sc.get('chosen'):
                continue
            ms = sc.get('models') or {}
            op = ((rec.get('oracle_policy') or rec.get('oracle') or {})
                  .get('models') or {})
            # 口径校验：sched L1 与 oracle 的同模型 Rwp 是否一致
            for m, v in ms.items():
                ov = op.get(m) or {}
                if v.get('rwp_w') is not None and ov.get('rwp_w') is not None:
                    if abs(v['rwp_w'] - ov['rwp_w']) <= 0.02:
                        match_n += 1
                    else:
                        match_bad += 1
            ch = sc['chosen']
            cur = (ms.get(ch) or {}).get('rwp_w')
            pool = [(v['rwp_w'], m) for m, v in ms.items()
                    if not v.get('skipped') and v.get('rwp_w') is not None]
            if cur is None or not pool:
                continue
            pool.sort()
            old_ref, old_ref_m = pool[0]
            old_flags = _flags_of(op, old_ref_m) or []
            cats_old, fine_old = classify(old_flags)
            ok_old = cur <= max(1.5 * old_ref, old_ref + 0.8)
            variants = {}
            for rule, excl in RULES.items():
                valid = []
                for rwp, m in pool:
                    fl = _flags_of(op, m)
                    if fl is not None and (classify(fl)[1] & set(excl)):
                        continue
                    valid.append((rwp, m))
                if not valid:
                    valid = pool
                nref, nref_m = valid[0]
                nok = cur <= max(1.5 * nref, nref + 0.8)
                variants[rule] = dict(
                    new_ref=nref_m, new_ref_rwp=round(nref, 3),
                    new_ref_flags=_flags_of(op, nref_m) or [],
                    new_ref_is_chosen=bool(nref_m == ch),
                    ok_new=bool(nok), changed=bool(ok_old != nok))
            rows.append(dict(
                ds=ds, tag=tag, state=sc.get('state'), chosen=ch,
                chosen_rwp=round(cur, 3),
                old_ref=old_ref_m, old_ref_rwp=round(old_ref, 3),
                old_ref_flags=old_flags, old_ref_cats=sorted(cats_old),
                old_ref_fine=sorted(fine_old),
                ok_old=bool(ok_old), variants=variants,
            ))
    return rows, dict(rwp_match=match_n, rwp_mismatch=match_bad)


def summarize(rows):
    import collections
    ref_cats = collections.Counter()
    ref_fine = collections.Counter()
    for r in rows:
        ref_cats['+'.join(r['old_ref_cats']) or 'none'] += 1
        for t in r['old_ref_fine']:
            ref_fine[t] += 1
    by_rule = {}
    for rule in RULES:
        ch = [r for r in rows if r['variants'][rule]['changed']]
        by_rule[rule] = dict(
            n_changed=len(ch),
            n_new_ref_is_chosen=sum(
                1 for r in rows if r['variants'][rule]['new_ref_is_chosen']),
            per_ds={ds: sum(1 for r in ch if r['ds'] == ds)
                    for ds in DATASETS},
            changed=[dict(
                ds=r['ds'], tag=r['tag'], state=r['state'],
                chosen=r['chosen'], chosen_rwp=r['chosen_rwp'],
                old_ref=r['old_ref'], old_rwp=r['old_ref_rwp'],
                old_cats=r['old_ref_cats'], old_fine=r['old_ref_fine'],
                new_ref=r['variants'][rule]['new_ref'],
                new_rwp=r['variants'][rule]['new_ref_rwp'],
                new_flags=r['variants'][rule]['new_ref_flags'],
                new_is_chosen=r['variants'][rule]['new_ref_is_chosen'],
                ok_old=r['ok_old'], ok_new=r['variants'][rule]['ok_new'],
            ) for r in ch],
        )
    return dict(
        n=len(rows),
        old_ref_cat_counts=dict(ref_cats),
        old_ref_fine_counts=dict(ref_fine),
        by_rule=by_rule,
    )


def main(argv=None):
    rows, chk = analyze()
    s = summarize(rows)
    out = dict(check=chk, summary=s, rows=rows)
    outp = BANK / 'adopt_ref_classify.json'
    outp.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                    encoding='utf-8')
    print(json.dumps(dict(check=chk, summary={
        'n': s['n'],
        'old_ref_cat_counts': s['old_ref_cat_counts'],
        'old_ref_fine_counts': s['old_ref_fine_counts'],
        'by_rule': {k: {kk: vv for kk, vv in v.items() if kk != 'changed'}
                    for k, v in s['by_rule'].items()},
    }), ensure_ascii=False, indent=1))
    for rule in RULES:
        print('== rule', rule)
        for c in s['by_rule'][rule]['changed']:
            print('  %-7s %-40s st=%s chosen=%-20s %.2f | old=%-20s %.2f %s'
                  ' -> new=%-20s %.2f%s' % (
                      c['ds'], c['tag'][:40], c['state'], c['chosen'][:20],
                      c['chosen_rwp'], c['old_ref'][:20], c['old_rwp'],
                      '+'.join(c['old_cats']), c['new_ref'][:20],
                      c['new_rwp'],
                      '(=chosen)' if c['new_is_chosen'] else ''))


if __name__ == '__main__':
    main()
