# -*- coding: utf-8 -*-
"""P2 调度评估：oracle / prod / sched 三路对照（规格 §10.1 数据集 A/B/D）。

- oracle：规范化 U0（76）全池、完整生产预算（关闭 C4 剪枝与 BIC 前瞻，作为真值参考）
- oracle_policy（Q13/R1 任务）：同样全池、关 BIC 前瞻，但保留生产 C4 剪枝 →
  生产策略下可达的参考上界；`--oracle-key` 默认 `auto`（有 oracle_policy 就用它，
  否则 oracle），`--oracle-key oracle` 可取回理想上界口径
- prod  ：现行生产 AUTO（fit_spectrum(models=['AUTO'])）
- sched ：fit_sched.fit_spectrum_sched（L0 全覆盖 → 晋级 → L1 生产拟合）

数据集（--dataset）：
- moo3   ：A 组 MoO3 14 条（OER 7 + 环氧化 7）
- real22 ：B 组真实异源 22 条（real_eis_subset.load_subset()，含 2 条生物阻抗域外）
- stress ：D 组压力样本 6 条（epox-0.7 窗口截断、state-III 峰贴 fmin、21700 44 点、
           EDLC 近退化、2 条生物阻抗域外）；tag 见 STRESS

用法（仓库根目录）：
    runtime\\python.exe research\\tools\\sched_eval.py --dataset moo3 --tasks prod,sched --workers 6
    runtime\\python.exe research\\tools\\sched_eval.py --dataset moo3 --tasks oracle --workers 6 --resume
    runtime\\python.exe research\\tools\\sched_eval.py --dataset real22 --tasks prod,sched,oracle --workers 6 --resume
    runtime\\python.exe research\\tools\\sched_eval.py --dataset stress --tasks prod,sched,oracle --workers 6 --resume
    runtime\\python.exe research\\tools\\sched_eval.py --dataset real22 --summarize
无缓存计时：命令前加 BMDRT_FIT_CACHE_DIR= （空值即关闭磁盘缓存），--out 另存 *_uncached.json。
结果：research/synth_bank/sched_eval_<dataset>.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
           str(ROOT / 'research' / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

OUT = ROOT / 'research' / 'synth_bank' / 'sched_eval_moo3.json'
BANK = ROOT / 'research' / 'synth_bank'
DATASETS = ('moo3', 'real22', 'stress')

# D 组压力样本（规格 §10.1）：(来源, 原始键, 评估 tag)
#   moo3 → moo3_d4_boundary.load_spectra() 的 tag（z = zre - 1j*nzim）
#   real → real_eis_subset.load_subset() 的 tag（z = zre + 1j*zim，zim 已为负）
STRESS = [
    ('moo3', 'MoO3-环氧化-0.7V', 'epox-0.7'),
    ('real', 'z3633835:EIS_state_III_25C01__first', 'state-III'),
    ('real', 'z15422339:ID01', '21700-ID01'),
    ('real', 'z24564758:20260522_1520_INRIM_Brand1_10F_3_EIS_pot_0V30_65C_4k4_963',
     'EDLC-0.30V'),
    ('real', 'z15795175:ID0001', 'bio-ID0001'),
    ('real', 'z15795175:ID1275', 'bio-ID1275'),
]


def _f(x, nd=4):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float('inf'), float('-inf')):
        return None
    return round(v, nd)


def _i(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def _load_moo3():
    import moo3_d4_boundary as mb
    S = mb.load_spectra()
    return {tag: (sp['f'], sp['zre'], -sp['nzim'])
            for tag, sp in S.items()}


def _load_real22():
    import real_eis_subset as rs
    return {r['tag']: (r['f'], r['zre'], r['zim'])
            for r in rs.load_subset()}


def _load_stress():
    m = _load_moo3()
    r = _load_real22()
    return {tag: (m if src == 'moo3' else r)[key]
            for src, key, tag in STRESS}


LOADERS = {'moo3': _load_moo3, 'real22': _load_real22, 'stress': _load_stress}


def load_dataset(name):
    if name not in LOADERS:
        raise KeyError(f'unknown dataset {name!r}')
    return LOADERS[name]()


def dataset_tags(name):
    if name not in LOADERS:
        raise KeyError(f'unknown dataset {name!r}')
    if name == 'moo3':
        import moo3_d4_boundary as mb
        return list(mb.TAGS)
    if name == 'stress':
        return [t for _, _, t in STRESS]
    return list(_load_real22().keys())


def _res_summary(r, wall):
    dec = r.get('dec') or {}
    ch = r.get('chosen')
    fit = (r.get('fits') or {}).get(ch) or {}
    rt = dec.get('route') or {}
    fits = r.get('fits') or {}
    gates = dec.get('gates') or {}
    raw = {}
    for m, ft in fits.items():
        g = gates.get(m) or {}
        hard = list(g.get('hard') or [])
        sk = bool(ft.get('skipped'))
        raw[m] = dict(bic=_f(ft.get('bic')), rwp_w=_f(ft.get('rwp_w')),
                      passed=bool((not sk) and len(hard) == 0),
                      skipped=sk)
    return dict(chosen=ch, state=dec.get('state'), models=raw,
                rwp_w=_f(fit.get('rwp_w')), bic=_f(fit.get('bic')),
                wall_s=round(wall, 1), n_fits=len(r.get('fits') or {}),
                actual_fits=_i(rt.get('actual_fits')),
                cache_hits=_i(rt.get('cache_hits')),
                reuse_hits=_i(rt.get('reuse_hits')),
                escalated=rt.get('escalated'),
                early_stop=rt.get('early_stop'),
                search_scope=rt.get('search_scope'),
                search_complete=rt.get('search_complete'),
                n_unrun=len(rt.get('unrun_models') or []),
                fit_counts=(r.get('fit_counts') or {}),
                reason=(dec.get('reason') or '')[:400])


def _oracle_summary(r, wall):
    import model_registry as mr
    U0 = mr.universe()
    dec = r.get('dec') or {}
    fits = r.get('fits') or {}
    gates = dec.get('gates') or {}
    models = {}
    for m in U0:
        ft = fits.get(m) or {}
        g = gates.get(m) or {}
        hard = list(g.get('hard') or [])
        skipped = bool(ft.get('skipped'))
        models[m] = dict(bic=_f(ft.get('bic')), rwp_w=_f(ft.get('rwp_w')),
                         passed=bool((not skipped) and len(hard) == 0),
                         hard=[str(x)[:60] for x in hard[:3]],
                         skipped=skipped,
                         converged=bool((ft.get('opt') or {}).get('converged')))
    adm = sorted((v['bic'], m) for m, v in models.items()
                 if v['passed'] and v['bic'] is not None)
    anyb = sorted((v['bic'], m) for m, v in models.items()
                  if v['bic'] is not None and not v['skipped'])
    ch = r.get('chosen')
    return dict(chosen=ch, state=dec.get('state'),
                rwp_w=_f((fits.get(ch) or {}).get('rwp_w')),
                bic=_f((fits.get(ch) or {}).get('bic')),
                wall_s=round(wall, 1),
                n_pass=len(adm), n_ok=len(anyb),
                best_admissible=(dict(model=adm[0][1], bic=adm[0][0])
                                 if adm else None),
                best_any=(dict(model=anyb[0][1], bic=anyb[0][0])
                          if anyb else None),
                models=models)


def _worker(dataset, tag, tasks):
    rec = dict(tag=tag, ok=True, error=None)
    try:
        import fit_engine as fe
        import fit_cache as fc
        import fit_sched as fs
        import model_registry as mr
        f, zre, zim = load_dataset(dataset)[tag]
        U0 = mr.universe()
        if 'prod' in tasks:
            fc.reset()                            # 计时口径：任务间不共享内存缓存
            t0 = time.perf_counter()
            r = fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)
            rec['prod'] = _res_summary(r, time.perf_counter() - t0)
        if 'sched' in tasks:
            fc.reset()
            t0 = time.perf_counter()
            r = fs.fit_spectrum_sched(f, zre, zim, auto=True,
                                      l0_budget_s=300.0)
            wall = time.perf_counter() - t0
            d = _res_summary(r, wall)
            s = r.get('sched') or {}
            cov = r.get('coverage') or {}
            d.update(
                l0_elapsed_s=s.get('l0_elapsed_s'),
                l2_elapsed_s=s.get('l2_elapsed_s'),
                l1_elapsed_s=s.get('l1_elapsed_s'),
                l2=s.get('l2'),
                n_l0=s.get('n_l0'),
                n_l0_converged=s.get('n_l0_converged'),
                n_l0_failed=s.get('n_l0_failed'),
                n_l0_retried=s.get('n_l0_retried'),
                truncated=s.get('truncated'),
                fingerprint_first=s.get('fingerprint_first'),
                promoted=s.get('promoted'),
                l1_pool=s.get('l1_pool'),
                reasons=s.get('reasons'),
                l0={m: {k: v for k, v in (r0 or {}).items()
                        if k in ('status', 'bic', 'rwp_w', 'cost', 'starts',
                                 'at_bound', 'pre_hard', 'start_src',
                                 'retried', 'frac_best', 'max_R_se',
                                 'cond')}
                    for m, r0 in (s.get('l0') or {}).items()},
                claim=cov.get('claim'),
                coverage=dict(
                    stage=cov.get('stage'),
                    evaluated_n=len(cov.get('evaluated_models') or []),
                    not_evaluated_n=len(cov.get('not_evaluated_models') or []),
                    families=cov.get('families'),
                    search_complete=cov.get('search_complete')),
                l1_counts=(r.get('fit_counts') or {}))
            rec['sched'] = d
        if 'oracle' in tasks:
            import fit_pipeline as _fp
            oa, ob = _fp.PRUNE_CORR, _fp._lookahead_stop
            _fp.PRUNE_CORR = 10.0
            _fp._lookahead_stop = lambda *a, **k: (None, '')
            try:
                t0 = time.perf_counter()
                r = fe.fit_spectrum(f, zre, zim, models=U0, auto=True)
                rec['oracle'] = _oracle_summary(r, time.perf_counter() - t0)
            finally:
                _fp.PRUNE_CORR, _fp._lookahead_stop = oa, ob
        if 'oracle_policy' in tasks:
            # Q13：保持生产 C4 剪枝，只关 BIC 前瞻 → 生产策略下可达的参考上界
            import fit_pipeline as _fp
            ob = _fp._lookahead_stop
            _fp._lookahead_stop = lambda *a, **k: (None, '')
            try:
                t0 = time.perf_counter()
                r = fe.fit_spectrum(f, zre, zim, models=U0, auto=True)
                rec['oracle_policy'] = _oracle_summary(r, time.perf_counter() - t0)
            finally:
                _fp._lookahead_stop = ob
    except Exception as e:                        # pragma: no cover
        rec['ok'] = False
        rec['error'] = f'{type(e).__name__}: {e}\n{traceback.format_exc()[-600:]}'
    return rec


# ---------------------------------------------------------------------------
# 指标
# ---------------------------------------------------------------------------
def _oracle_of(rec, oracle_key='auto'):
    """参考档解析：auto → 有 oracle_policy 用它（R1 门槛参考），否则 oracle。"""
    if oracle_key == 'auto':
        return rec.get('oracle_policy') or rec.get('oracle') or {}
    return rec.get(oracle_key) or {}


def metrics_for(rec, oracle_key='auto'):
    o = _oracle_of(rec, oracle_key)
    sc = rec.get('sched') or {}
    models = o.get('models') or {}
    out = {}
    if not models or not sc:
        return out
    adm = sorted(((v['bic'], m) for m, v in models.items()
                  if v.get('passed') and v.get('bic') is not None))
    best_adm = adm[0][1] if adm else None
    best_adm_bic = adm[0][0] if adm else None
    l1 = set(sc.get('l1_pool') or [])
    ch = sc.get('chosen')
    chbic = sc.get('bic')
    chrwp = sc.get('rwp_w')
    # silent_miss：oracle 可采纳且 bic <= best_adm（即并列最优或其自身）却不在 L1 池
    silent = []
    if best_adm_bic is not None:
        top_models = [m for (b, m) in adm if b <= best_adm_bic + 1e-9]
        silent = [m for m in top_models if m not in l1]
    out['silent_miss'] = len(silent)
    out['silent_models'] = silent
    # oracle 无任何可采纳模型（全池都过不了硬门）时召回率无定义（None），
    # 不计入均值；否则 False 会把「本来就没有可采纳答案」的谱算成选错。
    out['admissible_recall'] = (
        bool(ch in set(m for _, m in adm)
             and chbic is not None and chbic <= best_adm_bic + 6.0)
        if best_adm_bic is not None else None)
    out['regret_bic'] = (round(chbic - best_adm_bic, 2)
                         if (chbic is not None and best_adm_bic is not None)
                         else None)
    orwp = o.get('rwp_w')
    out['regret_rwp'] = (round(chrwp - orwp, 3)
                         if (chrwp is not None and orwp is not None) else None)
    passed = set(m for m, v in models.items() if v.get('passed'))
    honest = [m for m in passed if m not in l1]          # 通过 oracle 硬门却没进 L1
    out['l0_false_kill'] = dict(n=len(honest), models=honest[:8])
    # Q14：把「误杀」收到真正带内——oracle 可采纳且 ΔBIC≤6（与参考最优难分）却没进 L1
    if best_adm_bic is not None:
        band = [m for (b, m) in adm if b <= best_adm_bic + 6.0]
        honest_band = [m for m in band if m not in l1]
    else:
        honest_band = []
    out['l0_false_kill_band'] = dict(n=len(honest_band),
                                     models=honest_band[:8])
    out['n_l1'] = len(l1)
    out['n_pass'] = len(passed)
    out['oracle_best_admissible'] = best_adm
    out['oracle_best_admissible_bic'] = best_adm_bic
    # best-known：跨 oracle / prod / sched 三路「任一跑出且通过硬门」的最小 BIC
    known = {}
    for src in ('oracle', 'oracle_policy', 'prod', 'sched'):
        sm = ((rec.get(src) or {}).get('models') or {})
        for m, v in sm.items():
            if v.get('passed') and v.get('bic') is not None:
                b = v['bic']
                if m not in known or b < known[m]:
                    known[m] = b
    if known and chbic is not None:
        kb = min(known.values())
        out['best_known_admissible_bic'] = round(kb, 2)
        out['best_known_model'] = min(known, key=lambda m: known[m])
        out['regret_known_bic'] = round(chbic - kb, 2)
    else:
        out['best_known_admissible_bic'] = None
        out['best_known_model'] = None
        out['regret_known_bic'] = None
    fam_stats = {}
    for fam in ('V', 'NA', 'P', 'X'):
        try:
            from fit_models import name_family
        except Exception:                       # pragma: no cover
            name_family = lambda _m: '?'
        pass_n = sum(1 for m in passed if name_family(m) == fam)
        in_l1 = sum(1 for m in l1 if name_family(m) == fam)
        fam_stats[fam] = dict(oracle_admissible=pass_n, in_l1=in_l1)
    out['families'] = fam_stats
    return out


def summarize(results, oracle_key='auto'):
    per = {}
    for tag, rec in results.items():
        if rec.get('ok'):
            m = metrics_for(rec, oracle_key=oracle_key)
            if m:
                per[tag] = m
    times = {}
    for tag, rec in results.items():
        pr, sc = rec.get('prod'), rec.get('sched')
        if pr and sc:
            times[tag] = dict(prod=pr.get('wall_s'), sched=sc.get('wall_s'),
                              l0=sc.get('l0_elapsed_s'),
                              l1=sc.get('l1_elapsed_s'),
                              agree=(pr.get('chosen') == sc.get('chosen')))
    sm = sum(v['silent_miss'] for v in per.values())
    n = len(per)
    regs = [v['regret_bic'] for v in per.values()
            if v.get('regret_bic') is not None]
    recs = [v.get('admissible_recall') for v in per.values()]
    recs_def = [x for x in recs if x is not None]
    recs_na = [t for t, v in per.items()
               if v.get('admissible_recall') is None]
    summary = dict(
        n_tags=n,
        n_sched=sum(1 for r in results.values() if r.get('sched')),
        n_oracle=sum(1 for r in results.values() if _oracle_of(r, oracle_key)),
        oracle_key=oracle_key,
        silent_miss_total=sm,
        silent_tags=[t for t, v in per.items() if v['silent_miss'] > 0],
        admissible_recall_mean=(round(sum(bool(x) for x in recs_def)
                                      / len(recs_def), 3)
                                if recs_def else None),
        admissible_recall_n=len(recs_def),
        admissible_recall_undefined=recs_na,
        regret_bic_median=(sorted(regs)[len(regs) // 2] if regs else None),
        regret_bic_max=(max(regs) if regs else None),
        l0_false_kill_total=sum(v['l0_false_kill']['n']
                                for v in per.values()),
        l0_false_kill_band_total=sum(v['l0_false_kill_band']['n']
                                     for v in per.values()),
        l0_false_kill_band_tags=[t for t, v in per.items()
                                 if v['l0_false_kill_band']['n'] > 0],
        per_tag=per,
        times=times,
    )
    rk = [v['regret_known_bic'] for v in per.values()
          if v.get('regret_known_bic') is not None]
    if rk:
        summary['regret_known_bic_median'] = sorted(rk)[len(rk) // 2]
        summary['regret_known_bic_max'] = max(rk)
        summary['n_zero_regret_known'] = sum(1 for x in rk if x <= 1e-6)
    rr = [v['regret_rwp'] for v in per.values()
          if v.get('regret_rwp') is not None]
    if rr:
        summary['regret_rwp_median'] = sorted(rr)[len(rr) // 2]
        summary['regret_rwp_max'] = max(rr)
    summary['failed_tags'] = [t for t, r in results.items()
                              if not r.get('ok')]
    # 族偏置（规格 §10.2 family_bias）：族进 L1 占比 / 族在 oracle 可采纳集占比
    if per:
        ol = {f: sum(v['families'][f]['oracle_admissible']
                     for v in per.values()) for f in ('V', 'NA', 'P', 'X')}
        il = {f: sum(v['families'][f]['in_l1']
                     for v in per.values()) for f in ('V', 'NA', 'P', 'X')}
        ot, it = sum(ol.values()), sum(il.values())
        fb = {}
        for f in ('V', 'NA', 'P', 'X'):
            if ol[f] > 0 and ot > 0:
                p_in = (il[f] / it) if it else 0.0
                fb[f] = round(p_in / (ol[f] / ot), 2)
        summary['family_bias'] = fb
        summary['family_counts'] = dict(
            oracle_admissible=ol, in_l1=il)
    # 起点调用数（fit_one 实际调用数，规格 §10.2 starts_per_spectrum）。
    # 口径：fit_counts.actual（L1 真跑次数，不含缓存命中/复用）；有缓存的表里
    # 这个数会偏小，计时/起点比应以无缓存表（BMDRT_FIT_CACHE_DIR 空）为准。
    def _actual(rec):
        fc_ = (rec or {}).get('fit_counts') or {}
        if fc_.get('actual') is not None:
            return fc_.get('actual')
        return (rec or {}).get('actual_fits')
    fa = [_actual(r.get('sched')) for r in results.values()
          if _actual(r.get('sched')) is not None]
    fp = [_actual(r.get('prod')) for r in results.values()
          if _actual(r.get('prod')) is not None]
    if fa and fp:
        summary['fits'] = dict(
            prod_mean=round(sum(fp) / len(fp), 1),
            sched_mean=round(sum(fa) / len(fa), 1),
            ratio=round((sum(fa) / len(fa)) / (sum(fp) / len(fp)), 2)
            if sum(fp) else None)
    # L0 截断 / 失败（压力集关注：域外谱不得崩、不得把时间用光）
    tr = [t for t, r in results.items()
          if (r.get('sched') or {}).get('truncated')]
    summary['truncated_tags'] = tr
    l0f = [r['sched'].get('n_l0_failed') for r in results.values()
           if (r.get('sched') or {}).get('n_l0_failed') is not None]
    if l0f:
        summary['l0_failed_mean'] = round(sum(l0f) / len(l0f), 2)
        summary['l0_failed_max'] = max(l0f)
    if times:
        pw = [v['prod'] for v in times.values() if v.get('prod')]
        sw = [v['sched'] for v in times.values() if v.get('sched')]
        lw = [v['l0'] for v in times.values() if v.get('l0')]
        if pw and sw:
            summary['wall'] = dict(
                prod_mean=round(sum(pw) / len(pw), 1),
                sched_mean=round(sum(sw) / len(sw), 1),
                ratio=round((sum(sw) / len(sw)) / (sum(pw) / len(pw)), 2),
                agree=sum(1 for v in times.values() if v.get('agree')),
                n=len(times))
        if lw:
            summary['l0_wall_mean'] = round(sum(lw) / len(lw), 2)
    return summary


def main(argv=None):
    for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
        os.environ.setdefault(k, '1')
    # Q5：三路统一用「按模型身份」的 seed，否则 oracle 不可比、sched 的 L1 与
    # prod 差在起点抽签而不是选模（可由外部显式传入覆盖）。
    os.environ.setdefault('BMDRT_SEED_MODE', 'model')
    ap = argparse.ArgumentParser()
    ap.add_argument('--dataset', default='moo3', choices=list(DATASETS))
    ap.add_argument('--tasks', default='prod,sched,oracle')
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--tags', default='')
    ap.add_argument('--out', default='')
    ap.add_argument('--resume', action='store_true')
    ap.add_argument('--summarize', action='store_true')
    ap.add_argument('--oracle-key', default='auto',
                    choices=['auto', 'oracle', 'oracle_policy'])
    args = ap.parse_args(argv)
    outp = Path(args.out) if args.out else (
        OUT if args.dataset == 'moo3'
        else BANK / f'sched_eval_{args.dataset}.json')

    if args.summarize:
        d = json.loads(outp.read_text(encoding='utf-8'))
        s = summarize(d.get('results') or {}, oracle_key=args.oracle_key)
        d['summary'] = s
        outp.write_text(json.dumps(d, ensure_ascii=False, indent=1),
                        encoding='utf-8')
        print(json.dumps(s, ensure_ascii=False, indent=1)[:6000])
        return

    tags = [t.strip() for t in args.tags.split(',') if t.strip()] or \
        dataset_tags(args.dataset)
    tasks = [t.strip() for t in args.tasks.split(',') if t.strip()]
    data = dict(meta=dict(dataset=args.dataset, tasks=tasks, tags=tags,
                          n_workers=args.workers,
                          seed_mode=os.environ.get('BMDRT_SEED_MODE', ''),
                          cache_dir=os.environ.get('BMDRT_FIT_CACHE_DIR'),
                          started=time.strftime('%Y-%m-%d %H:%M:%S')),
                results={})
    if args.resume and outp.exists():
        try:
            old = json.loads(outp.read_text(encoding='utf-8'))
            data['results'] = old.get('results') or {}
        except Exception:
            pass
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futs = {ex.submit(_worker, args.dataset, tag, tasks): tag
                for tag in tags}
        for i, fut in enumerate(as_completed(futs), 1):
            tag = futs[fut]
            try:
                rec = fut.result()
            except Exception as e:
                rec = dict(tag=tag, ok=False, error=f'{type(e).__name__}: {e}')
            prev = data['results'].get(tag) or {}
            for k in ('prod', 'sched', 'oracle', 'oracle_policy'):
                if k in rec and rec[k] is not None:
                    prev[k] = rec[k]
            prev['ok'] = bool(prev.get('ok', True) and rec.get('ok'))
            if rec.get('error'):
                prev['error'] = rec['error']
            prev['tag'] = tag
            data['results'][tag] = prev
            print(f'[{i}/{len(tags)}] {tag} ok={rec.get("ok")} '
                  f'({time.time() - t0:.0f}s)', flush=True)
            outp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                            encoding='utf-8')
    data['meta']['elapsed_s'] = round(time.time() - t0, 1)
    data['summary'] = summarize(data['results'], oracle_key=args.oracle_key)
    outp.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                    encoding='utf-8')
    print('DONE', round(time.time() - t0, 1), 's ->', outp)
    print('SUMMARY', json.dumps({k: v for k, v in data['summary'].items()
                                 if k not in ('per_tag', 'times')},
                                ensure_ascii=False))


if __name__ == '__main__':
    main()
