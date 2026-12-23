# -*- coding: utf-8 -*-
"""分析 AUTO vs AUTO_REAL shadow 评估结果，产出汇总 JSON + 表格 md。

输入：research/synth_bank/staged_d6_auto_real_shadow.json
输出：
  research/synth_bank/staged_d6_auto_real_shadow_summary.json
  research/reports/staged_d6_auto_real_shadow_tables.md
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
SRC = BANK / 'staged_d6_auto_real_shadow.json'
OUT = BANK / 'staged_d6_auto_real_shadow_summary.json'
MD = ROOT / 'research' / 'reports' / 'staged_d6_auto_real_shadow_tables.md'


def _route(rec):
    return (rec.get('auto_real') or {}).get('route') or {}


def main():
    d = json.loads(SRC.read_text(encoding='utf-8'))
    res = d['results']
    ok = {k: v for k, v in res.items() if not v.get('error')}
    errs = {k: v['error'] for k, v in res.items() if v.get('error')}
    corpora = Counter(v['corpus'] for v in ok.values())

    # --- AUTO vs AUTO_REAL 一致性 ---
    agree_ch = sum(1 for v in ok.values() if v['same_chosen'])
    agree_st = sum(1 for v in ok.values() if v['same_state'])
    d_rwps = [abs(v['delta_rwp_w']) for v in ok.values()
              if v.get('delta_rwp_w') is not None]
    max_drwp = max(d_rwps) if d_rwps else None
    diff_rows = [(k, v['corpus'], (v['auto'] or {}).get('chosen'),
                  (v['auto'] or {}).get('state'),
                  (v['auto_real'] or {}).get('chosen'),
                  (v['auto_real'] or {}).get('state'), v.get('delta_rwp_w'))
                 for k, v in ok.items()
                 if not v['same_chosen'] or not v['same_state']
                 or (v.get('delta_rwp_w') not in (None, 0))]

    # --- 搜索边界 ---
    bnd = Counter()
    unrun_tot = skipped_tot = 0
    pool_sizes = []
    incomplete = []
    for k, v in ok.items():
        rt = _route(v)
        sb = rt.get('search_boundary') or {}
        bnd[(sb.get('search_scope'), bool(sb.get('search_complete')))] += 1
        un = sb.get('unrun_models') or []
        sk = sb.get('skipped_models') or []
        unrun_tot += len(un)
        skipped_tot += len(sk)
        if un or not sb.get('search_complete'):
            incomplete.append((k, un, sk))
        pool_sizes.append(len(sb.get('pool_models') or []))
        # 集合自洽
        ex, sks, unn = (set(sb.get('executed_models') or []),
                        set(sk), set(un))
        pl = set(sb.get('pool_models') or [])
        assert not (ex & sks) and not (ex & unn) and not (sks & unn), k
        assert ex | sks | unn == pl, k
    bnd_stats = dict(
        n_complete=sum(1 for v in ok.values()
                       if (_route(v).get('search_boundary') or {}).get('search_complete')),
        n_incomplete=len(incomplete),
        unrun_total=unrun_tot, skipped_total=skipped_tot,
        pool_min=(min(pool_sizes) if pool_sizes else None),
        pool_max=(max(pool_sizes) if pool_sizes else None),
        pool_mean=(round(sum(pool_sizes) / len(pool_sizes), 2) if pool_sizes else None),
        early_stop_true=sum(1 for v in ok.values()
                             if _route(v).get('early_stop')),
    )

    # --- 证据层 ---
    ev_stats = dict(
        frac_best_class=Counter(), acf_class=Counter(),
        conflict=0, conflict_reasons=Counter(),
        flags=Counter(), near_tie=0, extra_conflict=0,
        chosen_frac=Counter(), chosen_acf=Counter(),
        adm_sizes=[],
    )
    ev_rows = []
    for k, v in sorted(ok.items()):
        rt = _route(v)
        ev = rt.get('evidence') or {}
        ch = ev.get('chosen') or {}
        ev_stats['frac_best_class'][ch.get('frac_best_class')] += 1
        ev_stats['acf_class'][ch.get('acf_class')] += 1
        ev_stats['chosen_frac'][ch.get('frac_best_class')] += 1
        ev_stats['chosen_acf'][ch.get('acf_class')] += 1
        if ev.get('evidence_conflict'):
            ev_stats['conflict'] += 1
        for r in (ev.get('conflict_reasons') or []):
            ev_stats['conflict_reasons'][r] += 1
        if ev.get('extra_structure_evidence_conflict'):
            ev_stats['extra_conflict'] += 1
        if ev.get('near_tie_rivals'):
            ev_stats['near_tie'] += 1
        for fl in (ch.get('evidence_flags') or []):
            ev_stats['flags'][fl] += 1
        ev_stats['adm_sizes'].append(len(ev.get('candidates') or {}))
        # data quality
        dq = rt.get('data_quality') or {}
        kk = dq.get('kk') or {}
        win = dq.get('window') or {}
        drt = dq.get('drt') or {}
        fl = rt.get('flags') or {}
        ev_rows.append(dict(
            tag=k, corpus=v['corpus'], chosen=(v['auto_real'] or {}).get('chosen'),
            state=(v['auto_real'] or {}).get('state'),
            rwp=(v['auto_real'] or {}).get('rwp_w_chosen'),
            frac=ch.get('frac_best'), frac_class=ch.get('frac_best_class'),
            acf=ch.get('acf'), acf_class=ch.get('acf_class'),
            bmr=ch.get('bmr_loc'), flags=ch.get('evidence_flags') or [],
            conflict=bool(ev.get('evidence_conflict')),
            reasons=ev.get('conflict_reasons') or [],
            rivals=ev.get('near_tie_rivals') or [],
            adm=ev.get('complexity_admission') or {},
            kk=(kk.get('status'), kk.get('mu'), kk.get('phase_sys')),
            window_open=bool(win.get('window_open')),
            drt_loss=bool(drt.get('drt_window_loss')),
            drt_out=drt.get('outside_rp_frac'),
            drt_nsup=drt.get('n_supported'),
            shadow=v.get('shadow_from_route') or {},
        ))

    # --- DQ 分布 ---
    dq_stats = dict(
        kk=Counter(), phase_sys=0, mu_low=0, window_open=0,
        drt_loss=0, drt_out_ge_30=0, drt_out_ge_50=0, nsup0=0,
        peak_at_min=0, flags=Counter(),
    )
    for k, v in ok.items():
        rt = _route(v)
        dq = rt.get('data_quality') or {}
        kk = dq.get('kk') or {}
        win = dq.get('window') or {}
        drt = dq.get('drt') or {}
        fl = rt.get('flags') or {}
        dq_stats['kk'][kk.get('status')] += 1
        if kk.get('phase_sys'):
            dq_stats['phase_sys'] += 1
        if kk.get('mu') is not None and kk['mu'] < 0.1:
            dq_stats['mu_low'] += 1
        if win.get('window_open'):
            dq_stats['window_open'] += 1
        if drt.get('drt_window_loss'):
            dq_stats['drt_loss'] += 1
        o = drt.get('outside_rp_frac')
        if o is not None and o >= 0.30:
            dq_stats['drt_out_ge_30'] += 1
        if o is not None and o >= 0.50:
            dq_stats['drt_out_ge_50'] += 1
        if drt.get('n_supported') == 0:
            dq_stats['nsup0'] += 1
        if win.get('f_peak_at_min'):
            dq_stats['peak_at_min'] += 1
        for key in ('kk_warn', 'kk_fail', 'phase_systematic', 'kk_mu_low',
                    'window_open', 'drt_window_loss', 'multi_start_unstable',
                    'residual_structured', 'evidence_conflict'):
            if fl.get(key):
                dq_stats['flags'][key] += 1

    # --- QSER-W shadow ---
    sh_rows = []
    sh_stats = dict(n_with_shadow=0, would_change_chosen=[], would_change_state=[],
                    n_admissible=0, n_fitted=0, models=Counter())
    for k, v in sorted(ok.items()):
        rt = _route(v)
        sh = rt.get('shadow') or {}
        if not sh.get('fitted'):
            continue
        sh_stats['n_with_shadow'] += 1
        sh_stats['n_fitted'] += len(sh.get('fitted') or [])
        for fr in (sh.get('fitted') or []):
            sh_stats['models'][fr.get('model')] += 1
            if fr.get('admissible'):
                sh_stats['n_admissible'] += 1
        if sh.get('would_change_chosen'):
            sh_stats['would_change_chosen'].append(
                (k, v['corpus'], sh.get('main_chosen'), sh.get('main_state'),
                 sh.get('shadow_chosen'), sh.get('shadow_state'),
                 sh.get('main_rwp_w'), sh.get('shadow_rwp_w'),
                 sh.get('shadow_admissible')))
        if sh.get('would_change_state'):
            sh_stats['would_change_state'].append(
                (k, sh.get('main_state'), sh.get('shadow_state'),
                 sh.get('main_chosen'), sh.get('shadow_chosen')))
        sh_rows.append(dict(
            tag=k, corpus=v['corpus'],
            main_chosen=sh.get('main_chosen'), main_state=sh.get('main_state'),
            main_rwp=sh.get('main_rwp_w'),
            shadow_chosen=sh.get('shadow_chosen'), shadow_state=sh.get('shadow_state'),
            shadow_rwp=sh.get('shadow_rwp_w'),
            would_change_chosen=bool(sh.get('would_change_chosen')),
            would_change_state=bool(sh.get('would_change_state')),
            fitted=sh.get('fitted') or [],
            admissible=sh.get('shadow_admissible') or [],
        ))

    # --- 耗时 ---
    def _med(xs):
        xs = sorted(xs)
        return xs[len(xs) // 2] if xs else None
    ta = [v['auto_secs'] for v in ok.values() if v.get('auto_secs')]
    tr = [v['auto_real_secs'] for v in ok.values() if v.get('auto_real_secs')]
    comp_fit = [_route(v).get('fit_secs') for v in ok.values()
                if _route(v).get('fit_secs') is not None]
    comp_dq = [_route(v).get('data_quality_secs') for v in ok.values()
               if _route(v).get('data_quality_secs') is not None]
    comp_sh = [_route(v).get('shadow_secs') for v in ok.values()
               if _route(v).get('shadow_secs') is not None]
    timing = dict(
        auto_mean=round(sum(ta) / len(ta), 2) if ta else None,
        auto_real_mean=round(sum(tr) / len(tr), 2) if tr else None,
        auto_median=_med(ta), auto_real_median=_med(tr),
        ratio=(round((sum(tr) / len(tr)) / (sum(ta) / len(ta)), 2)
               if ta and tr else None),
        fit_secs_mean=round(sum(comp_fit) / len(comp_fit), 2) if comp_fit else None,
        dq_secs_mean=round(sum(comp_dq) / len(comp_dq), 2) if comp_dq else None,
        shadow_secs_mean=round(sum(comp_sh) / len(comp_sh), 2) if comp_sh else None,
    )

    summary = dict(
        meta=dict(source=str(SRC), total=len(res), ok=len(ok),
                  errors=len(errs), corpora=dict(corpora)),
        agreement=dict(same_chosen=agree_ch, same_state=agree_st,
                       n=len(ok), max_abs_delta_rwp=max_drwp,
                       diff_rows=diff_rows),
        search_boundary=bnd_stats, incomplete=incomplete,
        evidence=dict(n=len(ok),
                      frac_best_class=dict(ev_stats['frac_best_class']),
                      acf_class=dict(ev_stats['acf_class']),
                      conflict=ev_stats['conflict'],
                      conflict_reasons=dict(ev_stats['conflict_reasons']),
                      flags=dict(ev_stats['flags']),
                      extra_conflict=ev_stats['extra_conflict'],
                      near_tie=ev_stats['near_tie'],
                      adm_size_min=(min(ev_stats['adm_sizes']) if ev_stats['adm_sizes'] else None),
                      adm_size_max=(max(ev_stats['adm_sizes']) if ev_stats['adm_sizes'] else None),
                      adm_size_mean=(round(sum(ev_stats['adm_sizes']) / len(ev_stats['adm_sizes']), 2)
                                     if ev_stats['adm_sizes'] else None)),
        data_quality=dict(
            kk=dict(dq_stats['kk']), phase_sys=dq_stats['phase_sys'],
            mu_low=dq_stats['mu_low'], window_open=dq_stats['window_open'],
            drt_loss=dq_stats['drt_loss'], drt_out_ge_30=dq_stats['drt_out_ge_30'],
            drt_out_ge_50=dq_stats['drt_out_ge_50'], nsup0=dq_stats['nsup0'],
            peak_at_min=dq_stats['peak_at_min'], flags=dict(dq_stats['flags'])),
        shadow=dict(
            n_with_shadow=sh_stats['n_with_shadow'],
            n_fitted=sh_stats['n_fitted'],
            n_admissible=sh_stats['n_admissible'],
            models=dict(sh_stats['models']),
            n_would_change_chosen=len(sh_stats['would_change_chosen']),
            n_would_change_state=len(sh_stats['would_change_state']),
            would_change_chosen=sh_stats['would_change_chosen'],
            would_change_state=sh_stats['would_change_state']),
        timing=timing,
        rows=ev_rows,
        shadow_rows=sh_rows,
    )
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                   encoding='utf-8')

    # ---------------- markdown tables ----------------
    lines = []
    A = lines.append
    A('# Stage D6 AUTO_REAL shadow 评估明细表\n')
    A('- 语料：real22+MoO3-OER-0.7V（23）+ 新 real_eis 子集（22）= %d 条；错误 %d\n'
      % (len(ok), len(errs)))
    A('## 1. AUTO vs AUTO_REAL 一致性\n')
    A('| 项目 | 值 |\n|---|---|')
    A('| chosen 相同 | %d/%d |' % (agree_ch, len(ok)))
    A('| state 相同 | %d/%d |' % (agree_st, len(ok)))
    A('| max abs Δrwp_w | %s |' % max_drwp)
    A('')
    if diff_rows:
        A('差异行：\n')
        A('| tag | corpus | AUTO chosen/state | AUTO_REAL chosen/state | Δrwp |')
        A('|---|---|---|---|---|')
        for r in diff_rows:
            A('| %s | %s | %s/%s | %s/%s | %s |' % r)
        A('')
    else:
        A('（无差异：AUTO 与 AUTO_REAL 的 chosen/state/rwp_w 逐条一致。）\n')
    A('## 2. 搜索边界与耗时\n')
    A('| 项目 | 值 |\n|---|---|')
    for k, v in [('search_complete True', bnd_stats['n_complete']),
                 ('incomplete', bnd_stats['n_incomplete']),
                 ('unrun 合计', bnd_stats['unrun_total']),
                 ('skipped 合计', bnd_stats['skipped_total']),
                 ('pool size min/max/mean', '%s/%s/%s' % (bnd_stats['pool_min'], bnd_stats['pool_max'], bnd_stats['pool_mean'])),
                 ('early_stop True', bnd_stats['early_stop_true']),
                 ('AUTO 平均秒', timing['auto_mean']), ('AUTO 中位秒', timing['auto_median']),
                 ('AUTO_REAL 平均秒', timing['auto_real_mean']), ('AUTO_REAL 中位秒', timing['auto_real_median']),
                 ('耗时比 (REAL/AUTO)', timing['ratio']),
                 ('其中 fit 平均秒', timing['fit_secs_mean']),
                 ('其中 dq 平均秒', timing['dq_secs_mean']),
                 ('其中 shadow 平均秒', timing['shadow_secs_mean'])]:
        A('| %s | %s |' % (k, v))
    A('')
    A('## 3. 证据层（chosen）\n')
    A('| 指标 | 分布 |\n|---|---|')
    A('| frac_best_class | %s |' % summary['evidence']['frac_best_class'])
    A('| acf_class | %s |' % summary['evidence']['acf_class'])
    A('| evidence_conflict | %d/%d |' % (summary['evidence']['conflict'], len(ok)))
    A('| conflict_reasons | %s |' % summary['evidence']['conflict_reasons'])
    A('| extra_structure_evidence_conflict | %d |' % summary['evidence']['extra_conflict'])
    A('| near_tie_rivals 非空 | %d |' % summary['evidence']['near_tie'])
    A('| 可采纳候选数 min/max/mean | %s/%s/%s |' % (
        summary['evidence']['adm_size_min'], summary['evidence']['adm_size_max'],
        summary['evidence']['adm_size_mean']))
    A('')
    A('## 4. 数据质量前置（KK / 窗口 / DRT）\n')
    A('| 指标 | 计数 |\n|---|---|')
    dqs = summary['data_quality']
    A('| KK status | %s |' % dqs['kk'])
    A('| phase_sys | %d |' % dqs['phase_sys'])
    A('| mu<0.1 | %d |' % dqs['mu_low'])
    A('| window_open (peak@fmin) | %d |' % dqs['window_open'])
    A('| drt_window_loss (outside≥0.30) | %d |' % dqs['drt_loss'])
    A('| DRT outside≥0.50 | %d |' % dqs['drt_out_ge_50'])
    A('| DRT n_supported=0 | %d |' % dqs['nsup0'])
    A('| flags 计数 | %s |' % dqs['flags'])
    A('')
    A('## 5. QSER-W shadow（不接管 chosen）\n')
    shs = summary['shadow']
    A('- 有 shadow 的谱：%d，拟合条数：%d，其中可采纳 %d' % (
        shs['n_with_shadow'], shs['n_fitted'], shs['n_admissible']))
    A('- 会改选 chosen：%d 条；会改状态：%d 条\n' % (
        shs['n_would_change_chosen'], shs['n_would_change_state']))
    if shs['would_change_chosen']:
        A('| tag | corpus | 主 chosen/state/rwp | shadow chosen/state/rwp |')
        A('|---|---|---|---|')
        for r in shs['would_change_chosen']:
            A('| %s | %s | %s / %s / %s | %s / %s / %s |' % (
                r[0], r[1], r[2], r[3], r[6], r[4], r[5], r[7]))
        A('')
    if shs['would_change_state']:
        A('改状态：\n')
        for r in shs['would_change_state']:
            A('- %s: %s → %s（%s → %s）' % r)
        A('')
    A('### 逐条表\n')
    A('| tag | corpus | chosen | state | rwp | fb | fb_class | acf | acf_class | flags | conflict | kk | win_open | drt_out | drt_nsup |')
    A('|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|')
    for r in ev_rows:
        A('| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |' % (
            r['tag'], r['corpus'], r['chosen'], r['state'], r['rwp'],
            r['frac'], r['frac_class'], r['acf'], r['acf_class'],
            ','.join(r['flags']) or '-', ','.join(r['reasons']) or '-',
            r['kk'][0], 'Y' if r['window_open'] else '-',
            r['drt_out'], r['drt_nsup']))
    A('')
    MD.write_text('\n'.join(lines), encoding='utf-8')
    print('wrote', OUT)
    print('wrote', MD)
    print('n', len(ok), 'errors', len(errs), 'agree chosen', agree_ch,
          'state', agree_st, 'max|drwp|', max_drwp)
    print('evidence', json.dumps({k: v for k, v in summary['evidence'].items()}, ensure_ascii=False)[:600])
    print('shadow would_change_chosen', shs['n_would_change_chosen'],
          'would_change_state', shs['n_would_change_state'])
    print('timing', timing)


if __name__ == '__main__':
    main()
