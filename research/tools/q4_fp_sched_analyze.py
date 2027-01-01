# -*- coding: utf-8 -*-
"""Q4 基准汇总分析（纯离线，不重拟合）：读取 q4_fp_sched_bench.json → q4_fp_sched_summary.json。"""
from __future__ import annotations

import json
import statistics
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
           str(ROOT / 'research' / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

BANK = ROOT / 'research' / 'synth_bank'


def _num(xs):
    return [float(x) for x in xs if isinstance(x, (int, float))]


def mean(xs, nd=3):
    xs = _num(xs)
    return round(sum(xs) / len(xs), nd) if xs else None


def med(xs, nd=3):
    xs = _num(xs)
    return round(statistics.median(xs), nd) if xs else None


def main():
    import model_registry as mr
    import fit_route as fr
    import synth140_hit_metrics as sm
    import sched_eval as se

    d = json.loads((BANK / 'q4_fp_sched_bench.json').read_text(encoding='utf-8'))
    U0 = set(mr.universe())
    summary = {'universe_n': len(U0)}

    # ---------- REAL 42 ----------
    real = d['real']
    cached_eval = {ds: json.loads((BANK / f'sched_eval_{ds}.json').read_text(encoding='utf-8'))['results']
                   for ds in ('moo3', 'real22', 'stress')}
    groups = {g: [r for r in real.values() if r['ds'] == g]
              for g in ('moo3', 'real22', 'stress')}
    groups['all42'] = list(real.values())
    rtab = {}
    for g, rows in groups.items():
        P = [r['P_unc_ref'] for r in rows]
        S = [r['S_unc_ref'] for r in rows]
        SO = [r['sched_order'] for r in rows]
        mso = [r['metrics_so'] for r in rows]
        ms = [r['metrics_s_p40unc'] for r in rows]
        rtab[g] = dict(
            n=len(rows),
            wall_mean=dict(P=mean(x['wall_s'] for x in P), S=mean(x['wall_s'] for x in S),
                           SO=mean(x['wall_s'] for x in SO)),
            wall_ratio_SO_over_S=round(mean(x['wall_s'] for x in SO) / mean(x['wall_s'] for x in S), 3),
            wall_ratio_S_over_P=round(mean(x['wall_s'] for x in S) / mean(x['wall_s'] for x in P), 3),
            wall_ratio_SO_over_P=round(mean(x['wall_s'] for x in SO) / mean(x['wall_s'] for x in P), 3),
            l0_wall_mean=dict(S_p40=mean(x.get('l0_elapsed_s') for x in S),
                              SO=mean(x.get('l0_elapsed_s') for x in SO)),
            l1_wall_mean=dict(S_p40=mean(x.get('l1_elapsed_s') for x in S),
                              SO=mean(x.get('l1_elapsed_s') for x in SO)),
            l1_pool_n_mean=dict(S_p40=mean(len(s.get('l1_pool') or []) for s in S),
                                SO=mean(len(so.get('l1_pool') or []) for so in SO)),
            l1_pool_set_diff=dict(
                S_only_mean=mean(len(set(s.get('l1_pool') or []) - set(so.get('l1_pool') or [])) for s, so in zip(S, SO)),
                SO_only_mean=mean(len(set(so.get('l1_pool') or []) - set(s.get('l1_pool') or [])) for s, so in zip(S, SO))),
            silent_total=dict(S_p40=sum(int(m.get('silent_miss') or 0) for m in ms),
                              SO=sum(int(m.get('silent_miss') or 0) for m in mso)),
            recall=dict(S_p40=[sum(1 for m in ms if m.get('admissible_recall')),
                               sum(1 for m in ms if m.get('admissible_recall') is not None)],
                        SO=[sum(1 for m in mso if m.get('admissible_recall')),
                            sum(1 for m in mso if m.get('admissible_recall') is not None)]),
            regret_max=dict(S_p40=max([m.get('regret_bic') for m in ms if m.get('regret_bic') is not None] or [None]),
                            SO=max([m.get('regret_bic') for m in mso if m.get('regret_bic') is not None] or [None])),
            states=dict(P=dict(Counter(x['state'] for x in P)),
                        S_cur=dict(Counter(r['state_sched_current'] for r in rows)),
                        SO=dict(Counter(x['state'] for x in SO))),
            chosen_agree=dict(P_vs_S=sum(1 for a, b in zip(P, S) if a['chosen'] == b['chosen']),
                              P_vs_SO=sum(1 for a, b in zip(P, SO) if a['chosen'] == b['chosen']),
                              S_vs_SO=sum(1 for a, b in zip(S, SO) if a['chosen'] == b['chosen'])),
            l0_trunc_SO=sum(1 for so in SO if so.get('truncated')),
            l0_cov_eval_n_SO=mean(so.get('cov_evaluated_n') for so in SO),
        )
    summary['real42'] = rtab

    # P4O P/S vs current cached S chosen 一致性核对
    p40_s_vs_cur_s = sum(1 for k, r in real.items()
                         if r['S_unc_ref']['chosen'] == r['chosen_sched_current'])

    # ---------- SYNTH 47 ----------
    truth = sm.load_truth()
    oracle = sm.load_oracle()
    _cls, tm = sm.load_equiv_audit()
    synth = d['synth']
    clean_ids = sorted(sid for sid, runs in synth.items() if not runs['P']['escalated'])
    esc_ids = sorted(sid for sid, runs in synth.items() if runs['P']['escalated'])
    summary['synth47'] = {}
    for subset_name, ids in (('clean_noesc', clean_ids), ('escalated', esc_ids), ('all47', sorted(synth))):
        row = {}
        for pth in ('P', 'S', 'SO'):
            sub = [synth[i][pth] for i in ids]
            n_strict = n_named = n_ot = n_otv = n_otv_d = 0
            for sid in ids:
                x = synth[sid][pth]
                ch = x['chosen']
                t = truth[sid]
                o = oracle.get(sid) or {}
                if ch in sm.EQUIV[t['circuit']]:
                    n_strict += 1
                matches = tm.get(t['circuit']) or sorted(sm.EQUIV[t['circuit']])
                if ch is not None and matches and ch == matches[0]:
                    n_named += 1
                orc = o.get('rwp_w')
                if orc is not None and x.get('rwp_w') is not None and x['rwp_w'] <= max(1.1 * orc, orc + 0.1):
                    n_ot += 1
                    if o.get('valid'):
                        n_otv += 1
                if o.get('valid'):
                    n_otv_d += 1
            row[pth] = dict(
                wall_mean=mean(x['wall_s'] for x in sub), wall_med=med(x['wall_s'] for x in sub),
                l0_wall_mean=mean(x.get('l0_elapsed_s') for x in sub),
                l1_wall_mean=mean(x.get('l1_elapsed_s') for x in sub),
                l1_pool_mean=mean(len(x.get('l1_pool') or []) for x in sub),
                declared_n_mean=mean(x.get('cov_declared_n') for x in sub),
                evaluated_n_mean=mean(x.get('cov_evaluated_n') for x in sub),
                fits_total_mean=mean(x.get('n_fits_total') for x in sub),
                states=dict(Counter(x['state'] for x in sub)),
                strict=f'{n_strict}/{len(ids)}', named=f'{n_named}/{len(ids)}',
                oracle_tol=f'{n_ot}/{len(ids)}', oracle_tol_valid=f'{n_otv}/{n_otv_d}',
            )
        summary['synth47'][subset_name] = dict(n=len(ids), rows=row)
    summary['synth47']['l0_cov'] = dict(
        S_cov_evaluated_mean=mean(synth[i]['S']['cov_evaluated_n'] for i in synth),
        SO_cov_evaluated_mean=mean(synth[i]['SO']['cov_evaluated_n'] for i in synth),
        S_not_eval_mean=mean(synth[i]['S']['cov_not_evaluated_n'] for i in synth),
        SO_not_eval_mean=mean(synth[i]['SO']['cov_not_evaluated_n'] for i in synth),
        S_trunc=sum(1 for i in synth if synth[i]['S']['truncated']),
        SO_trunc=sum(1 for i in synth if synth[i]['SO']['truncated']),
        universe_n=76,
    )
    s_so_diffs = []
    for sid, runs in sorted(synth.items()):
        s, so = runs['S'], runs['SO']
        if s['chosen'] != so['chosen']:
            t = truth[sid]
            c = sm.EQUIV[t['circuit']]
            o = oracle.get(sid) or {}
            orc = o.get('rwp_w')
            ok_tol = lambda x: (orc is not None and x.get('rwp_w') is not None
                                and x['rwp_w'] <= max(1.1 * orc, orc + 0.1))
            s_so_diffs.append(dict(
                sid=sid, circuit=t['circuit'], S_chosen=s['chosen'], SO_chosen=so['chosen'],
                S_bic=s['bic'], SO_bic=so['bic'], S_state=s['state'], SO_state=so['state'],
                S_strict=s['chosen'] in c, SO_strict=so['chosen'] in c,
                S_ot=ok_tol(s), SO_ot=ok_tol(so),
                S_l1_only_in_S=sorted(set(s['l1_pool']) - set(so['l1_pool'])),
                S_l1_only_in_SO=sorted(set(so['l1_pool']) - set(s['l1_pool']))))
    summary['synth47']['S_vs_SO_chosen_diffs'] = s_so_diffs

    # ---------- FULL SEARCH subset ----------
    full = d['full_search']
    synth_rows = [json.loads(ln) for ln in (BANK / 'synth_140_20261220.jsonl').read_text(encoding='utf-8').splitlines() if ln.strip()]
    real_map = {f'{ds}:{tag}': se.load_dataset(ds)[tag]
                for ds in ('moo3', 'real22', 'stress') for tag in se.load_dataset(ds)}
    synth_map = {r['id']: (r['f'], r['zre'], r['zim']) for r in synth_rows}

    f_agree = {'P': 0, 'S': 0, 'SO': 0}
    f_rows = []
    for key, f in sorted(full.items()):
        if key.startswith('synth:'):
            sid = key.split(':', 1)[1]
            runs = synth[sid]
            P = dict(runs['P'])
            S = runs['S']
            SO = runs['SO']
            f_hz, zre, zim = synth_map[sid]
        else:
            rec = real[key]
            P = dict(rec['P_unc_ref'])
            # 挂上当前缓存 prod 的逐模型 models（P41 已验证 chosen/BIC 与 P_unc_ref 一致）
            tag = key.split(':', 1)[1]
            pcur = (cached_eval[rec['ds']][tag].get('prod') or {})
            P['models'] = pcur.get('models') or {}
            P['full_declared_cov'] = pcur.get('search_scope')
            S = rec['S_unc_ref']
            SO = rec['sched_order']
            f_hz, zre, zim = real_map[key]
        f_ch = f['chosen']
        f_agree['P'] += int(P['chosen'] == f_ch)
        f_agree['S'] += int(S['chosen'] == f_ch)
        f_agree['SO'] += int(SO['chosen'] == f_ch)

        z = np.asarray(zre, float) + 1j * np.asarray(zim, float)
        ff = np.asarray(f_hz, float)
        o = np.argsort(ff)
        ff, z = ff[o], z[o]
        s_first, _, flags, ft = fr.route_models(ff, z)
        b = fr.escalation_batches(list(s_first), ft=ft)
        decl = list(b[0] if isinstance(b, tuple) else b)

        def attribute(base, is_prod=False):
            bch = base['chosen']
            if bch == f_ch:
                return ('same', '与 FULL 一致', {})
            info = dict(
                base_ch=bch, F_ch=f_ch, F_ch_bic_in_F=f.get('bic'),
                F_ch_bic_in_base=(base.get('models') or {}).get(f_ch, {}).get('bic'),
                base_ch_bic_in_base=base.get('bic'),
                base_ch_bic_in_F=(f.get('models') or {}).get(bch, {}).get('bic') if bch else None,
                base_wall=base.get('wall_s'), F_wall=f.get('wall_s'))
            if is_prod and f_ch not in decl:
                return ('outside_declared_pool',
                        f"{f_ch} 不在 AUTO 声明池（{len(decl)} 个）内，指纹短名单/二档从未声明；F BIC={f.get('bic')} vs P BIC={P.get('bic')}",
                        info)
            fb = (base.get('models') or {}).get(f_ch)
            if fb is None:
                if is_prod:
                    return ('not_run_early_stop_in_base',
                            f"{f_ch} 在声明池内但 P 早停未拟合到（P 实拟合 {base.get('n_fits_total') or base.get('n_fits')} 个模型）；P 所选 {bch} 的 BIC={base.get('bic')} vs F 所选 {f_ch} 的 BIC={f.get('bic')}（P 所选在 F 中 BIC={info['base_ch_bic_in_F']}）",
                            info)
                return ('not_promoted_to_L1_in_base',
                        f"{f_ch} 未晋级进 base 的 L1 池（base L1 池 {len(base.get('l1_pool') or [])} 个；L0 已覆盖 76 个）",
                        info)
            if fb.get('skipped'):
                return ('c4_skipped_in_base',
                        f"{f_ch} 在 base 被剪枝跳过：{'; '.join(fb.get('hard') or [])[:90]}",
                        info)
            if fb.get('bic') is None:
                return ('fit_failed_in_base', f"{f_ch} 在 base 拟合无有效 BIC", info)
            if is_prod and not fb.get('passed', True):
                return ('hard_gated_in_base',
                        f"{f_ch} 在 base 未过硬门（passed=False），F 中状态 {f.get('state')}",
                        info)
            if fb.get('hard'):
                return ('hard_gated_in_base',
                        f"{f_ch} 在 base 触硬门：{fb['hard'][0]}",
                        info)
            p_f_bic = fb.get('bic')
            if is_prod and info['base_ch_bic_in_F'] is None and p_f_bic is not None and base.get('bic') is not None and p_f_bic > base['bic']:
                return ('base_ch_not_in_F_L1',
                        f"{bch} 在 P 内 BIC={base.get('bic')} 优于 {f_ch} 的 base BIC={p_f_bic}；但 {bch} 未晋级进 FULL 的 L1 池（FULL 的 L1 无 cap 非 76 全拟合），故 F 取 {f_ch}（F BIC={f.get('bic')}）",
                        info)
            if p_f_bic is not None and base.get('bic') is not None:
                d_bic = round(float(p_f_bic) - float(base['bic']), 2)
                info['f_minus_base_bic_in_base'] = d_bic
                if abs(d_bic) < 6.0:
                    return ('near_tie_parsimony',
                            f"base 中 {f_ch} 与 {bch} ΔBIC={d_bic:+.2f}（|ΔBIC|<6 近优带），base 取 {bch}；F 中 {f_ch} vs {bch} 的 ΔBIC={round((f.get('bic') or 0) - (info['base_ch_bic_in_F'] or 0), 2)}",
                            info)
                return ('basin_or_l1_diff',
                        f"base 内 {f_ch} BIC={p_f_bic}（比 {bch} 差 {d_bic:+.2f}）未当选；F 中 {f_ch} BIC={f.get('bic')}（F 的 {bch} BIC={info['base_ch_bic_in_F']}）",
                        info)
            return ('other', f"{f_ch} 状态待查", info)

        codeP, txtP, infoP = attribute(P, is_prod=True)
        codeSO, txtSO, infoSO = attribute(SO, is_prod=False)
        f_rows.append(dict(
            key=key, F_chosen=f_ch, F_state=f['state'], F_bic=f['bic'],
            F_wall=f.get('wall_s'), F_status=f.get('search_stages_status'),
            P_chosen=P['chosen'], P_state=P['state'], P_bic=P.get('bic'), P_wall=P.get('wall_s'),
            SO_chosen=SO['chosen'], SO_state=SO['state'], SO_bic=SO.get('bic'), SO_wall=SO.get('wall_s'),
            prod_decl_n=len(decl), first_n=len(s_first),
            P_vs_F=dict(code=codeP, text=txtP, info=infoP),
            SO_vs_F=dict(code=codeSO, text=txtSO, info=infoSO)))

    summary['full_search'] = dict(
        n=len(full), agree_with_P_S_SO=f_agree,
        p40_uncached_s_vs_current_cached_s_chosen_agree=p40_s_vs_cur_s,
        mean_wall_F=mean(x['F_wall'] for x in f_rows),
        mean_wall_P_on_subset=mean(x['P_wall'] for x in f_rows),
        mean_wall_SO_on_subset=mean(x['SO_wall'] for x in f_rows),
        all_status_complete=all(x['F_status'] == 'complete' for x in f_rows),
        rows=f_rows)

    (BANK / 'q4_fp_sched_summary.json').write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')

    # ---- 打印便于写报告 ----
    print('=== REAL42 ===')
    for g, v in rtab.items():
        print(g, json.dumps({k: v[k] for k in ('n', 'wall_mean', 'wall_ratio_S_over_P', 'wall_ratio_SO_over_P', 'wall_ratio_SO_over_S', 'l0_wall_mean', 'l1_wall_mean', 'l1_pool_n_mean', 'silent_total', 'recall', 'regret_max', 'chosen_agree', 'l0_cov_eval_n_SO')}, ensure_ascii=False))
    print('P40 uncached S chosen == current cached S chosen:', p40_s_vs_cur_s, '/42')
    print('\n=== SYNTH47 ===')
    for k, blk in summary['synth47'].items():
        if isinstance(blk, dict) and 'rows' in blk:
            print(k, 'n=', blk['n'], json.dumps(blk['rows'], ensure_ascii=False))
    print('synth L0 coverage:', summary['synth47']['l0_cov'])
    print('synth S vs SO chosen diffs n=', len(s_so_diffs))
    for x in s_so_diffs:
        print('  ', x['sid'], x['circuit'], 'S=', x['S_chosen'], x['S_strict'], x['S_ot'], 'SO=', x['SO_chosen'], x['SO_strict'], x['SO_ot'])
    print('\n=== FULL SEARCH ===')
    print('agree with F:', f_agree, 'of', len(full), 'mean wall F/P/SO:',
          summary['full_search']['mean_wall_F'], summary['full_search']['mean_wall_P_on_subset'], summary['full_search']['mean_wall_SO_on_subset'])
    for x in f_rows:
        print(f"  {x['key']}: P={x['P_chosen']} S? SO={x['SO_chosen']} F={x['F_chosen']} | P_F[{x['P_vs_F']['code']}]: {x['P_vs_F']['text']}")
        if x['SO_vs_F']['code'] != 'same':
            print(f"      SO_F[{x['SO_vs_F']['code']}]: {x['SO_vs_F']['text']}")


if __name__ == '__main__':
    main()
