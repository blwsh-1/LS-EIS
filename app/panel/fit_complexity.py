# -*- coding: utf-8 -*-
"""Stage D5：模型复杂度元数据、结构归约关系表与「复杂度受控拓扑选择」Shadow 评估。

只读模块：**不参与生产判决**，不改 chosen / state / rwp / 硬门 / BIC。
用途：
  1. 为全部 108 个模型给出统一的结构化复杂度描述（弧数、扩散、感抗、
     理想 C 弧、嵌套层数、结构负载等）；
  2. 给出「结构归约关系表」：某复杂模型去掉一个元素/一档弧/尾型极限后
     对应的更简模型（区分 strict 参数固定 / limit 极限 / topological 拓扑
     降阶 / boundary 边界特化），用于判断「新增结构是否有证据支持」；
  3. `admission()`：对任一声明候选，比较其与更简可采纳候选的 ΔBIC 与参数
     可辨识性，给出「新增结构准入」结构化证据；
  4. `shadow_decision()`：Shadow 模式的复杂度受控推荐——在可采纳且与
     最优 BIC 差 < 6（与 STATE_EQUIV_DBIC 同门槛）的近优集合内，按简约
     键 (nparam, structural_load, n_arcs, has_diff, n_L, nested_layers)
     取最简者；输出与生产 chosen 的对比，供 Shadow 统计使用。

学术诚实性：
  · ΔBIC 只能说明「更简单的模型在 BIC 意义下是否够用」，不等于物理拓扑；
  · 「可辨识性」是统计判据（rel_se / 共线告警 / 多起点一致），不能证明
    真实机理；所有结论只在当前谱与当前候选池内成立。
"""
from __future__ import annotations

import math
import re

SHADOW_DBIC = 6.0        # 与 fit_decide.STATE_EQUIV_DBIC 一致的近优等价门槛
SUPPORT_DBIC = 6.0       # 「新增结构有实质证据」的 ΔBIC 最低支持强度
SE_WARN = 0.5            # rel_se > 50% 视为弱可辨识告警
SE_SEVERE = 1.0          # rel_se > 100% 视为参数不可辨识

_T_MODELS = {
    'T01_R': dict(arcs=0),
    'T02_RC': dict(arcs=1, ideal_c=True),
    'T03_RQ': dict(arcs=1),
    'T04_RQ_W': dict(arcs=1, diff='W'),
    'T05_RQ_Wo': dict(arcs=1, diff='Wo'),
    'T06_RQ_L': dict(arcs=1, n_L=1),
    'T07_R_RQ': dict(arcs=1, special='series_R'),
    'T08_2RQ': dict(arcs=2),
    'T09_3RQ': dict(arcs=3),
    'T10_2RQ_W': dict(arcs=2, diff='W'),
    'T11_2RQ_Wo': dict(arcs=2, diff='Wo'),
    'T12_RQ_C': dict(arcs=1, special='series_C'),
    'T13_L_RQ': dict(arcs=1, n_L=1, special='series_L'),
    'T14_RQ_RC': dict(arcs=2, ideal_c=True),
    'T15_bmdrt_adr': dict(arcs=1, n_L=1, layers=1, special='adr'),
    'T16_bmdrt_nested2': dict(arcs=2, n_L=1, layers=2, nested=True),
    'T17_bmdrt_nested1': dict(arcs=1, n_L=1, layers=1, nested=True),
    'T18_bmdrt_nested3': dict(arcs=3, n_L=1, layers=3, nested=True),
    'M1_Rs_RctCPE': dict(arcs=1),
    'M3_arc_W': dict(arcs=1, diff='W'),
    'M4_arc_Wo': dict(arcs=1, diff='Wo'),
}

_P_MODELS = {
    'P-3branch': dict(arcs=2, n_L=1, branches=3, special='3branch'),
    'P-ads': dict(arcs=2, n_L=1, layers=1, branches=3, nested=True, special='ads'),
    'P-4branch': dict(arcs=2, n_L=2, ideal_c=True, branches=4, special='4branch'),
    'P-arcRL': dict(arcs=2, n_L=1),
    'P-3arcRL': dict(arcs=3, n_L=1),
    'P-RW': dict(arcs=0, diff='W', special='series_only'),
    'P-arcRL1': dict(arcs=1, n_L=1),
    'P-2arc-LR': dict(arcs=2, n_L=1),
    'P-arcRL-mix': dict(arcs=2, n_L=1, layers=1, nested=True),
    'P-2arc-Win': dict(arcs=2, diff='W', diff_locus='arc', special='arcW_x2'),
    'P-par2-W': dict(arcs=3, diff='W', ideal_c=True, branches=3, special='par2'),
    'P-arcLpar': dict(arcs=1, n_L=1, layers=1, nested=True),
}

# 手工归约关系：(复杂模型, 更简模型, relation, kind)
#   strict      固定参数到边界即可精确得到子模型（L=0、σ=0 等）
#   limit       尾型极限（tanh/coth 尾长→∞ 退化为半无限 W）
#   boundary    边界特化（CPE→理想 C，n=1）
#   topological 拓扑降阶（去掉一档弧/一层/一支路），不是严格参数子集
_MANUAL_REDUCTIONS = [
    ('T04_RQ_W', 'T03_RQ', 'drop_diffusion', 'strict'),
    ('T05_RQ_Wo', 'T03_RQ', 'drop_diffusion', 'strict'),
    ('T05_RQ_Wo', 'T04_RQ_W', 'tail_limit', 'limit'),
    ('T06_RQ_L', 'T03_RQ', 'drop_L', 'strict'),
    ('T08_2RQ', 'T03_RQ', 'drop_arc', 'topological'),
    ('T09_3RQ', 'T08_2RQ', 'drop_arc', 'topological'),
    ('T10_2RQ_W', 'T08_2RQ', 'drop_diffusion', 'strict'),
    ('T10_2RQ_W', 'T04_RQ_W', 'drop_arc', 'topological'),
    ('T11_2RQ_Wo', 'T10_2RQ_W', 'tail_limit', 'limit'),
    ('T11_2RQ_Wo', 'T08_2RQ', 'drop_diffusion', 'strict'),
    ('T14_RQ_RC', 'T03_RQ', 'drop_ideal_arc', 'topological'),
    ('T18_bmdrt_nested3', 'T16_bmdrt_nested2', 'reduce_layers', 'topological'),
    ('P-3arcRL', 'P-arcRL', 'drop_arc', 'topological'),
]

_FAMILIES = ('V', 'X', 'N', 'P', 'T', 'M')


def _family_of(name):
    if name.startswith('V-'):
        return 'V'
    if name.startswith('X-'):
        return 'X'
    if name.startswith('N-'):
        return 'N'
    if name.startswith('P-'):
        return 'P'
    if name.startswith('T'):
        return 'T'
    if name.startswith('M'):
        return 'M'
    return 'other'


def _describe(name, nparam=None):
    """单个模型的结构化复杂度描述（不依赖 fit_models 是否已加载）。"""
    fam = _family_of(name)
    d = dict(
        name=name, family=fam, nparam=nparam,
        n_arcs=0, diffusion=None, diff_locus=None, n_L=0,
        ideal_c=False, nested_layers=0, nested=False, branches=None,
        topology=fam, special='',
    )
    m = re.match(r'^V-K(\d+)-(ZARC|RC)(?:-(Ws|Wo|W))?(?:-L)?$', name)
    if m:
        k, arc, diff = int(m.group(1)), m.group(2), m.group(3)
        d.update(n_arcs=k, diffusion=diff, n_L=int(name.endswith('-L')),
                 ideal_c=(arc == 'RC'), topology='V-series')
        return d
    m = re.match(r'^X-(PALL|QSER|RSER)-K(\d+)-ZARC-(Ws|Wo|W)$', name)
    if m:
        topo, k, diff = m.group(1), int(m.group(2)), m.group(3)
        d.update(n_arcs=k, diffusion=diff, topology='X-' + topo,
                 special='x_tail_' + topo.lower())
        return d
    m = re.match(r'^N-nested(\d+)-(W|Ws|Wo|Qb|R)$', name)
    if m:
        lay, tail = int(m.group(1)), m.group(2)
        diff = tail if tail in ('W', 'Ws', 'Wo') else None
        d.update(n_arcs=lay, diffusion=diff,
                 diff_locus=('arc' if diff else None),
                 nested_layers=lay, nested=True, topology='N-nested',
                 special=('inner_CPE' if tail == 'Qb' else
                          ('inner_R' if tail == 'R' else '')))
        return d
    if name in _T_MODELS:
        s = _T_MODELS[name]
        d.update(n_arcs=s.get('arcs', 0), diffusion=s.get('diff'),
                 n_L=s.get('n_L', 0), ideal_c=bool(s.get('ideal_c')),
                 nested_layers=s.get('layers', 0),
                 nested=bool(s.get('nested')), special=s.get('special', ''),
                 topology='T')
        return d
    if name in _P_MODELS:
        s = _P_MODELS[name]
        d.update(n_arcs=s.get('arcs', 0), diffusion=s.get('diff'),
                 diff_locus=s.get('diff_locus'), n_L=s.get('n_L', 0),
                 ideal_c=bool(s.get('ideal_c')),
                 nested_layers=s.get('layers', 0), nested=bool(s.get('nested')),
                 branches=s.get('branches'), special=s.get('special', ''),
                 topology='P-' + name.split('-')[1] if '-' in name else 'P')
        return d
    return d


def _structural_load(d):
    """结构负载：结构元件数量的粗略计数（1 弧=1，扩散=1，感抗=1）。"""
    return int(d.get('n_arcs') or 0) + \
        (1 if d.get('diffusion') else 0) + int(d.get('n_L') or 0)


def _diff_rank(diff):
    # 同 nparam 时，半无限 W 排在最前（最简单），Ws/Wo 含附加时间常数
    return {None: 0, 'W': 1, 'Ws': 2, 'Wo': 2}.get(diff, 1)


def _build_reductions(models):
    """生成结构归约关系表（只列出确实存在于模型库中的更简模型）。"""
    rel = {m: [] for m in models}

    def add(a, b, rk, kind):
        if a in models and b in models and a != b and a in rel:
            item = dict(model=b, relation=rk, kind=kind)
            if item not in rel[a]:
                rel[a].append(item)

    for m in models:
        # drop -L
        if m.endswith('-L'):
            add(m, m[:-2], 'drop_L', 'strict')
        # tail drop / tail limit（V 与 X）
        mm = re.match(r'^(V-K\d+-ZARC|X-(?:PALL|QSER|RSER)-K\d+-ZARC)(-(Ws|Wo|W))?(.*)$', m)
        if mm:
            base, tail, suff = mm.group(1), mm.group(3), mm.group(4) or ''
            if tail:
                add(m, base + suff, 'drop_diffusion', 'strict')
                if tail in ('Ws', 'Wo'):
                    add(m, base + '-W' + suff, 'tail_limit', 'limit')
        # K -> K-1（V 与 X）
        mk = re.match(r'^(V-)K(\d+)(.*)$', m)
        if mk and int(mk.group(2)) > 1:
            k = int(mk.group(2))
            for k2 in range(1, k):
                cand = '%sK%d%s' % (mk.group(1), k2, mk.group(3))
                add(m, cand, 'drop_arc', 'topological')
        mk = re.match(r'^(X-(?:PALL|QSER|RSER)-)K(\d+)(.*)$', m)
        if mk and int(mk.group(2)) > 1:
            k = int(mk.group(2))
            for k2 in range(1, k):
                cand = '%sK%d%s' % (mk.group(1), k2, mk.group(3))
                add(m, cand, 'drop_arc', 'topological')
        # ZARC -> RC（CPE 指数到 n=1 的边界特化；V-K1/K2 池里有 RC）
        if m.startswith('V-K') and '-ZARC' in m and m.endswith('-ZARC'):
            rc = m.replace('-ZARC', '-RC')
            add(m, rc, 'ideal_c_boundary', 'boundary')
    for a, b, rk, kind in _MANUAL_REDUCTIONS:
        add(a, b, rk, kind)
    return rel


_CACHE = {}


def tables():
    """返回 {'models': {name: desc}, 'reductions': {name: [{model,relation,kind}]}}。"""
    if _CACHE:
        return _CACHE
    import fit_models as fm
    models = {}
    for m, md in fm.MODELS.items():
        models[m] = _describe(m, nparam=md.get('nparam'))
    red = _build_reductions(models)
    _CACHE.update(models=models, reductions=red)
    return _CACHE


def describe(name):
    return tables()['models'].get(name)


def reductions_of(name):
    return list(tables()['reductions'].get(name) or [])


def parsimony_key(name):
    """简约排序键：参数少 → 结构负载低 → 弧少 → 尾简单 → 无 L → 不嵌套。"""
    d = describe(name)
    if not d:
        return (10 ** 6, 10 ** 6, 10 ** 6, 9, 9, 9, name)
    return (d.get('nparam') if d.get('nparam') is not None else 10 ** 5,
            _structural_load(d), int(d.get('n_arcs') or 0),
            _diff_rank(d.get('diffusion')), int(d.get('n_L') or 0),
            int(d.get('nested_layers') or 0), name)


def _complexity6(name):
    k = parsimony_key(name)
    return tuple(k[:6])


def _finite(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _adm_from(dec, fits, gates):
    """可采纳集合：无 gates.hard 且 BIC 有限；优先用 dec['admissible']。"""
    adm = dec.get('admissible') if isinstance(dec, dict) else None
    if isinstance(adm, (list, tuple)) and adm:
        return [m for m in adm if m in fits and _finite(fits[m].get('bic')) is not None]
    out = []
    for m in fits:
        g = gates.get(m) if isinstance(gates, dict) else None
        hard = (g or {}).get('hard') or []
        if not hard and _finite(fits[m].get('bic')) is not None:
            out.append(m)
    out.sort(key=lambda m: fits[m]['bic'])
    return out


def _identifiability(ft, gate):
    """从单模型拟合结果抽取可辨识性结构化标记（只读）。"""
    ft = ft or {}
    gate = gate or {}
    rel = ft.get('rel_se') or {}
    vals = [_finite(v) for v in rel.values()]
    vals = [v for v in vals if v is not None]
    rel_max = max(vals) if vals else None
    warn = [str(x) for x in (gate.get('warn') or [])]
    hard = [str(x) for x in (gate.get('hard') or [])]
    joined = ' | '.join(warn + hard)
    flags = dict(
        se_gt_50pct=bool(rel_max is not None and rel_max > SE_WARN),
        se_gt_100pct=bool(rel_max is not None and rel_max > SE_SEVERE),
        strong_corr=('参数强相关' in joined),
        near_opt_multi=('近优多解' in joined),
        multi_start_unstable=(('多起点不一致' in joined) or ('多起点不稳' in joined)),
        ill_conditioned=('条件数' in joined),
        ci_outside=bool(any(ft.get('ci_outside') or [])),
        q_bound=bool(ft.get('q_bound')),
    )
    severe = any(flags[k] for k in
                 ('se_gt_100pct', 'strong_corr', 'near_opt_multi',
                  'multi_start_unstable'))
    caution = any(flags[k] for k in
                  ('se_gt_50pct', 'ill_conditioned', 'ci_outside', 'q_bound'))
    return dict(
        flags=flags,
        rel_se_max=(round(rel_max, 4) if rel_max is not None else None),
        n_warn=len(warn), n_hard=len(hard),
        severe=bool(severe),
        caution=bool(caution),
        warnings=warn[:6], hard=hard[:6],
    )


def admission(fits, gates, model, admissible):
    """新增结构准入证据：复杂模型相对更简可采纳候选的 ΔBIC 与可辨识性。"""
    if not model or model not in (fits or {}):
        return dict(model=model, available=False, evidence='missing')
    ft = fits.get(model) or {}
    bic = _finite(ft.get('bic'))
    desc = describe(model) or dict(nparam=None)
    key = _complexity6(model) if desc else None
    adm = [m for m in (admissible or []) if m in fits and _finite(fits[m].get('bic')) is not None]
    simpler = []
    if key is not None:
        for m in adm:
            if m == model:
                continue
            km = _complexity6(m)
            if km < key:
                simpler.append(m)
    best_simpler = None
    if simpler:
        best_simpler = min(simpler, key=lambda m: fits[m]['bic'])
    delta = None
    if bic is not None and best_simpler is not None:
        delta = round(bic - float(fits[best_simpler]['bic']), 3)
    # 直接结构归约候选（更可解释）
    direct = []
    red = {r['model']: r for r in reductions_of(model)} if desc else {}
    for m in adm:
        if m in red:
            direct.append(dict(
                model=m, relation=red[m]['relation'], kind=red[m]['kind'],
                delta_bic=round(bic - float(fits[m]['bic']), 3),
                rwp_w=_finite((fits[m] or {}).get('rwp_w')),
            ))
    direct.sort(key=lambda r: r['delta_bic'])
    if delta is None:
        evidence = 'only_admissible'
    elif delta <= -SUPPORT_DBIC:
        evidence = 'supported'
    elif delta < SUPPORT_DBIC:
        evidence = 'indistinguishable'
    else:
        evidence = 'contradicted'
    idt = _identifiability(ft, (gates or {}).get(model))
    return dict(
        model=model,
        available=True,
        nparam=desc.get('nparam'),
        structural_load=_structural_load(desc) if desc else None,
        n_arcs=desc.get('n_arcs'),
        diffusion=desc.get('diffusion'),
        n_L=desc.get('n_L'),
        ideal_c=desc.get('ideal_c'),
        nested_layers=desc.get('nested_layers'),
        bic=bic,
        best_simpler=best_simpler,
        best_simpler_bic=(_finite(fits[best_simpler]['bic'])
                          if best_simpler else None),
        delta_bic_vs_simpler=delta,
        evidence=evidence,
        direct_reductions=direct,
        identifiability=idt,
        severe_identifiability=bool(idt['severe']),
        identifiability_caution=bool(idt.get('caution')),
    )


def shadow_decision(dec, fits):
    """Shadow 复杂度受控推荐（只读；不改生产 dec）。"""
    dec = dec or {}
    fits = fits or {}
    gates = dec.get('gates') if isinstance(dec.get('gates'), dict) else {}
    # 生产 chosen 为空（C/D 态或全被硬门剔除）时必须保持空——不能拿 winner
    # （BIC 最优但被剔除的诊断模型）当 chosen 做准入评估。
    prod = dec['chosen'] if 'chosen' in dec else dec.get('winner')
    adm = _adm_from(dec, fits, gates)
    out = dict(
        prod_chosen=prod,
        prod_state=dec.get('state'),
        n_admissible=len(adm),
        admissible=adm,
        best_bic=None, best_model=None,
        tie_n=0, shadow_chosen=None,
        shadow_changed=False, shadow_change_kind=None,
        shadow_rwp_w=None, prod_rwp_w=None,
        admission=None,
    )
    if not adm:
        if prod and prod in fits:
            out['admission'] = admission(fits, gates, prod, adm)
        return out
    adm_sorted = sorted(adm, key=lambda m: fits[m]['bic'])
    best = adm_sorted[0]
    best_bic = float(fits[best]['bic'])
    out['best_model'] = best
    out['best_bic'] = round(best_bic, 3)
    tie = [m for m in adm if float(fits[m]['bic']) - best_bic < SHADOW_DBIC]
    out['tie_n'] = len(tie)
    shadow = min(tie, key=parsimony_key)
    out['shadow_chosen'] = shadow
    out['shadow_rwp_w'] = _finite(fits[shadow].get('rwp_w'))
    if prod and prod in fits:
        out['prod_rwp_w'] = _finite(fits[prod].get('rwp_w'))
    if prod is None:
        out['shadow_changed'] = True
        out['shadow_change_kind'] = 'prod_none'
    elif shadow != prod:
        out['shadow_changed'] = True
        ks, kp = _complexity6(shadow), _complexity6(prod)
        # 只有「参数更少」或（同参数时）结构负载更低才算严格降维；
        # 同参数同负载、只是尾型/弧数/嵌套分布不同的互换是等价复杂度候选
        # （例如 T17_bmdrt_nested1 与 P-arcLpar 是同一网络的不同参数化）。
        if ks[0] < kp[0] or (ks[0] == kp[0] and ks[1] < kp[1]):
            out['shadow_change_kind'] = 'strict_simpler'
        elif ks[0] == kp[0] and ks[1] == kp[1]:
            out['shadow_change_kind'] = 'complexity_equivalent_alt'
        else:
            out['shadow_change_kind'] = 'other_alt'
    out['admission'] = admission(fits, gates, prod or shadow, adm)
    # 同时也给出 shadow 推荐自身的准入证据（便于复核推荐是否也站得住）
    if prod and shadow != prod:
        out['shadow_admission'] = admission(fits, gates, shadow, adm)
    return out
