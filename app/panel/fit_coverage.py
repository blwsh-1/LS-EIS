# -*- coding: utf-8 -*-
"""覆盖（coverage）合同：把「哪些候选被评估过、哪些没有、为什么」写成机读字段。

规格：docs/候选覆盖与调度规格_2026-12-30.md §5。

只做纯函数，不导入 fit_route / fit_decide（避免环依赖），只从 fit_models 取族名。
P0 阶段只有 `build_legacy_coverage`（由现有 AUTO 池构造过渡口径，stage='legacy_auto'）；
P2 接入 L0/L1/L2 后由调度器直接用同一 schema 写 `stage='l0+l1'` 等。
"""
from __future__ import annotations

STAGES = ('legacy_auto', 'l0_only', 'l0+l1', 'l0+l1+l2', 'universe')
L0_STATUS = ('converged', 'converged_bound', 'max_nfev', 'nonfinite',
             'timeout', 'error', 'not_run')
PROMOTED_BY = ('within_slack', 'top_bic', 'family_floor', 'parent_guard',
               'fingerprint', 'neighbor', 'l2_probe')
NOT_EVALUATED_REASONS = ('budget', 'timeout', 'error', 'policy_stop',
                         'not_in_pool', 'not_promoted_cap')
_REASON_LABEL = {'budget': '预算', 'timeout': '超时', 'error': '错误',
                 'policy_stop': '策略早停', 'not_in_pool': '未入池',
                 'not_promoted_cap': '名额上限'}


def _family_of(model):
    """模型所属族（V/NA/P/X）；查表失败返回 '?'，绝不抛。"""
    try:
        from fit_models import name_family
        return name_family(model) or '?'
    except Exception:
        return '?'


def _ordered_unique(seq):
    out, seen = [], set()
    for x in seq or []:
        s = str(x)
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _l1_entry(m, fits, gates):
    """一条候选的覆盖记录（只读 fits/gates，不修改）。"""
    r = fits.get(m) if isinstance(fits, dict) else None
    if not isinstance(r, dict):
        return dict(model=m, stage_reached='not_run',
                    l1=dict(ran=False, skipped=False, bic=None,
                            passed=None, hard=[]))
    skipped = bool(r.get('skipped'))
    g = gates.get(m) if isinstance(gates, dict) else None
    hard = list((g or {}).get('hard') or [])
    bic = r.get('bic')
    try:
        bic = float(bic) if bic is not None else None
    except (TypeError, ValueError):
        bic = None
    return dict(model=m,
                stage_reached='skipped' if skipped else 'l1',
                l1=dict(ran=(not skipped), skipped=skipped, bic=bic,
                        passed=(None if skipped else (len(hard) == 0)),
                        hard=hard))


def _family_counts(declared, evaluated, not_eval):
    fams = {}
    for m in declared:
        f = _family_of(m)
        d = fams.setdefault(f, dict(declared=0, evaluated=0, l1=0,
                                    skipped=0, not_evaluated=0))
        d['declared'] += 1
    for e in evaluated:
        f = _family_of(e['model'])
        d = fams.setdefault(f, dict(declared=0, evaluated=0, l1=0,
                                    skipped=0, not_evaluated=0))
        d['evaluated'] += 1
        if (e.get('l1') or {}).get('ran'):
            d['l1'] += 1
        elif (e.get('l1') or {}).get('skipped'):
            d['skipped'] += 1
    for ne in not_eval:
        f = _family_of(ne['model'])
        d = fams.setdefault(f, dict(declared=0, evaluated=0, l1=0,
                                    skipped=0, not_evaluated=0))
        d['not_evaluated'] += 1
    return {k: fams[k] for k in sorted(fams)}


def coverage_claim(cov):
    """把 coverage 压成一句中文声明（结果页/导出/报告共用同一句，避免措辞不一）。

    只读 cov；字段缺失时降级成空串，不抛。
    """
    if not isinstance(cov, dict):
        return ''
    stage = str(cov.get('stage') or '')
    declared = len(cov.get('declared_models') or [])
    ev = cov.get('evaluated_models') or []
    ne = cov.get('not_evaluated_models') or []
    n_l1 = sum(1 for e in ev if (e.get('l1') or {}).get('ran'))
    n_skip = sum(1 for e in ev if (e.get('l1') or {}).get('skipped'))
    n_l0_only = sum(1 for e in ev
                    if e.get('stage_reached') == 'l0')
    head = 'AUTO 候选池' if stage == 'legacy_auto' else '声明全集'
    if stage == 'legacy_auto':
        parts = ['覆盖（过渡口径）：%s %d 个模型中完成拟合 %d 个'
                 % (head, declared, n_l1)]
        if n_skip:
            parts.append('剪枝跳过 %d 个' % n_skip)
        if n_l0_only:
            parts.append('仅 L0 初筛 %d 个' % n_l0_only)
        if ne:
            parts.append('未评估 %d 个（%s）'
                         % (len(ne), _reason_summary(ne)))
        parts.append('未声明全集覆盖')
        return '，'.join(parts) + '。'
    parts = ['覆盖：%s共 %d 个规范模型，完整拟合（L1）%d 个' % (head, declared, n_l1)]
    if n_l0_only:
        parts.append('仅 L0 初筛 %d 个' % n_l0_only)
    if n_skip:
        parts.append('L1 剪枝跳过 %d 个' % n_skip)
    if ne:
        parts.append('未评估 %d 个（%s）' % (len(ne), _reason_summary(ne)))
    if cov.get('truncated'):
        parts.append('本次调度被截断')
    parts.append('搜索%s' % ('完整' if cov.get('search_complete') else '不完整'))
    return '，'.join(parts) + '。'


def _reason_summary(ne):
    cnt = {}
    for x in ne:
        r = str(x.get('reason') or 'unknown')
        cnt[r] = cnt.get(r, 0) + 1
    return '、'.join('%s×%d' % (_REASON_LABEL.get(k, k), v)
                     for k, v in sorted(cnt.items()))


def build_legacy_coverage(declared, fits, gates=None, unrun=None,
                          unrun_note='', unrun_reason='policy_stop',
                          search_scope=None, search_complete=None,
                          excluded_equivalent=None, stage='legacy_auto'):
    """P0 过渡：由现有 AUTO 池构造 coverage（不改变拟合/判决，只做记账）。

    declared : 本次 AUTO 实际声明的候选（首轮 ∪ 二档池，保序去重）
    fits     : {模型: 拟合记录}（fit_spectrum 的 fits；剪枝跳过项 skipped=True）
    gates    : dec['gates']（{模型: {'hard': [...]}}），可缺
    unrun    : 声明内未进 fits 的模型（缺省按 declared - fits 推）
    unrun_note : 未跑的原因细目（'first_only' / 'early_stop'）
    """
    decl = _ordered_unique(declared)
    fits = fits if isinstance(fits, dict) else {}
    gates = gates if isinstance(gates, dict) else {}
    evaluated, not_eval = [], []
    for m in decl:
        if m in fits:
            evaluated.append(_l1_entry(m, fits, gates))
    unrun_set = set(unrun) if unrun is not None else set()
    for m in decl:
        if m not in fits:
            not_eval.append(dict(model=m, reason=str(unrun_reason),
                                 note=str(unrun_note
                                          or ('listed_unrun' if m in unrun_set
                                              else 'not_in_fits'))))
    cov = dict(
        stage=str(stage),
        universe_id=None,
        universe_n=None,
        declared_models=decl,
        evaluated_models=evaluated,
        not_evaluated_models=not_eval,
        excluded_equivalent=dict(excluded_equivalent or {}),
        truncated=False,
        truncation=None,
        search_scope=str(search_scope or ''),
        search_complete=bool(search_complete),
        families=_family_counts(decl, evaluated, not_eval),
    )
    cov['claim'] = coverage_claim(cov)
    return cov
