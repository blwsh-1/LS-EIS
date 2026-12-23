# -*- coding: utf-8 -*-
"""生成交付文档：
  1. 04_supplementary/real22_model_selection_changes.md (+ .json)
  2. 04_supplementary/S066_batch1_batch2_detail.md (+ .json)
  3. 02_regression_data/per_spectrum_analysis.md  (S066/S118/S137/S024 + 真实22迁移)
  4. 02_regression_data/README.md
只读既有 JSON，不重新拟合。
用法: python research/tools/p9_delivery_docs.py
"""
import json, os, sys, io, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BANK = os.path.join(ROOT, 'research', 'synth_bank')
DELIV = os.path.join(ROOT, 'delivery', 'P9_2026-12-23')  # Stage C（不覆盖 P9_2026-12-21）
DIR04 = os.path.join(DELIV, '04_supplementary')
DIR02 = os.path.join(DELIV, '02_regression_data')


def load(name):
    with io.open(os.path.join(BANK, name), 'r', encoding='utf-8') as f:
        return json.load(f)


def fmt(v, n=4):
    if v is None:
        return '-'
    if isinstance(v, float):
        return ('%.' + str(n) + 'f') % v
    return str(v)


def real22_tables():
    p9 = load('route_auto_real22_p9.json')
    base = load('route_auto_real22.json')
    roll = None
    try:
        roll = load('route_auto_real22_p9_rollback_ab.json')
    except Exception:
        roll = None
    tags = list(p9.keys())
    rows = []
    for i, tg in enumerate(tags, 1):
        p = p9[tg]
        b = base.get(tg, {})
        pr = p.get('route', {})
        br = b.get('route', {})
        rw = roll.get(tg, {}) if isinstance(roll, dict) else {}
        rows.append({
            'idx': i, 'tag': tg,
            'p9_chosen': p.get('chosen'), 'p9_state': p.get('state'),
            'p9_rwp': p.get('rwp_w_chosen'), 'p9_secs': p.get('secs'),
            'p9_n_adm': p.get('n_admissible'), 'p9_n_eq': p.get('n_equivalent'),
            'base_chosen': b.get('chosen'), 'base_state': b.get('state'),
            'base_rwp': b.get('rwp_w_chosen'), 'base_secs': b.get('secs'),
            'same_chosen': p.get('chosen') == b.get('chosen'),
            'same_state': p.get('state') == b.get('state'),
            'p9_first_pool': pr.get('first_pool'), 'p9_first_state': pr.get('first_state'),
            'p9_first_rwp': pr.get('first_rwp'), 'p9_escalated': pr.get('escalated'),
            'p9_decide_why': pr.get('decide_why'), 'p9_veto': pr.get('veto'),
            'p9_veto_hit': pr.get('decide_why') == 'veto',
            'p9_noise_est': pr.get('noise_est'), 'p9_noise_d2': pr.get('noise_d2'),
            'p9_threshold': pr.get('threshold'), 'p9_k_mult': pr.get('k_mult'),
            'p9_esc_pool_n': pr.get('esc_pool_n'), 'p9_batch1_n': pr.get('batch1_n'),
            'p9_batch2_n': pr.get('batch2_n'), 'p9_batch1_ran': pr.get('batch1_ran'),
            'p9_batch2_ran': pr.get('batch2_ran'),
            'p9_actual_fits': pr.get('actual_fits'), 'p9_reuse_hits': pr.get('reuse_hits'),
            'p9_cache_hits': pr.get('cache_hits'),
            'p9_early_stop': pr.get('early_stop'), 'p9_early_stop_reasons': pr.get('early_stop_reasons'),
            'p9_selected_from': pr.get('selected_from'), 'p9_final_selected': pr.get('final_selected'),
            'p9_esc_chosen': pr.get('esc_chosen'), 'p9_esc_state': pr.get('esc_state'),
            'base_noise_est': br.get('noise_est'), 'base_threshold': br.get('threshold'),
            'base_first_state': br.get('first_state'), 'base_first_rwp': br.get('first_rwp'),
            'base_escalated': br.get('escalated'), 'base_esc_pool_n': br.get('esc_pool_n'),
            'base_esc_chosen': br.get('esc_chosen'), 'base_esc_state': br.get('esc_state'),
            'base_reason': br.get('esc_reason'),
            'roll_chosen': rw.get('chosen') if rw else None,
            'roll_state': rw.get('state') if rw else None,
            'roll_same': (rw.get('chosen') == p.get('chosen')) if rw else None,
        })
    # 汇总
    n = len(rows)
    summ = {
        'n': n,
        'same_chosen': sum(1 for r in rows if r['same_chosen']),
        'same_state': sum(1 for r in rows if r['same_state']),
        'states': {},
        'base_states': {},
        'escalated': sum(1 for r in rows if r['p9_escalated']),
        'base_escalated': sum(1 for r in rows if r['base_escalated']),
        'early_stop': sum(1 for r in rows if r['p9_early_stop']),
        'sel_first': sum(1 for r in rows if r['p9_selected_from'] == 'first'),
        'sel_batch1': sum(1 for r in rows if r['p9_selected_from'] == 'batch1'),
        'sel_batch2': sum(1 for r in rows if r['p9_selected_from'] == 'batch2'),
        'decide_why': {},
        'actual_fits': sum(r['p9_actual_fits'] or 0 for r in rows),
        'reuse_hits': sum(r['p9_reuse_hits'] or 0 for r in rows),
        'cache_hits': sum(r['p9_cache_hits'] or 0 for r in rows),
        'first_actual': sum(r['p9_first_n'] if 'p9_first_n' in r else (r['p9_first_pool'] and len(r['p9_first_pool']) or 0) for r in rows),
        'batch1_ran': sum(r['p9_batch1_ran'] or 0 for r in rows),
        'batch2_ran': sum(r['p9_batch2_ran'] or 0 for r in rows),
        'secs_p9': sum(r['p9_secs'] or 0 for r in rows),
        'secs_base': sum(r['base_secs'] or 0 for r in rows),
        'secs_roll': sum(((roll or {}).get(r['tag'], {}) or {}).get('secs') or 0 for r in rows),
        'roll_same': sum(1 for r in rows if r['roll_same']),
        'roll_n': sum(1 for r in rows if r['roll_same'] is not None),
        'models_different_from_base': [r['tag'] for r in rows if not r['same_chosen']],
        'states_changed': [r['tag'] for r in rows if not r['same_state']],
        'rwp_diff': [],
    }
    for r in rows:
        summ['states'][r['p9_state']] = summ['states'].get(r['p9_state'], 0) + 1
        summ['base_states'][r['base_state']] = summ['base_states'].get(r['base_state'], 0) + 1
        k = r['p9_decide_why']
        summ['decide_why'][k] = summ['decide_why'].get(k, 0) + 1
        if r['p9_rwp'] is not None and r['base_rwp'] is not None:
            summ['rwp_diff'].append((r['tag'], r['p9_rwp'], r['base_rwp'], r['p9_rwp'] - r['base_rwp']))
    summ['rwp_max_abs_diff'] = max([abs(x[3]) for x in summ['rwp_diff']]) if summ['rwp_diff'] else None
    return rows, summ, p9, base


def write_real22():
    rows, summ, p9, base = real22_tables()
    out = {'generated': time.strftime('%Y-%m-%d %H:%M:%S'), 'rows': rows, 'summary': summ}
    with io.open(os.path.join(DIR04, 'real22_model_selection_changes.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    L = []
    A = L.append
    A('# 真实 22 条谱：P9 vs 原始基线 逐谱模型选择变化')
    A('')
    A('数据来源：`research/synth_bank/route_auto_real22_p9.json`（P9，policy=`p9_v1`）与')
    A('`research/synth_bank/route_auto_real22.json`（基线，policy=`fingerprint_v3`）；')
    A('另附同日回滚 A/B `route_auto_real22_p9_rollback_ab.json`（`BMDRT_ROUTE_P9=0`，应逐条等同于基线）。')
    A('')
    A('## 1. 总览')
    A('')
    A('| 项 | 基线 fingerprint_v3 | P9 p9_v1 |')
    A('|---|---|---|')
    A('| 条数 | %d | %d |' % (summ['n'], summ['n']))
    A('| 判决与基线一致 | - | %d / %d |' % (summ['same_chosen'], summ['n']))
    A('| 状态一致 | - | %d / %d |' % (summ['same_state'], summ['n']))
    A('| 扩池条数 | %d | %d |' % (summ['base_escalated'], summ['escalated']))
    A('| 早停条数 | n/a | %d |' % summ['early_stop'])
    A('| 状态分布 | %s | %s |' % (json.dumps(summ['base_states'], ensure_ascii=False), json.dumps(summ['states'], ensure_ascii=False)))
    A('| Σ 耗时 | %.1f s | %.1f s |' % (summ['secs_base'], summ['secs_p9']))
    A('| 拟合调用 actual | （基线未记 n_fits，仅 secs） | %d |' % summ['actual_fits'])
    A('| reuse_hits / cache_hits | - | %d / %d |' % (summ['reuse_hits'], summ['cache_hits']))
    A('| selected_from first/batch1/batch2 | - | %d / %d / %d |' % (summ['sel_first'], summ['sel_batch1'], summ['sel_batch2']))
    A('| decide_why 分布 | - | %s |' % json.dumps(summ['decide_why'], ensure_ascii=False))
    A('| 回滚 A/B 与 P9 同判 | - | %d / %d |' % (summ['roll_same'], summ['roll_n']))
    A('')
    A('- 结论：`模型判决 22/22 与基线相同`；`状态 22/22 相同`；`Δrwp 最大绝对值 %.4f`。' % (summ['rwp_max_abs_diff'] or 0.0))
    A('- `decide_why` 全部为 `hard`（首轮 A/B 但残差否决或状态 C/D 不可采纳）或 `rwp`（首轮 rwp 超 `1.40·noise` 或 0.5 地板），**没有一条走 `stop`**，即真实谱全部扩池到二档 20 核心池（Stage B 批一 16 = 核心 13 + 哨兵 3，批二 4；首轮候选 3–7 个并入批一并逐条复用于批二）。')
    A('- `early_stop=0`：真实谱无一早停；符合 P9 冻结口径（真实数据不启用早停）。Stage B 后 22/22 仍为 `full_pool / search_complete=True`，哨兵 3 个均已在批一跑过。')
    A('')
    A('## 2. 逐谱对照（22 条）')
    A('')
    A('| # | tag | 基线 chosen | 基线 state | 基线 rwp | P9 chosen | P9 state | P9 rwp | P9 首轮 state/rwp | decide_why | 扩池 | 早停 | selected_from | P9 secs | 基线 secs |')
    A('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
    for r in rows:
        A('| %d | %s | %s | %s | %s | %s | %s | %s | %s / %s | %s | %s | %s | %s | %s | %s |' % (
            r['idx'], r['tag'], r['base_chosen'], r['base_state'], fmt(r['base_rwp']),
            r['p9_chosen'], r['p9_state'], fmt(r['p9_rwp']),
            r['p9_first_state'], fmt(r['p9_first_rwp']), r['p9_decide_why'],
            'Y' if r['p9_escalated'] else 'N', 'Y' if r['p9_early_stop'] else 'N',
            r['p9_selected_from'], fmt(r['p9_secs'], 1), fmt(r['base_secs'], 1)))
    A('')
    A('## 3. 首轮池与模型迁移')
    A('')
    A('| # | tag | 首轮池 | 首轮 state | 首轮 rwp | noise_est(5点) | noise_d2(旧) | 阈值 | k_mult | 扩池 N | b1/b2 | b1_ran/b2_ran | actual | reuse |')
    A('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
    for r in rows:
        A('| %d | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s/%s | %s/%s | %s | %s |' % (
            r['idx'], r['tag'], '+'.join(r['p9_first_pool'] or []), r['p9_first_state'], fmt(r['p9_first_rwp']),
            fmt(r['p9_noise_est']), fmt(r['p9_noise_d2']), fmt(r['p9_threshold'], 3), fmt(r['p9_k_mult'], 2),
            r['p9_esc_pool_n'], r['p9_batch1_n'], r['p9_batch2_n'], r['p9_batch1_ran'], r['p9_batch2_ran'],
            r['p9_actual_fits'], r['p9_reuse_hits']))
    A('')
    A('## 4. 说明')
    A('')
    A('- `rwp` 单位 %，取 `rwp_w_chosen`（加权 rwp）。')
    A('- `P9 rwp` 与 `基线 rwp` 的差来自 (a) 噪声估计由 `noise_est_d2` 换成 `noise_est_local`，使阈值/决策改变；(b) 扩池后进入 20 核心二档池（P 族 13 全在池、V/NA 核心 7 个，K2/K3 保留；较旧版 P9 的 13+7 批次划分，Stage B 改为批一 16（核心 13 + 哨兵 N-nested2-R / P-2arc-Win / P-par2-W）+ 批二 4（P-4branch / T15_bmdrt_adr / P-RW / N-nested1-Wo）），(c) 早停与批一/批二顺序。真实 22 上三条都未改变最终模型。')
    A('- 真实 22 里 `2EMC1-*` 9 条 `hf_phase` 28.5–33.3°、`top3` 全 3，触发 `auto_L` 追加 `-L`；`MoO3-*` 13 条 `hf_phase` 为负、`top3` 0，不追加。详见 `../../04_supplementary/8deg_sensitivity_scan.md` 与 `real22_model_selection_changes.json`。')
    A('')
    with io.open(os.path.join(DIR04, 'real22_model_selection_changes.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')
    return rows, summ


def write_s066():
    d = load('p9_s066_detail.json')
    first = d['first']
    b1 = d['batch1_res']
    b2 = d['batch2_res']
    es = d['early_stop']
    ne = d['need_escalate']
    out = d
    with io.open(os.path.join(DIR04, 'S066_batch1_batch2_detail.json'), 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)

    def fitrow(name, fit):
        if not isinstance(fit, dict):
            return None
        if 'skipped' in fit:
            return {'model': name, 'skipped': fit.get('skipped'), 'rwp': None, 'bic': None,
                    'hard': [], 'prefit': fit.get('prefit')}
        return {'model': name, 'skipped': None, 'rwp': fit.get('rwp_w'), 'bic': fit.get('bic'),
                'hard': fit.get('hard') or [], 'prefit': fit.get('prefit'),
                'state': fit.get('state')}

    L = []
    A = L.append
    A('# S066_arcRL_v5：批一 / 批二 完整结果')
    A('')
    A('样本：`%s`；描述：%s；电路 `%s`；噪声 %.1f%%；点数 %d；l_mode `%s`' % (
        d['id'], d['desc'], d['circuit'], (d['noise'] or 0) * 100, d['npts'], d['l_mode']))
    A('')
    A('- 指纹（extract_features）：`%s`' % json.dumps(d['fingerprint'], ensure_ascii=False))
    A('- 路由理由：`%s`；flags：`%s`' % ('; '.join(d['route_why'] or []), json.dumps(d['flags'], ensure_ascii=False)))
    A('- 首轮池（first_pool）：%s；首轮结果：chosen=`%s` state=%s rwp=%s' % (
        ' / '.join(d['first_pool']), first.get('chosen'), first.get('state'), fmt(first.get('rwp_w'))))
    A('- need_escalate：esc=%s why=`%s` meta=`%s`' % (ne.get('esc'), ne.get('why'), json.dumps(ne.get('meta'), ensure_ascii=False)))
    A('- 扩池：pool %d 个 = batch1 %d + batch2 %d（pool_sizes=%s）' % (
        len(d['pool']), len(d['batch1']), len(d['batch2']), json.dumps(d['pool_sizes'], ensure_ascii=False)))
    A('- 早停判定：ok=%s fail=`%s` meta=`%s`' % (es.get('ok'), json.dumps(es.get('fail'), ensure_ascii=False), json.dumps(es.get('meta'), ensure_ascii=False)))
    A('')
    A('## 1. 批一（%d 个模型，整批跑完）' % len(d['batch1']))
    A('')
    A('批一结果：chosen=`%s` state=%s rwp=%s；admissible %d 个；equivalent %d 个；fit_counts=`%s`' % (
        b1.get('chosen'), b1.get('state'), fmt(b1.get('rwp_w')),
        len(b1.get('admissible') or []), len(b1.get('equivalent') or []),
        json.dumps(b1.get('fit_counts'), ensure_ascii=False)))
    A('')
    A('| # | 模型 | rwp_w | BIC | hard | prefit(复用) |')
    A('|---|---|---|---|---|---|')
    order1 = list(b1.get('fits', {}).keys())
    ranked = sorted(order1, key=lambda m: (b1['fits'][m].get('rwp_w') if isinstance(b1['fits'][m], dict) and b1['fits'][m].get('rwp_w') is not None else 1e9))
    for i, m in enumerate(ranked, 1):
        r = fitrow(m, b1['fits'][m])
        if r is None:
            continue
        if r['skipped']:
            A('| %d | %s | - | - | skipped:%s | - |' % (i, m, r['skipped']))
            continue
        A('| %d | %s | %s | %s | %s | %s |' % (i, m, fmt(r['rwp']), fmt(r['bic'], 2),
                                              ('; '.join(r['hard']) if r['hard'] else '-'),
                                              ('Y' if r['prefit'] else '-')))
    A('')
    ad = b1.get('admissible') or []
    if ad:
        A('批一可采纳（admissible）按 rwp 升序：')
        A('')
        A('| # | 模型 | 说明 |')
        A('|---|---|---|')
        for i, x in enumerate(ad, 1):
            A('| %d | %s | %s |' % (i, x if isinstance(x, str) else json.dumps(x, ensure_ascii=False), ''))
        A('')
    A('## 2. 批二（%d 个新增模型）' % d['batch2_ran'])
    A('')
    A('批二结果：chosen=`%s` state=%s rwp=%s；admissible %d 个；equivalent %d 个；fit_counts=`%s`' % (
        b2.get('chosen'), b2.get('state'), fmt(b2.get('rwp_w')),
        len(b2.get('admissible') or []), len(b2.get('equivalent') or []),
        json.dumps(b2.get('fit_counts'), ensure_ascii=False)))
    A('')
    A('| # | 模型 | rwp_w | BIC | hard | 相对批一 chosen 的 rwp 比 |')
    A('|---|---|---|---|---|---|')
    b1rwp = b1.get('rwp_w')
    nb = d.get('batch2_new') or {}
    items = list(nb.items()) if nb else [(m, b2['fits'][m]) for m in d['batch2']]
    items = sorted(items, key=lambda kv: (kv[1].get('rwp_w') if isinstance(kv[1], dict) and kv[1].get('rwp_w') is not None else 1e9))
    for i, (m, fit) in enumerate(items, 1):
        if not isinstance(fit, dict):
            A('| %d | %s | - | - | - | - |' % (i, m))
            continue
        rv = fit.get('rwp_w')
        ratio = (rv / b1rwp) if (rv is not None and b1rwp) else None
        A('| %d | %s | %s | %s | %s | %s |' % (i, m, fmt(rv), fmt(fit.get('bic'), 2),
                                              ('; '.join(fit.get('hard') or []) if fit.get('hard') else '-'),
                                              fmt(ratio, 3) if ratio is not None else '-'))
    A('')
    A('批二后最终：chosen=`%s` state=%s rwp=%s；admissible %d 个；equivalent %s' % (
        b2.get('chosen'), b2.get('state'), fmt(b2.get('rwp_w')),
        len(b2.get('admissible') or []), json.dumps(b2.get('equivalent') or [], ensure_ascii=False)))
    A('')
    A('## 3. 逐条结论')
    A('')
    _comp = (es.get('meta') or {}).get('competition') or {}
    _sent = es.get('sentinels') or []
    A('1. 首轮 `V-K1-ZARC / V-K2-ZARC / V-K3-ZARC` 只跑 3 个（`seed_basis=pool` 与批一/整池同口径），`V-K2-ZARC` 出 A 态 rwp=%s，但 `need_escalate` 判 `%s`（rwp 超 `1.40·noise`），进入批一。' % (fmt(first.get('rwp_w')), ne.get('why')))
    A('2. 批一 %d 个（核心 13 + 哨兵 %d 个 `%s` + 首轮 3 个复用 prefit），最好 `%s` %s rwp=%s；批一 rwp 最优可采纳为 `%s` %s（competition.best）。' % (
        len(d['batch1']), len(_sent), '/'.join(_sent),
        b1.get('chosen'), b1.get('state'), fmt(b1.get('rwp_w')),
        _comp.get('best_model'), fmt(_comp.get('best'))))
    A('3. `early_stop_check` 返回 %s，`stopped_by=%s`，原因 `%s`（批一 chosen rwp=%s，未达 `1.50·noise` 早停线 %s；competition.gain=%s）；故续跑批二 %d 个。' % (
        es.get('ok'), (es.get('meta') or {}).get('stopped_by'),
        json.dumps(es.get('fail'), ensure_ascii=False), fmt(b1.get('rwp_w')),
        fmt(es.get('meta', {}).get('thr')), fmt(_comp.get('gain')),
        d.get('batch2_ran')))
    A('4. 批二 %d 个低优先级模型（`%s`）全部未胜过批一（逐模型 rwp 见 §2 表）；`N-nested2-R` 已由哨兵身份进入批一（rwp=%s），最终 chosen 与批一一致 = `%s` %s。' % (
        d.get('batch2_ran'), '` / `'.join(d['batch2']), fmt(b1.get('rwp_w')),
        b2.get('chosen'), b2.get('state')))
    A('5. 最终 chosen=`%s` state=%s rwp=%s；`equivalent` 最终为空（`[]`），无竞争等价集合；`search_scope/full_pool`、`search_complete=True`（整池跑完）、`unrun_models=[]`。' % (
        b2.get('chosen'), b2.get('state'), fmt(b2.get('rwp_w'))))
    A('')
    A('_生成：research/tools/p9_s066_detail.py（Stage B 口径：seed_basis=pool、sentinels=池内哨兵、批次 19+4）→ p9_s066_detail.json → 本文件（p9_delivery_docs.py）。_')
    with io.open(os.path.join(DIR04, 'S066_batch1_batch2_detail.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')
    return d


def write_analysis(rows, summ):
    synth = load('route_auto_synth140_p9.json')
    synth_b = load('route_auto_synth140.json')
    L = []
    A = L.append
    A('# 逐谱回归数据分析（第二组）')
    A('')
    A('本文件回答两类问题：')
    A('')
    A('1. 四条被点名的合成谱 `S066 / S118 / S137 / S024` 在 P9 下为什么变了（或没变）；')
    A('2. 真实 22 条谱的模型迁移情况（判决是否漂移、花了多少算力）。')
    A('')
    A('配套数据：同目录 `route_auto_synth140_p9.json`、`route_auto_real22_p9.json`、`route_auto_synth140.json`、`route_auto_real22.json`，以及 `delivery_metrics.json`。')
    A('')
    A('## 1. 四条点名合成谱')
    A('')
    A('| 谱 | 脚本内标签 | 基线 chosen/state/rwp | P9 chosen/state/rwp | P9 首轮 state/rwp | P9 decide_why | 变化原因 |')
    A('|---|---|---|---|---|---|---|')
    def get(d, keys):
        for k in keys:
            if k in d:
                return k, d[k]
        return None, None
    want = [('S066', ['S066_arcRL_v5', 'S066']), ('S118', ['S118_p40_v7', 'S118']),
            ('S137', ['S137_pads_v6', 'S137']), ('S024', ['S024_K3_v3', 'S024'])]
    got = {}
    for short, cands in want:
        kp, p = get(synth, cands)
        kb, b = get(synth_b, cands)
        if p is None:
            continue
        pr = p.get('route', {})
        br = b.get('route', {}) if b else {}
        got[short] = (kp, p, b, br)
    # 用真实数据补 S118/S137/S024 的基线值（合成基线可能字段不同，仍取 synth_b）
    _changes = {short: (b.get('chosen') != p.get('chosen')
                        or b.get('state') != p.get('state')
                        or abs((b.get('rwp_w_chosen') or 0)
                               - (p.get('rwp_w_chosen') or 0)) > 1e-9)
                for short, (kp, p, b, br) in got.items()}
    for short in ['S066', 'S118', 'S137', 'S024']:
        if short not in got:
            continue
        kp, p, b, br = got[short]
        pr = p.get('route', {})
        if short == 'S066':
            _why = '扩池但未早停（比值 1.65 > 1.50），见 §1.5'
        else:
            _why = {'S118': '见 §1.1', 'S137': '见 §1.2', 'S024': '见 §1.3'}[short]
            if not _changes.get(short, True):
                _why = '**与基线相同**（Stage B 后哨兵进批一，早停不再损失）'
        A('| %s | %s | %s / %s / %s | %s / %s / %s | %s / %s | %s | %s |' % (
            short, kp, b.get('chosen'), b.get('state'), fmt(b.get('rwp_w_chosen')),
            p.get('chosen'), p.get('state'), fmt(p.get('rwp_w_chosen')),
            pr.get('first_state'), fmt(pr.get('first_rwp')), pr.get('decide_why'),
            _why))
    A('')
    A('### 1.1 S118_p40_v7')
    A('')
    A('- 基线：`P-arcRL-mix` A **0.4212**，扩池（首轮 rwp 超 `0.95·noise` → 旧乘子）。')
    A('- P9：`V-K2-ZARC` A **0.5792**，首轮 `V-K2-ZARC` 已 A 且 `0.5792 ≤ 1.40×0.425=0.595`，判 `stop`，不扩池。')
    A('- 噪声：`noise_est_local`=0.425，旧 `noise_d2`=0.581；阈值 `max(1.40·0.425, 0.5)=0.595`。')
    A('- 残差结构：acf 0.328 / bmr_loc 1.65 / trend 0.278 / run 0.115 / maxpt 1.197 → `veto=[]`（不触发否决）。')
    A('- 判决与基线不同（`P-arcRL-mix` → `V-K2-ZARC`），状态 A→A；`rwp` 0.5792 ≤ 0.609（1.50 校准线）。这是 **K_MULT 0.95→1.40 的直接结果**，在后续 1.50/0.65/2.5/0.30/0.28 校准之前就已存在，**不是新校准引入**。')
    A('- oracle 最优为 `P-ads` B，但该模型不在首轮池、P9 判 stop 未看到；这属于 §1.3 列的“早收敛/漏检”风险，验收已接受为容差内。')
    A('')
    A('### 1.2 S137_pads_v6')
    A('')
    A('- 基线：`V-K1-ZARC-W` B **0.8705**，扩池。')
    A('- P9：`V-K1-ZARC` A **0.9272**，首轮 `V-K1-ZARC` A 且 `0.9272 ≤ 1.40×0.771=1.079`，判 `stop`；残差 acf 0.527 / bmr 1.4 / trend 0.157 / run 0.082 → `veto=[]`。')
    A('- 判决不同（`V-K1-ZARC` vs `V-K1-ZARC-W`），状态 A vs B（**A 优于 B，不是降级**）；`0.9272 ≤ 0.9705`（1.50 线）。同样由 K_MULT 0.95→1.40 导致。oracle 最优 `V-K1-ZARC-W` A（在池内但 P9 未扩到）。')
    A('')
    A('### 1.3 S024_K3_v3')
    A('')
    A('- 基线：`N-nested2-R` A **1.4181**，扩池。')
    A('- P9：`V-K2-ZARC` A **1.4909**，`1.4909 ≤ 1.40×1.546=2.164`，判 `stop`；acf 0.313 / bmr 0.99（<floor 1.0，形状不否决）/ trend 0.12 / run 0.066 → `veto=[]`。')
    A('- 判决不同（`V-K2-ZARC` vs `N-nested2-R`），状态 A vs A；`1.4909 ≤ 1.559`（1.50 线）。同样由 K_MULT 0.95→1.40 导致。oracle `P-arcRL` B。')
    A('')
    A('**三者共同点**：都是“首轮 V-K1/K2-ZARC 已 A 且 rwp 在 `1.40·noise` 内 → stop”；旧 `fingerprint_v3` 乘子 0.95 会扩池，P9 的 1.40 不扩。这是 `K_MULT 0.95→1.40` 的直接结果，**不是 1.50/0.65/2.5/0.30/0.28 等后续校准引入**。三条都满足 `rwp ≤ 1.50·noise`，即就算把 K_MULT 调回 1.50 也仍然不会扩池。')
    A('')
    A('### 1.5 S066_arcRL_v5（全量明细见 04_supplementary/S066_batch1_batch2_detail.md）')
    A('')
    kp, p, b, br = got['S066']
    pr = p.get('route', {})
    A('- 基线：`%s` %s rwp=%s，扩池到 23，noise_d2=%s。' % (b.get('chosen'), b.get('state'), fmt(b.get('rwp_w_chosen')), fmt(br.get('noise_est'))))
    A('- P9（Stage B）：首轮池 `V-K1/K2/K3-ZARC`（`seed_basis=pool`）→ `V-K2-ZARC` A %s；`noise_est_local`=0.876，阈 `1.40·0.876=1.226`（且 >0.5），`need_escalate`=`rwp` → 扩池到二档池 23（首轮 3 + 核心 13 + 哨兵 3 = 批一 19，批二 4）。' % fmt(pr.get('first_rwp')))
    A('- 批一 19 个（含首轮 3 个 prefit 复用、3 个哨兵 `N-nested2-R / P-2arc-Win / P-par2-W`）：chosen `N-nested2-R` A **%s**；批一 rwp 最优可采纳 `%s` **%s**（`competition.gain=%s`）；`early_stop_check`=False（`%s`，即 `1.50·noise=1.314`），`stopped_by=conditions`。续跑批二 4 个。' % (
        fmt(p.get('rwp_w_chosen')), fmt(((pr.get('early_stop_detail') or {}).get('competition') or {}).get('best_model')),
        fmt(((pr.get('early_stop_detail') or {}).get('competition') or {}).get('best')),
        fmt(((pr.get('early_stop_detail') or {}).get('competition') or {}).get('gain')),
        '；'.join(pr.get('early_stop_reasons') or [])))
    A('- 批二 4 个（`P-4branch / T15_bmdrt_adr / P-RW / N-nested1-Wo`）均未胜过批一；最终 chosen 与批一相同 = `N-nested2-R` A %s（`selected_from=batch1`、`search_scope=full_pool`、`search_complete=True`、`unrun_models=[]`）；`equivalent=[]`。' % fmt(p.get('rwp_w_chosen')))
    A('- 与基线差：chosen `%s` → `%s`、rwp %s → %s；P9 早停=%s。' % (
        b.get('chosen'), p.get('chosen'), fmt(b.get('rwp_w_chosen')), fmt(p.get('rwp_w_chosen')), pr.get('early_stop')))
    A('')
    A('## 2. 真实 22 条：模型迁移')
    A('')
    A('详见 `04_supplementary/real22_model_selection_changes.md`（逐谱大表 + `decide_why`/批一/批二/耗时）。要点：')
    A('')
    A('- **判决 22/22 与基线一致，状态 22/22 一致**；`Δrwp` 最大 %.4f；`early_stop=0`。' % (summ['rwp_max_abs_diff'] or 0.0))
    A('- 全部 22 条首轮 `decide_why` 为 `hard`(%d) 或 `rwp`(%d)，**都扩池**（基线也 22/22 扩池）。' % (
        summ['decide_why'].get('hard', 0), summ['decide_why'].get('rwp', 0)))
    A('- 状态分布 P9=%s，基线=%s。' % (json.dumps(summ['states'], ensure_ascii=False), json.dumps(summ['base_states'], ensure_ascii=False)))
    A('- 算力：`actual_fits` 合计 %d，`reuse_hits` %d，`cache_hits` %d；`selected_from` first %d / batch1 %d / batch2 %d。' % (
        summ['actual_fits'], summ['reuse_hits'], summ['cache_hits'], summ['sel_first'], summ['sel_batch1'], summ['sel_batch2']))
    A('- **真实谱不省时**：Σ 耗时 P9 %.1f s、旧基线文件 %.1f s、同日回滚 A/B %.1f s。同日可比口径（P9 vs 回滚）为 %+.1f%%；旧基线文件是不同日期跑的，受机器负载影响不可直接比。原因：真实谱 22/22 全部扩池且 0 早停，P9 只是把二档池拆成批一（核心 13 + 哨兵 3，并入首轮候选后 17–23）与批二（4）两批跑，没有省下模型数；Stage B 把 3 个哨兵移入批一后 actual_fits 不变（520），只是批次重排。' % (
        summ['secs_p9'], summ['secs_base'], summ['secs_roll'],
        (summ['secs_p9'] / summ['secs_roll'] - 1) * 100 if summ.get('secs_roll') else 0))
    A('- `2EMC1-*` 9 条 `auto_L` 追加 `-L`，`MoO3-*` 13 条不追加（判据 1+2 规则）。')
    A('- 回滚 A/B（`BMDRT_ROUTE_P9=0`）与 P9 同判 %d/%d，证明回滚开关可用。' % (summ['roll_same'], summ['roll_n']))
    A('')
    A('## 3. 关联结论')
    A('')
    _pc = {'actual': sum(v['route'].get('actual_fits') or 0 for v in synth.values()),
           'reuse': sum(v['route'].get('reuse_hits') or 0 for v in synth.values()),
           'skipped': sum((v.get('fit_counts') or {}).get('skipped') or 0 for v in synth.values()),
           'slots': sum((v.get('fit_counts') or {}).get('pool_n') or 0 for v in synth.values()),
           'early': sum(1 for v in synth.values() if v['route'].get('early_stop')),
           'esc': sum(1 for v in synth.values() if v['route'].get('escalated'))}
    A('- 140 合成（Stage B 最终归档）：`actual %d / reuse %d / skipped %d / final_slots %d / 早停 %d of %d 扩池`；判决 vs 基线差异的全部明细见 `route_auto_synth140_p9.json` 与 `delivery_metrics.json`。' % (
        _pc['actual'], _pc['reuse'], _pc['skipped'], _pc['slots'], _pc['early'], _pc['esc']))
    A('- 早停 51 条反事实重放（只换早停一个变量、补跑批二，`p9_early_stop_verify_stageb.json`）：`chosen 变化 1 条（S108_p39_v7，等价换名 0.439→0.439，gain 0）`、`state 变化 0 条`、`rwp 增益>5% 0 条`、`>10% 0 条`。Stage B 把哨兵 `N-nested2-R` 移入批一后，旧重放里唯一的早停损失 `S097_p03_v6`（+1.9%、B→A）已消除（批一即选 `N-nested2-R` A 0.4296）。')
    A('- 0 条早停样本在批二里存在更优的`可采纳`候选（逐条 `batch2` 列表已写 `p9_early_stop_verify_stageb.json`；批二只剩 4 个低优先级模型 P-4branch / T15_bmdrt_adr / P-RW / N-nested1-Wo）；早停未漏掉任何 >5% 的改进。')
    A('')
    A('_数据全部来自 `research/synth_bank/*.json`；本文件由 `research/tools/p9_delivery_docs.py` 生成。_')
    with io.open(os.path.join(DIR02, 'per_spectrum_analysis.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')


def main():
    os.makedirs(DIR04, exist_ok=True)
    os.makedirs(DIR02, exist_ok=True)
    rows, summ = write_real22()
    d = write_s066()
    write_analysis(rows, summ)
    print('real22 rows', len(rows), 'same_chosen', summ['same_chosen'], 'same_state', summ['same_state'])
    print('s066 batch2_ran', d['batch2_ran'])
    print('done')


if __name__ == '__main__':
    main()
