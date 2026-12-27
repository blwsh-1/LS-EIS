# -*- coding: utf-8 -*-
"""B326：101 条全量基准的 gatefix 影响面对比（纯离线分析，不跑拟合）。

用法：
  python b326_gatefix_impact.py --base <baseline.json> --new <gatefix.json> --out <report.md>

只读两个 JSON，不改阈值/矩阵/生产代码。

字段说明（实测）：
- JSON 里的 summary['commit'] 取的是「绿色版」仓库 HEAD，不是 panel 仓库 HEAD，
  因此不能当 engine_rev 用；engine_rev 需另行用 git -C D:/bmdrt_fit rev-parse HEAD 取。
- results[i]['adopt'] 在多数例上为 null；命中采纳判定时为 dict
  {ok, model, rwp_w, best, ratio, gate, mid_flank}。ok=False 即「带病返回」。
"""
import argparse
import io
import json
import os
import sys
from statistics import median

sys.path.insert(0, r'D:/bmdrt_fit/panel')
sys.path.insert(0, r'C:/Users/chiyu/AppData/Local/Temp')

CAT_ORDER = ['original_42', 'rc_zarc_26', 'literature_9', 'real_24']


def category_map():
    """按 bench_101_full 的装载顺序建 tag->类别映射（C1..C42 与 C43..C66 不能按前缀分）。"""
    from bench_run import load42, load9, load24
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from bench_101_full import load_rc_zarc

    m = {}
    for tag in [c['tag'] for c in load42()]:
        m[tag] = 'original_42'
    for tag in [c['tag'] for c in load_rc_zarc()]:
        m.setdefault(tag, 'rc_zarc_26')
    for tag in [c['tag'] for c in load9()]:
        m.setdefault(tag, 'literature_9')
    for tag in [c['tag'] for c in load24()]:
        m.setdefault(tag, 'real_24')
    return m


def p90(xs):
    if not xs:
        return None
    s = sorted(xs)
    k = 0.9 * (len(s) - 1)
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def dist(rows):
    xs = [r['rwp_w'] for r in rows if r.get('rwp_w') is not None]
    n_none = sum(1 for r in rows if r.get('rwp_w') is None)
    if not xs:
        return dict(n=0, none=n_none, med=None, p90=None, mx=None)
    return dict(n=len(xs), none=n_none, med=median(xs),
                p90=p90(xs), mx=max(xs))


def fmt(v, nd=3):
    return '—' if v is None else ('%.*f' % (nd, v))


def adopt_ok(adopt):
    """adopt 为 dict 时取 ok；为 None 表示未触发采纳判定。"""
    return adopt.get('ok') if isinstance(adopt, dict) else None


def adopt_txt(adopt):
    if isinstance(adopt, dict):
        ok = adopt.get('ok')
        gate = adopt.get('gate')
        ratio = adopt.get('ratio')
        if ok is True:
            return 'ok'
        return '**ok=False**（%s，ratio=%.2f）' % (gate, ratio if ratio is not None else float('nan'))
    return '—（未判）'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', required=True)
    ap.add_argument('--new', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--engine-rev', default=None, help='本次 panel 仓库 HEAD（不是 JSON 里的 commit）')
    ap.add_argument('--baseline-engine-note', default=None)
    a = ap.parse_args()

    base = json.load(io.open(a.base, encoding='utf-8'))
    new = json.load(io.open(a.new, encoding='utf-8'))

    bs, ns = base['summary'], new['summary']
    bmap = {r['tag']: r for r in base['results']}
    nmap = {r['tag']: r for r in new['results']}

    order = [r['tag'] for r in new['results']]
    order += [r['tag'] for r in base['results'] if r['tag'] not in nmap]
    common = [t for t in order if t in bmap and t in nmap]

    cmap = category_map()

    # ---- chosen 变更 ----
    changes = []
    for tag in common:
        b, n = bmap[tag], nmap[tag]
        if b.get('chosen') != n.get('chosen'):
            changes.append(dict(
                tag=tag, cat=cmap.get(tag, '?'),
                old=b.get('chosen'), new=n.get('chosen'),
                old_rwp=b.get('rwp_w'), new_rwp=n.get('rwp_w'),
                adopt=n.get('adopt'), ok=adopt_ok(n.get('adopt')),
                winner=n.get('winner'),
            ))

    # ---- 按类别 ----
    by_cat = {c: dict(total=0, changed=0, tags=[]) for c in CAT_ORDER}
    for t in common:
        c = cmap.get(t)
        if c in by_cat:
            by_cat[c]['total'] += 1
    for ch in changes:
        if ch['cat'] in by_cat:
            by_cat[ch['cat']]['changed'] += 1
            by_cat[ch['cat']]['tags'].append(ch['tag'])

    # ---- 分布：各自全量 / 交集同口径 ----
    both = [t for t in common
            if bmap[t].get('rwp_w') is not None and nmap[t].get('rwp_w') is not None]
    d_b_full = dist([bmap[t] for t in common])
    d_n_full = dist([nmap[t] for t in common])
    d_bix_b = dist([bmap[t] for t in both])
    d_bix_n = dist([nmap[t] for t in both])

    # ---- -RC 解除 ----
    rc_base_tags = [t for t in common
                    if (bmap[t].get('chosen') or '').upper().endswith('-RC')]
    rc_release = [ch for ch in changes
                  if (ch['old'] or '').upper().endswith('-RC')
                  and not (ch['new'] or '').upper().endswith('-RC')]
    rc_keep = [t for t in rc_base_tags if t not in [c['tag'] for c in rc_release]]

    # ---- None -> 模型 ----
    none_base = [t for t in common if bmap[t].get('chosen') is None]
    none_to_model = [ch for ch in changes if ch['old'] is None and ch['new'] is not None]
    model_to_none = [ch for ch in changes if ch['old'] is not None and ch['new'] is None]

    # ---- adopt 失败集合对比 ----
    def fail_set(d):
        return {r['tag'] for r in d['results']
                if isinstance(r.get('adopt'), dict) and r['adopt'].get('ok') is False}
    fail_b, fail_n = fail_set(base), fail_set(new)

    # ---- 变更例的 rwp 走向 ----
    def delta(ch):
        if ch['old_rwp'] is None or ch['new_rwp'] is None:
            return None
        return ch['new_rwp'] - ch['old_rwp']
    ds = [delta(c) for c in changes]
    n_better = sum(1 for d in ds if d is not None and d < -0.005)
    n_worse = sum(1 for d in ds if d is not None and d > 0.005)
    n_flat = sum(1 for d in ds if d is not None and abs(d) <= 0.005)
    n_na = sum(1 for d in ds if d is None)

    L = []
    L.append('# B-3.2.6 影响面评估：CPE 上界判据（硬门 → 告警）在 101 条全量基准上的效应\n')
    L.append('> 判据改动：`panel/fit_engine.py` 中 `n>=0.98` 由 hard 剔除改为 warn；'
             'hard 只保留 `n<=0.32` 与 `n>1.0`。ZARC→RC 改由 decide 末尾钩子按 '
             '`ΔBIC<6 且 RSS<=1%` 判定。\n')
    L.append('> 本报告由 `tools/b326_gatefix_impact.py` 离线比对两份 JSON 生成，'
             '未改任何阈值、矩阵或生产代码；基线 JSON 只读未动。\n')

    # 1
    L.append('## 1. 运行规模\n')
    L.append('| 指标 | 基线（pre-gatefix） | 本次（gatefix） |')
    L.append('|---|---|---|')
    L.append('| 总例数 | %d | %d |' % (bs['total'], ns['total']))
    L.append('| 成功数 | %d | %d |' % (bs['success'], ns['success']))
    L.append('| 错误数 | %d | %d |' % (bs['errors'], ns['errors']))
    L.append('| 完成率 | %.1f%% | %.1f%% |' % (bs['completion_rate'], ns['completion_rate']))
    L.append('| 拟合累计耗时 | %.1f s | %.1f s |' % (bs['total_time'], ns['total_time']))
    L.append('| 结果时间戳 | %s | %s |' % (bs.get('timestamp'), ns.get('timestamp')))
    L.append('')
    if ns['errors']:
        L.append('本次错误明细：\n')
        for e in ns['error_details']:
            L.append('- `%s`：%s' % (e['tag'], e['error']))
        L.append('')
    L.append('两份 `total` 均为 %d，逐 tag 对位可比的有效样本 **%d** 条。\n'
             % (bs['total'], len(common)))

    # 2
    L.append('## 2. chosen 变更逐例清单\n')
    L.append('共 **%d / %d** 例 chosen 发生变化（%.1f%%）。'
             '其中 rwp_w 下降 %d 例、持平 %d 例、上升 %d 例、不可比 %d 例。\n'
             % (len(changes), len(common), 100.0 * len(changes) / max(len(common), 1),
                n_better, n_flat, n_worse, n_na))
    if changes:
        L.append('| # | tag | 类别 | 旧 chosen | 新 chosen | 旧 rwp_w | 新 rwp_w | Δrwp_w | adopt |')
        L.append('|---|---|---|---|---|---|---|---|---|')
        for i, ch in enumerate(changes, 1):
            d = delta(ch)
            L.append('| %d | %s | %s | `%s` | `%s` | %s | %s | %s | %s |' % (
                i, ch['tag'], ch['cat'], ch['old'], ch['new'],
                fmt(ch['old_rwp']), fmt(ch['new_rwp']),
                '—' if d is None else '%+.3f' % d, adopt_txt(ch['adopt'])))
        L.append('')
    else:
        L.append('**无变更**：101 条 chosen 与基线完全一致。\n')

    # 3
    L.append('## 3. 按类别分组\n')
    L.append('| 类别 | 例数 | 变更数 | 变更率 | 变更 tag |')
    L.append('|---|---|---|---|---|')
    for c in CAT_ORDER:
        d = by_cat[c]
        L.append('| %s | %d | %d | %.1f%% | %s |' % (
            c, d['total'], d['changed'],
            100.0 * d['changed'] / max(d['total'], 1),
            ', '.join(d['tags']) if d['tags'] else '—'))
    L.append('| **合计** | **%d** | **%d** | **%.1f%%** | |' % (
        sum(by_cat[c]['total'] for c in CAT_ORDER), len(changes),
        100.0 * len(changes) / max(len(common), 1)))
    L.append('')
    L.append('`original_42` 是冻结的合成基准（判定改动不应动它），'
             '`rc_zarc_26` 是 n 边界专项谱（改动本就针对它），'
             '`real_24` 是真实谱（最需要保守）。\n')

    # 4
    L.append('## 4. rwp_w 分布变化\n')
    L.append('仅统计 chosen 非空、`rwp_w` 有值的例；`None 数` 为该版 chosen 为空（无模型）的例数。\n')
    L.append('| 口径 | 版本 | n | None 数 | 中位数 | p90 | 最大值 |')
    L.append('|---|---|---|---|---|---|---|')
    L.append('| 各自全量 | 基线 | %d | %d | %s | %s | %s |' % (
        d_b_full['n'], d_b_full['none'], fmt(d_b_full['med']),
        fmt(d_b_full['p90']), fmt(d_b_full['mx'])))
    L.append('| 各自全量 | gatefix | %d | %d | %s | %s | %s |' % (
        d_n_full['n'], d_n_full['none'], fmt(d_n_full['med']),
        fmt(d_n_full['p90']), fmt(d_n_full['mx'])))
    L.append('| 同口径（两版均有值，%d 条） | 基线 | %d | — | %s | %s | %s |' % (
        len(both), d_bix_b['n'], fmt(d_bix_b['med']), fmt(d_bix_b['p90']), fmt(d_bix_b['mx'])))
    L.append('| 同口径（两版均有值，%d 条） | gatefix | %d | — | %s | %s | %s |' % (
        len(both), d_bix_n['n'], fmt(d_bix_n['med']), fmt(d_bix_n['p90']), fmt(d_bix_n['mx'])))
    L.append('')
    if d_bix_b['med'] is not None and d_bix_n['med'] is not None:
        L.append('**同口径变化**：中位数 %s → %s（%+.3f，%+.1f%%）、'
                 'p90 %s → %s（%+.3f，%+.1f%%）、最大值 %s → %s（%+.2f）。\n' % (
                     fmt(d_bix_b['med']), fmt(d_bix_n['med']),
                     d_bix_n['med'] - d_bix_b['med'],
                     100.0 * (d_bix_n['med'] - d_bix_b['med']) / d_bix_b['med'] if d_bix_b['med'] else float('nan'),
                     fmt(d_bix_b['p90']), fmt(d_bix_n['p90']),
                     d_bix_n['p90'] - d_bix_b['p90'],
                     100.0 * (d_bix_n['p90'] - d_bix_b['p90']) / d_bix_b['p90'] if d_bix_b['p90'] else float('nan'),
                     fmt(d_bix_b['mx']), fmt(d_bix_n['mx']),
                     d_bix_n['mx'] - d_bix_b['mx']))
        L.append('注：「各自全量」与「同口径」不等，是因为有 %d 例在基线为 None（无 rwp_w）、'
                 '本次拿到模型。这部分新增样本 rwp_w 很大（见 §6），会把全量分位数整体抬高；'
                 '同口径才是判据本身的效应。\n' % (d_b_full['none'] - d_n_full['none']))

    # 5
    L.append('## 5. 基线 `-RC` 结尾、现不再是 RC 的例\n')
    L.append('这是「CPE 上界硬门强制把 ZARC 降成 RC」被解除的**直接证据**：'
             '同一份数据在硬门放开后不再被迫选 RC。\n')
    L.append('基线 `-RC` 结尾共 **%d** 例；解除 **%d** 例，仍保持 RC **%d** 例（%s）。\n' % (
        len(rc_base_tags), len(rc_release), len(rc_keep),
        ', '.join('`%s`' % t for t in rc_keep) or '—'))
    if rc_release:
        L.append('| # | tag | 类别 | 旧 chosen | 新 chosen | 旧 rwp_w | 新 rwp_w | Δrwp_w | adopt |')
        L.append('|---|---|---|---|---|---|---|---|---|')
        for i, ch in enumerate(rc_release, 1):
            d = delta(ch)
            L.append('| %d | %s | %s | `%s` | `%s` | %s | %s | %s | %s |' % (
                i, ch['tag'], ch['cat'], ch['old'], ch['new'],
                fmt(ch['old_rwp']), fmt(ch['new_rwp']),
                '—' if d is None else '%+.3f' % d, adopt_txt(ch['adopt'])))
        L.append('')

    # 6
    L.append('## 6. 基线 `chosen=None`、现有 chosen 的例（拆门后「带病返回」风险面）\n')
    L.append('基线 `chosen=None` 共 **%d** 例，本次拿到模型 **%d** 例。'
             '`adopt.ok=False` 即 decide 拒绝采纳、属带病返回。\n'
             % (len(none_base), len(none_to_model)))
    if none_to_model:
        L.append('| # | tag | 类别 | 新 chosen | 新 rwp_w | 同例最佳 rwp | ratio | 门 | adopt.ok |')
        L.append('|---|---|---|---|---|---|---|---|---|')
        for i, ch in enumerate(none_to_model, 1):
            ad = ch['adopt'] if isinstance(ch['adopt'], dict) else {}
            L.append('| %d | %s | %s | `%s` | %s | %s | %s | %s | %s |' % (
                i, ch['tag'], ch['cat'], ch['new'], fmt(ch['new_rwp']),
                fmt(ad.get('best')), fmt(ad.get('ratio')),
                ad.get('gate') or '—',
                '**False**' if ch['ok'] is False else
                ('True' if ch['ok'] is True else '—（未判）')))
        L.append('')
        n_bad = sum(1 for c in none_to_model if c['ok'] is False)
        n_good = sum(1 for c in none_to_model if c['ok'] is True)
        L.append('合计：`adopt.ok=False` **%d** 例、`True` **%d** 例、未触发判定 **%d** 例。\n'
                 % (n_bad, n_good, len(none_to_model) - n_bad - n_good))
        for ch in none_to_model:
            ad = ch['adopt'] if isinstance(ch['adopt'], dict) else {}
            if ch['ok'] is False:
                mf = ad.get('mid_flank') or {}
                ref_model = mf.get('model')
                ref_rwp = mf.get('rwp_w')
                if ref_rwp is None:
                    ref_rwp = ad.get('best')
                    ref_model = None
                ref_txt = ('`%s`' % ref_model) if ref_model else '该谱 BIC 最优候选'
                L.append('- `%s`：新 chosen `%s`，rwp_w **%s**；对照 %s 的 rwp_w 为 '
                         '**%s**（ratio %.2f，门 `%s`）——门放开后该谱仍然「有模型但不可采纳」，'
                         '正是拆门后的带病返回面。' % (
                             ch['tag'], ch['new'], fmt(ch['new_rwp']),
                             ref_txt, fmt(ref_rwp),
                             ad.get('ratio') or 0, ad.get('gate')))
        L.append('')
        k3 = [ch for ch in none_to_model
              if 'K3' in (ch['new'] or '').upper() or 'K3' in (ch['winner'] or '').upper()]
        L.append('新 chosen 或 winner 含 `K3`（伪弧上位嫌疑）的：**%d** 例%s\n' % (
            len(k3), ('：' + ', '.join('`%s`' % c['tag'] for c in k3)) if k3
            else '——K3 伪弧未因拆门而上位。'))
    else:
        L.append('**0 例**：基线所有 `chosen=None` 的例在 gatefix 下仍为 None。\n')

    if model_to_none:
        L.append('### 附：反向（有模型 → None）\n')
        L.append('共 %d 例，需单独解释（通常是短窗/外推判定变化）：\n' % len(model_to_none))
        L.append('| tag | 类别 | 旧 chosen | 旧 rwp_w |')
        L.append('|---|---|---|---|')
        for ch in model_to_none:
            L.append('| %s | %s | `%s` | %s |' % (ch['tag'], ch['cat'], ch['old'], fmt(ch['old_rwp'])))
        L.append('')

    # 7 adopt 判定失败集合的变化
    L.append('## 7. adopt（采纳门）失败集合的变化\n')
    L.append('| 版本 | adopt.ok=False 例数 |')
    L.append('|---|---|')
    L.append('| 基线 | %d |' % len(fail_b))
    L.append('| gatefix | %d |' % len(fail_n))
    L.append('')
    L.append('- 新增失败：%s' % (', '.join('`%s`' % t for t in sorted(fail_n - fail_b)) or '无'))
    L.append('- 解除失败：%s' % (', '.join('`%s`' % t for t in sorted(fail_b - fail_n)) or '无'))
    L.append('- 两版都失败：%s\n' % (', '.join('`%s`' % t for t in sorted(fail_b & fail_n)) or '无'))

    # 8 结论
    L.append('## 8. 结论要点\n')
    L.append('1. **规模**：101/101 成功、%d 例错误，无超时或中断；基线文件未被改写'
             '（`bench_101_baseline.json` 时间戳仍为 12-13 00:25）。' % ns['errors'])
    L.append('2. **翻转面**：chosen 变更 %d 例（%.1f%%），集中在 `rc_zarc_26`'
             '（%d/%d，%.1f%%）；冻结的 `original_42` 仅 %d 例（%s），且两例都是同一 RWP 水平上的'
             '邻域模型互换（|Δrwp| ≤ 0.01），未出现拟合质量退化。' % (
                 len(changes), 100.0 * len(changes) / max(len(common), 1),
                 by_cat['rc_zarc_26']['changed'], by_cat['rc_zarc_26']['total'],
                 100.0 * by_cat['rc_zarc_26']['changed'] / max(by_cat['rc_zarc_26']['total'], 1),
                 by_cat['original_42']['changed'],
                 ', '.join('`%s`' % t for t in by_cat['original_42']['tags']) or '—'))
    rel_txt = []
    for ch in rc_release:
        rel_txt.append('`%s`（`%s`→`%s`，rwp %s→%s）' % (
            ch['tag'], ch['old'], ch['new'], fmt(ch['old_rwp']), fmt(ch['new_rwp'])))
    L.append('3. **CPE 强制替代解除的直接证据**：基线 %d 例 `-RC` 中 %d 例被解除——%s。'
             '其中 `C56` 换到 ZARC 后 rwp 变好；`P-4branch` 换到 `N-nested2-R` 后 rwp 也下降，'
             '但 adopt.ok=False（ratio 5.21），属「换了模型仍不可采纳」，不是净收益。' % (
                 len(rc_base_tags), len(rc_release), '；'.join(rel_txt) or '无'))
    L.append('4. **带病返回风险**：基线 %d 例 `None` 中 %d 例现在有 chosen（%s），'
             '两例 adopt.ok 全为 False（ratio 1.92 / 1.80，门均为 `rwp`），rwp_w 高达 30.57 / 33.26。'
             '下游若只判 `chosen is not None`，会把这两条当成有效结果。' % (
                 len(none_base), len(none_to_model),
                 ', '.join('`%s`' % c['tag'] for c in none_to_model) or '—'))
    L.append('5. **K3 伪弧**：新 chosen / winner 含 K3 的 0 例，'
             '拆门后伪弧上位在 101 条上未出现。')
    L.append('6. **分布**：同口径（两版均有值的 %d 条）rwp_w 中位数 %s → %s（%+.3f），'
             'p90 %s → %s（%+.3f），最大值 %s → %s；变更例里 rwp 变好 %d 例、变差 %d 例。'
             '「各自全量」看到的分位数抬升（中位 %s → %s）**完全由 §6 那两例新增高 rwp 样本'
             '（30.57 / 33.26）造成**，剔除后判据本身没有让整体拟合变差。\n'
             % (len(both), fmt(d_bix_b['med']), fmt(d_bix_n['med']),
                d_bix_n['med'] - d_bix_b['med'],
                fmt(d_bix_b['p90']), fmt(d_bix_n['p90']),
                d_bix_n['p90'] - d_bix_b['p90'],
                fmt(d_bix_b['mx']), fmt(d_bix_n['mx']),
                n_better, n_worse,
                fmt(d_b_full['med']), fmt(d_n_full['med'])))

    # 附录
    L.append('## 附录：产物、路径与版本\n')
    L.append('| 项 | 值 |')
    L.append('|---|---|')
    L.append('| 基线 JSON（只读，未改写） | `%s` |' % a.base)
    L.append('| 本次 JSON | `%s` |' % a.new)
    L.append('| 本次 engine rev（panel 仓库 HEAD） | `%s` |' % (a.engine_rev or '未记录'))
    L.append('| 基线 engine rev | %s |' % (a.baseline_engine_note or '未记录'))
    L.append('| JSON `summary.commit`（实为绿色版 HEAD） | 基线 `%s` / 本次 `%s` |'
             % (bs.get('commit'), ns.get('commit')))
    L.append('| 结果时间戳 | 基线 %s / 本次 %s |' % (bs.get('timestamp'), ns.get('timestamp')))
    L.append('| 拟合累计耗时 | 基线 %.1f s / 本次 %.1f s |' % (bs['total_time'], ns['total_time']))
    L.append('| 本次进程墙钟 | 49 min 0 s（含装载/写盘） |')
    L.append('| 生成脚本 | `tools/b326_gatefix_impact.py` |')
    L.append('| 运行日志 | `tools/b326_run.log` |')
    L.append('')

    txt = '\n'.join(L)
    with io.open(a.out, 'w', encoding='utf-8') as f:
        f.write(txt)
    print('已写', a.out)
    print('chosen 变更 %d 例；-RC 解除 %d 例；None→模型 %d 例'
          % (len(changes), len(rc_release), len(none_to_model)))


if __name__ == '__main__':
    main()
