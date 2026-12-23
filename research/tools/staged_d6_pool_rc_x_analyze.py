# -*- coding: utf-8 -*-
"""分析 staged_d6_pool_rc_x_eval.json：RC 剔除 / 弧内扩散 X 加入评估。

只读：读取拟合评估 JSON 与 D5 shadow 基线，输出 summary JSON + 表格 markdown。
"""
from __future__ import annotations

import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BANK = ROOT / 'research' / 'synth_bank'
EVAL = BANK / 'staged_d6_pool_rc_x_eval.json'
D5 = BANK / 'staged_d5_complexity_shadow.json'
SUMMARY = BANK / 'staged_d6_pool_rc_x_summary.json'
TABLES = ROOT / 'research' / 'reports' / 'staged_d6_pool_rc_x_tables.md'
sys.path[:0] = [str(ROOT / 'app' / 'panel'), str(ROOT / 'app')]

RC_MODELS = ('V-K1-RC', 'V-K2-RC')


def _num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _gate_hard(rec, m):
    g = (rec.get('dec', {}).get('gates') or {}).get(m) or {}
    return list(g.get('hard') or [])


def _gate_warn(rec, m):
    g = (rec.get('dec', {}).get('gates') or {}).get(m) or {}
    return list(g.get('warn') or [])


def _fit_rec(rec, m):
    return (rec.get('fits') or {}).get(m) or {}


def _ident(fit, gate):
    import fit_complexity as fcx
    return fcx._identifiability(fit, gate)


def _fits_for_adm(rec, keys=None):
    out = {}
    for m, v in (rec.get('fits') or {}).items():
        if keys is not None and m not in keys:
            continue
        if v.get('bic') is None:
            continue
        out[m] = {
            'bic': v.get('bic'), 'rwp_w': v.get('rwp_w'),
            'rel_se': v.get('rel_se') or {}, 'q_bound': v.get('q_bound'),
            'ci_outside': v.get('ci_outside') or [],
        }
    return out


def main():
    ev = json.loads(EVAL.read_text(encoding='utf-8'))['results']
    tags = sorted({k.split('|', 1)[1] for k in ev})
    recs = defaultdict(dict)
    for k, v in ev.items():
        exp, tag = k.split('|', 1)
        recs[exp][tag] = v

    # ---- 基线核对：auto vs D5 archive ----
    d5 = json.loads(D5.read_text(encoding='utf-8'))['results']
    base = {}
    for tag in tags:
        a = recs['auto'].get(tag)
        if not a or a.get('error'):
            base[tag] = {'error': (a or {}).get('error', 'missing')}
            continue
        # D5 key
        d5r = d5.get(f'real22|{tag}') or d5.get(f'moo3_14|{tag}')
        base[tag] = dict(
            chosen=a.get('chosen'), state=a.get('state'),
            rwp=_num(a.get('dec', {}).get('rwp_w_chosen')),
            bic=_num(a.get('dec', {}).get('bic_chosen')),
            secs=a.get('secs'), n_fits=a.get('n_fits'),
            n_models=a.get('n_models'),
            pool=sorted((a.get('fits') or {}).keys()),
            d5_match=(None if not d5r else (
                d5r.get('chosen') == a.get('chosen')
                and d5r.get('state') == a.get('state')
                and abs((d5r.get('rwp_w_chosen') or 0)
                        - (_num(a.get('dec', {}).get('rwp_w_chosen')) or 0)) < 1e-3)),
            d5_chosen=(d5r or {}).get('chosen'),
            d5_rwp=(d5r or {}).get('rwp_w_chosen'),
        )

    # ================= RC: v18 vs v16 =================
    rc_rows = []
    for tag in tags:
        a = recs['v18'].get(tag) or {}
        b = recs['v16'].get(tag) or {}
        if a.get('error') or b.get('error'):
            rc_rows.append(dict(tag=tag, error=(a.get('error') or b.get('error'))[:200]))
            continue
        f18 = a.get('fits') or {}
        f16 = b.get('fits') or {}
        rc_fin = [(m, f18.get(m)) for m in RC_MODELS
                  if f18.get(m) and f18[m].get('bic') is not None]
        nonrc = [(m, v) for m, v in f18.items()
                 if m not in RC_MODELS and v.get('bic') is not None]
        nonrc.sort(key=lambda kv: kv[1]['bic'])
        best_non = nonrc[0] if nonrc else (None, None)
        rc_fin.sort(key=lambda kv: kv[1]['bic'])
        best_rc = rc_fin[0] if rc_fin else (None, None)
        # rank by BIC among all finite v18 fits
        allb = sorted([(v['bic'], m) for m, v in f18.items()
                       if v.get('bic') is not None])
        rank_rc = None
        if best_rc[0]:
            rank_rc = 1 + next(i for i, (_, m) in enumerate(allb)
                               if m == best_rc[0])
        adm18 = set(a.get('dec', {}).get('admissible') or [])
        # n values of best non-RC + max n over ZARC fits
        def ns_of(fit):
            p = (fit or {}).get('params') or {}
            return [_num(v) for k, v in p.items()
                    if k.startswith('n') and k[1:].isdigit()
                    and _num(v) is not None]
        n_best_non = ns_of(best_non[1]) if best_non[1] else []
        nmax_all = 0.0
        n_gt = 0
        n_gt_all = 0
        for m, v in f18.items():
            if m.startswith('V-K') and 'ZARC' in m and not v.get('skipped'):
                ns = ns_of(v)
                if ns:
                    nmax_all = max(nmax_all, max(ns))
                    if max(ns) > 0.97:
                        n_gt += 1
                    if ns and all(x > 0.97 for x in ns):
                        n_gt_all += 1
        rc_best_bic = _num(best_rc[1].get('bic')) if best_rc[1] else None
        non_bic = _num(best_non[1].get('bic')) if best_non[1] else None
        delta = (round(rc_best_bic - non_bic, 3)
                 if rc_best_bic is not None and non_bic is not None else None)
        # v16 extras (RC inserted by reduction hook?)
        extra16 = b.get('dec', {}).get('extra_fits') or []
        rc_in_16 = [m for m in f16 if str(m).endswith('-RC')]
        row = dict(
            tag=tag,
            v18_chosen=a.get('chosen'), v18_state=a.get('state'),
            v18_rwp=_num(a.get('dec', {}).get('rwp_w_chosen')),
            v18_bic=_num(a.get('dec', {}).get('bic_chosen')),
            v16_chosen=b.get('chosen'), v16_state=b.get('state'),
            v16_rwp=_num(b.get('dec', {}).get('rwp_w_chosen')),
            v16_bic=_num(b.get('dec', {}).get('bic_chosen')),
            chosen_changed=(a.get('chosen') != b.get('chosen')),
            state_changed=(a.get('state') != b.get('state')),
            rwp_changed=(None if (_num(a.get('dec', {}).get('rwp_w_chosen')) is None
                                  or _num(b.get('dec', {}).get('rwp_w_chosen')) is None)
                         else abs(_num(a.get('dec', {}).get('rwp_w_chosen'))
                                  - _num(b.get('dec', {}).get('rwp_w_chosen'))) > 1e-6),
            rc_chosen_18=(a.get('chosen') in RC_MODELS),
            rc_admissible_18=[m for m in RC_MODELS if m in adm18],
            rc_fits=[dict(
                model=m, bic=_num(v.get('bic')), rwp=_num(v.get('rwp_w')),
                skipped=bool(v.get('skipped')),
                frac_best=_num(v.get('frac_best')),
                rel_se_max=_num(v.get('rel_se_max')),
                hard=_gate_hard(a, m),
                admissible=(m in adm18),
            ) for m, v in rc_fin],
            best_rc=(best_rc[0] if best_rc[0] else None),
            best_rc_bic=rc_best_bic, best_rc_rwp=_num(best_rc[1].get('rwp_w')) if best_rc[1] else None,
            best_nonrc=best_non[0], best_nonrc_bic=non_bic,
            best_nonrc_rwp=_num(best_non[1].get('rwp_w')) if best_non[1] else None,
            delta_bic_rc_minus_nonrc=delta,
            rank_rc_by_bic=rank_rc, n_models_finite=len(allb),
            n_best_nonrc=n_best_non, n_max_zarc=nmax_all,
            n_fits_with_any_n_gt_097=n_gt,
            n_fits_with_all_n_gt_097=n_gt_all,
            rc_inserted_in_v16=rc_in_16, extra16=extra16,
            secs_v18=a.get('secs'), secs_v16=b.get('secs'),
            secs_saved=(None if a.get('secs') is None or b.get('secs') is None
                        else round(a['secs'] - b['secs'], 3)),
            reason18=(a.get('dec', {}).get('reason') or '')[:220],
        )
        rc_rows.append(row)

    # RC summary
    ok = [r for r in rc_rows if 'error' not in r]
    rc_sum = dict(
        n=len(ok),
        rc_chosen_v18=[r['tag'] for r in ok if r['rc_chosen_18']],
        rc_admissible_any=[r['tag'] for r in ok if r['rc_admissible_18']],
        rc_best_rank1=[r['tag'] for r in ok if r['rank_rc_by_bic'] == 1],
        rc_delta_lt6=[(r['tag'], r['delta_bic_rc_minus_nonrc'])
                      for r in ok if r['delta_bic_rc_minus_nonrc'] is not None
                      and r['delta_bic_rc_minus_nonrc'] < 6],
        delta_bic_rc_min=min((r['delta_bic_rc_minus_nonrc'] for r in ok
                              if r['delta_bic_rc_minus_nonrc'] is not None),
                             default=None),
        delta_bic_rc_median=sorted([r['delta_bic_rc_minus_nonrc'] for r in ok
                                    if r['delta_bic_rc_minus_nonrc'] is not None])[len(ok)//2],
        chosen_diff=[(r['tag'], r['v18_chosen'], r['v16_chosen'],
                      r['v18_state'], r['v16_state'], r['v18_rwp'], r['v16_rwp'])
                     for r in ok if r['chosen_changed']],
        state_diff=[r['tag'] for r in ok if r['state_changed']],
        rwp_diff=[r['tag'] for r in ok if r['rwp_changed']],
        rc_inserted_v16=[(r['tag'], r['rc_inserted_in_v16']) for r in ok
                         if r['rc_inserted_in_v16']],
        n_max_global=max((r['n_max_zarc'] for r in ok), default=None),
        spectra_nmax_ge_097=[(r['tag'], round(r['n_max_zarc'], 4))
                             for r in ok if r['n_max_zarc'] >= 0.97],
        fits_with_all_n_gt_097=sum(r['n_fits_with_all_n_gt_097'] for r in ok),
        secs_v18=round(sum(r['secs_v18'] or 0 for r in ok), 1),
        secs_v16=round(sum(r['secs_v16'] or 0 for r in ok), 1),
        secs_saved_total=round(sum((r['secs_saved'] or 0) for r in ok), 1),
        secs_saved_pct=(round(100.0 * sum((r['secs_saved'] or 0) for r in ok)
                              / sum(r['secs_v18'] or 1 for r in ok), 2)),
        v16_reduction_reason=[r['tag'] for r in ok
                              if ('降维' in (recs['v16'].get(r['tag'], {})
                                             .get('dec', {}).get('reason') or ''))],
    )
    rc_sum['auto_rc_in_pool'] = [t for t in tags
                                 if any(str(m).endswith('-RC')
                                        for m in (base.get(t, {}).get('pool') or []))]
    rc_sum['auto_reduction_reason'] = [
        t for t in tags
        if ('降维' in (recs['auto'].get(t, {}).get('dec', {}).get('reason') or '')
            or 'ZARC→RC' in (recs['auto'].get(t, {}).get('dec', {}).get('reason') or ''))]

    # ================= X: x-run + merged with auto =================
    import fit_complexity as fcx
    x_rows = []
    x_model_stats = defaultdict(lambda: Counter())
    for tag in tags:
        xr = recs['x'].get(tag) or {}
        br = recs['auto'].get(tag) or {}
        if xr.get('error') or br.get('error') or 'error' in base.get(tag, {}):
            x_rows.append(dict(tag=tag, error=(xr.get('error') or br.get('error') or '')[:200]))
            continue
        b_ch = br.get('chosen')
        b_st = br.get('state')
        b_rwp = _num(br.get('dec', {}).get('rwp_w_chosen'))
        b_bic = _num(br.get('dec', {}).get('bic_chosen'))
        xf = xr.get('fits') or {}
        # per-model identifiability
        per = {}
        for m, v in xf.items():
            if m not in (xr.get('pool') or []) and not m.startswith('X-'):
                continue
            gate = {'hard': v.get('hard') or [], 'warn': v.get('warn') or []}
            idt = _ident(v, gate)
            gate_pass = (v.get('bic') is not None and not gate['hard']
                         and not v.get('skipped'))
            d = dict(
                model=m, bic=_num(v.get('bic')), rwp=_num(v.get('rwp_w')),
                frac_best=_num(v.get('frac_best')),
                rel_se_max=_num(v.get('rel_se_max')),
                hard=gate['hard'], warn=gate['warn'],
                gate_pass=gate_pass, severe=bool(idt.get('severe')),
                caution=bool(idt.get('caution')),
                ident_flags=idt.get('flags'),
                desc=(fcx.describe(m) or {}),
            )
            d['delta_vs_base'] = (round(d['bic'] - b_bic, 3)
                                  if d['bic'] is not None and b_bic is not None
                                  else None)
            d['rwp_delta_pct'] = (round(100.0 * (d['rwp'] / b_rwp - 1.0), 2)
                                  if d['rwp'] is not None and b_rwp else None)
            per[m] = d
            st = x_model_stats[m]
            st['fits'] += 1
            if gate_pass:
                st['gate_pass'] += 1
            if gate_pass and not d['severe']:
                st['gate_not_severe'] += 1
            if (gate_pass and not d['severe'] and d['delta_vs_base'] is not None
                    and d['delta_vs_base'] <= -6):
                st['supported_not_severe'] += 1
            if (gate_pass and d['delta_vs_base'] is not None
                    and d['delta_vs_base'] <= -6):
                st['supported'] += 1
            if gate_pass and not d['severe'] and d['rwp_delta_pct'] is not None \
                    and d['rwp_delta_pct'] <= -5:
                st['rwp_better5_not_severe'] += 1
        fin = [d for d in per.values() if d['bic'] is not None]
        fin.sort(key=lambda d: d['bic'])
        best_x = fin[0] if fin else None
        gp = [d for d in fin if d['gate_pass']]
        best_gp = gp[0] if gp else None
        gp_ns = [d for d in gp if not d['severe']]
        best_gp_ns = gp_ns[0] if gp_ns else None
        cred = [d for d in gp_ns if d['delta_vs_base'] is not None
                and d['delta_vs_base'] <= -6]
        cred.sort(key=lambda d: d['bic'])
        # merged counterfactual with baseline AUTO fits + X fits
        mfits = _fits_for_adm(br)
        mgates = {}
        for m, v in (br.get('fits') or {}).items():
            mgates[m] = {'hard': list(v.get('hard') or []),
                         'warn': list(v.get('warn') or [])}
        for m, d in per.items():
            if d['bic'] is None:
                continue
            mfits[m] = dict(bic=d['bic'], rwp_w=d['rwp'],
                            rel_se=(xf[m].get('rel_se') or {}),
                            q_bound=xf[m].get('q_bound'),
                            ci_outside=xf[m].get('ci_outside') or [])
            mgates[m] = {'hard': d['hard'], 'warn': d['warn']}
        bfits = _fits_for_adm(br)
        bgates = {m: {'hard': list(v.get('hard') or []),
                      'warn': list(v.get('warn') or [])}
                  for m, v in (br.get('fits') or {}).items()}
        badm = sorted([m for m in bfits if not bgates[m]['hard']],
                      key=lambda m: bfits[m]['bic'])
        bdec = dict(chosen=b_ch, state=b_st, gates=bgates,
                    admissible=badm)
        try:
            bsd = fcx.shadow_decision(bdec, bfits)
        except Exception:
            bsd = {}
        adm_union = sorted([m for m in mfits if not mgates[m]['hard']],
                           key=lambda m: mfits[m]['bic'])
        mdec = dict(chosen=b_ch, state=b_st, gates=mgates,
                    admissible=adm_union)
        try:
            sd = fcx.shadow_decision(mdec, mfits)
        except Exception as e:
            sd = dict(error=str(e)[:120])
        best_adm_union = adm_union[0] if adm_union else None
        row = dict(
            tag=tag, base_chosen=b_ch, base_state=b_st,
            base_rwp=b_rwp, base_bic=b_bic,
            best_x=(dict(model=best_x['model'], bic=best_x['bic'],
                         rwp=best_x['rwp'], delta=best_x['delta_vs_base'],
                         hard=best_x['hard'], severe=best_x['severe'],
                         rel_se_max=best_x['rel_se_max'],
                         frac_best=best_x['frac_best'])
                    if best_x else None),
            best_gate_x=(dict(model=best_gp['model'], bic=best_gp['bic'],
                              rwp=best_gp['rwp'], delta=best_gp['delta_vs_base'],
                              severe=best_gp['severe'],
                              rel_se_max=best_gp['rel_se_max'],
                              frac_best=best_gp['frac_best'],
                              rwp_delta_pct=best_gp['rwp_delta_pct'])
                         if best_gp else None),
            best_gate_not_severe=(dict(
                model=best_gp_ns['model'], bic=best_gp_ns['bic'],
                rwp=best_gp_ns['rwp'], delta=best_gp_ns['delta_vs_base'],
                rel_se_max=best_gp_ns['rel_se_max'],
                frac_best=best_gp_ns['frac_best'],
                rwp_delta_pct=best_gp_ns['rwp_delta_pct'])
                if best_gp_ns else None),
            credible=[dict(model=d['model'], bic=d['bic'], rwp=d['rwp'],
                           delta=d['delta_vs_base'],
                           rel_se_max=d['rel_se_max'],
                           frac_best=d['frac_best'],
                           rwp_delta_pct=d['rwp_delta_pct'])
                      for d in cred[:5]],
            n_gate_pass=len(gp), n_gate_not_severe=len(gp_ns),
            n_supported_gate=len([d for d in gp if d['delta_vs_base'] is not None
                                  and d['delta_vs_base'] <= -6]),
            n_supported_not_severe=len(cred),
            merged_best_admissible=best_adm_union,
            merged_best_adm_bic=(mfits[best_adm_union]['bic']
                                 if best_adm_union else None),
            base_shadow_chosen=bsd.get('shadow_chosen'),
            merged_shadow_chosen=sd.get('shadow_chosen'),
            merged_shadow_changed=(sd.get('shadow_chosen')
                                   != bsd.get('shadow_chosen')),
            merged_tie_n=sd.get('tie_n'),
            merged_adm_prod=(sd.get('admission') or {}).get('evidence'),
            x_secs=xr.get('secs'), x_n_fits=xr.get('n_fits'),
            base_secs=br.get('secs'), base_n_fits=br.get('n_fits'),
        )
        x_rows.append(row)

    xok = [r for r in x_rows if 'error' not in r]
    x_sum = dict(
        n=len(xok),
        spectra_with_gate_x=[r['tag'] for r in xok if r['best_gate_x']],
        spectra_with_gate_not_severe=[r['tag'] for r in xok
                                      if r['best_gate_not_severe']],
        n_with_gate_x=sum(1 for r in xok if r['best_gate_x']),
        n_with_gate_not_severe=sum(1 for r in xok if r['best_gate_not_severe']),
        n_supported_gate_total=sum(r['n_supported_gate'] for r in xok),
        n_supported_not_severe_total=sum(r['n_supported_not_severe'] for r in xok),
        credible_spectra=[(r['tag'], r['credible']) for r in xok if r['credible']],
        best_gate_model_counts=Counter(
            r['best_gate_x']['model'] for r in xok if r['best_gate_x']).most_common(),
        best_gate_delta=[(r['tag'], r['best_gate_x']['model'],
                          r['best_gate_x']['delta'],
                          r['best_gate_x']['severe'],
                          r['best_gate_x']['rel_se_max'])
                         for r in xok if r['best_gate_x']],
        merged_shadow_changed=[(r['tag'], r['base_shadow_chosen'],
                                r['merged_shadow_chosen'])
                               for r in xok if r['merged_shadow_changed']],
        base_shadow_chosen_counts=Counter(
            r['base_shadow_chosen'] for r in xok).most_common(),
        merged_best_adm_is_x=[(r['tag'], r['merged_best_admissible'])
                              for r in xok
                              if (r['merged_best_admissible'] or '').startswith('X-')],
        x_secs_total=round(sum(r['x_secs'] or 0 for r in xok), 1),
        base_secs_total=round(sum(r['base_secs'] or 0 for r in xok), 1),
        x_n_fits_total=sum(r['x_n_fits'] or 0 for r in xok),
        base_n_fits_total=sum(r['base_n_fits'] or 0 for r in xok),
        model_stats={m: dict(v) for m, v in sorted(x_model_stats.items())
                     if v.get('supported') or v.get('gate_not_severe')},
    )

    summary = dict(
        meta=dict(script='staged_d6_pool_rc_x_analyze.py',
                  n_real=len(tags), tags=tags),
        baseline=base,
        baseline_d5_mismatch=[t for t in tags
                              if base.get(t, {}).get('d5_match') is False],
        rc=dict(summary=rc_sum, rows=rc_rows),
        x=dict(summary=x_sum, rows=x_rows),
    )
    SUMMARY.write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                       encoding='utf-8')

    # ================= markdown tables =================
    L = []
    L.append('# Stage D6 池设计评估表（RC / 弧内扩散 X）\n')
    L.append('## 0. 基线核对（AUTO p9_v1，23 条真实谱）\n')
    L.append('| 谱 | chosen | state | Rwp_w% | BIC | 模型数 | 耗时s | 与D5一致 |')
    L.append('|---|---|---|---|---|---|---|---|')
    for tag in tags:
        b = base.get(tag, {})
        if 'error' in b:
            L.append(f'| {tag} | ERROR | | | | | | |')
            continue
        L.append('| %s | %s | %s | %.3f | %.2f | %s | %.1f | %s |' % (
            tag, b.get('chosen'), b.get('state'), b.get('rwp') or float('nan'),
            b.get('bic') or float('nan'), b.get('n_fits'), b.get('secs') or 0,
            b.get('d5_match')))
    L.append('')
    L.append('## 1. RC（V-K1-RC / V-K2-RC）\n')
    L.append('| 谱 | V18 chosen/state/Rwp | V16 chosen/state/Rwp | RC最优(模型/Rwp/ΔBIC/名次) | n_max(ZARC) | t18/t16 s |')
    L.append('|---|---|---|---|---|---|')
    for r in rc_rows:
        if 'error' in r:
            L.append(f'| {r["tag"]} | ERROR | | | | |')
            continue
        L.append('| %s | %s/%s/%.2f | %s/%s/%.2f | %s/%.2f/%+.1f/%s | %.4f | %.1f/%.1f |' % (
            r['tag'], r['v18_chosen'], r['v18_state'], r['v18_rwp'] or float('nan'),
            r['v16_chosen'], r['v16_state'], r['v16_rwp'] or float('nan'),
            r['best_rc'], r['best_rc_rwp'] or float('nan'),
            r['delta_bic_rc_minus_nonrc'] or 0,
            r['rank_rc_by_bic'], r['n_max_zarc'],
            r['secs_v18'] or 0, r['secs_v16'] or 0))
    L.append('')
    L.append('## 2. 弧内扩散 X 族（36 模型）\n')
    L.append('| 谱 | 基线chosen/state/Rwp | 最优X(模型/ΔBIC/Rwp/severe) | 可采纳X最优(模型/ΔBIC/Rwp/严重) | 合并shadow | 合并最优可采纳 | tX/tAUTO s |')
    L.append('|---|---|---|---|---|---|---|')
    for r in x_rows:
        if 'error' in r:
            L.append(f'| {r["tag"]} | ERROR | | | | | |')
            continue
        bx = r['best_x']
        bg = r['best_gate_x']
        L.append('| %s | %s/%s/%.2f | %s | %s | %s | %s | %.1f/%.1f |' % (
            r['tag'], r['base_chosen'], r['base_state'],
            r['base_rwp'] or float('nan'),
            ('%s/%+.1f/%.2f/%s' % (bx['model'], bx['delta'], bx['rwp'],
                                   bx['severe'])) if bx else '-',
            ('%s/%+.1f/%.2f/%s' % (bg['model'], bg['delta'], bg['rwp'],
                                   bg['severe'])) if bg else '-',
            ('%s%s' % (r['merged_shadow_chosen'],
                       '' if not r['merged_shadow_changed'] else '*')),
            r['merged_best_admissible'],
            r['x_secs'] or 0, r['base_secs'] or 0))
    L.append('')
    TABLES.write_text('\n'.join(L), encoding='utf-8')
    print('wrote', SUMMARY, TABLES)
    print(json.dumps(dict(
        rc={k: v for k, v in rc_sum.items() if k not in ('chosen_diff',)},
        x={k: v for k, v in x_sum.items() if k not in ('best_gate_delta',)},
    ), ensure_ascii=False, indent=1)[:6000])


if __name__ == '__main__':
    main()
