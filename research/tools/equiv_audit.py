# -*- coding: utf-8 -*-
"""Q12/Q13：模型库结构等价（数学同构）审计（2027-01-01）。

口径（专家评审 Q12/Q13）：
  · structural_equivalence：按电路图结构（串联/并联结合律 + 交换律）归一；
    ARC/RC/CPE 展开；RL 宏展开为 (R|L) 并联（参数化不同，仅结构等价）；
    Qw 与 Q 视为同一阻抗族（窗口幅值参数化，参数重标定）。
  · 参数域等价（bound 范围/参数映射）单独记录、不自动折叠：结构相同但参数域
    不同的对子只给「别名 + 参数转换」，写入报告供人工确认。
  · 真值电路（synth_140 的 14 条）同步映射到库内精确结构匹配，用来区分
    「库缺口」与「拟合/门禁问题」。

本脚本纯结构解析，不拟合、不跑测试。输出：
  research/synth_bank/equiv_audit.json
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app'),
           str(ROOT / 'research' / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

OUT = ROOT / 'research' / 'synth_bank' / 'equiv_audit.json'

# 元素归一：Qw 与 Q 同族（参数重标定）；RL 展成 (R|L) 并联；其余保持
_ELEM_NORM = {'Qw': 'Q'}


def _elem(name):
    return _ELEM_NORM.get(name, name)


def _canon(node):
    """ls_topo.Node → 规范结构树（tuple）。串联/并联拍平并按规范串排序。"""
    if node.kind == 'elem':
        if node.elem == 'RL':
            # RL 宏 = R∥L（参数 R,τ；L=τ·R），结构上等价于并联 R 与 L
            return ('parallel', tuple(sorted([('elem', 'R'), ('elem', 'L')])))
        return ('elem', _elem(node.elem))
    kids = []
    for c in node.children or []:
        cc = _canon(c)
        if cc[0] == node.kind:
            kids.extend(cc[1])
        else:
            kids.append(cc)
    kids.sort(key=repr)
    return (node.kind, tuple(kids))


def _fmt(node):
    if node[0] == 'elem':
        return node[1]
    if node[0] == 'parallel':
        parts = [(_fmt(c) if c[0] == 'elem' else '(' + _fmt(c) + ')')
                 for c in node[1]]
        return '|'.join(parts)
    # series
    parts = []
    for c in node[1]:
        t = _fmt(c)
        if c[0] == 'parallel':
            t = '(' + t + ')'
        parts.append(t)
    return '+'.join(parts)


def _bounds_repr(md):
    b = md.get('bounds')
    if callable(b):
        return 'dynamic'
    try:
        lo, hi = b
        return {'lo': [float(x) for x in lo], 'hi': [float(x) for x in hi]}
    except Exception:
        return None


def canonical_of(spec):
    import ls_topo
    root = ls_topo.parse(str(spec))
    c = _canon(root)
    return _fmt(c), repr(c)


def _truth_circuits():
    import synth_bank as sb
    out = {}
    for key, spec, desc, lmode in sb.CIRCUITS:
        out[key] = dict(spec=spec, desc=desc, l_mode=lmode)
    return out


def audit():
    import fit_models as fm
    import model_registry as mr
    U = list(mr.universe())
    names = sorted(fm.MODELS)
    by_canon = defaultdict(list)
    info = {}
    for m in names:
        md = fm.MODELS[m]
        spec = md.get('spec') or md.get('circuit') or ''
        if not spec:
            continue
        try:
            cstr, crepr = canonical_of(spec)
        except Exception as e:
            info[m] = dict(error=f'{type(e).__name__}: {e}')
            continue
        by_canon[crepr].append(m)
        info[m] = dict(
            circuit=spec, canonical=cstr,
            param_names=list(md.get('param_names') or []),
            nparam=md.get('nparam', len(md.get('param_names') or [])),
            bounds=_bounds_repr(md),
            equivalent_of=md.get('equivalent_of'),
            in_universe=(m in U),
            family=md.get('family'))
    groups = []
    for crepr, ms in by_canon.items():
        if len(ms) < 2:
            continue
        # 参数域快速比较：nparam / 静态 bounds 数值多重集（仅提示，不自动折叠）
        ns = sorted(ms)
        np_same = len({info[m]['nparam'] for m in ns}) == 1
        b_sigs = set()
        for m in ns:
            b = info[m]['bounds']
            b_sigs.add(repr(b))
        groups.append(dict(
            canonical=info[ns[0]]['canonical'],
            models=ns,
            in_universe=[m for m in ns if m in U],
            nparam={m: info[m]['nparam'] for m in ns},
            nparam_same=bool(np_same),
            param_names={m: info[m]['param_names'] for m in ns},
            bounds_same=(len(b_sigs) == 1),
            bounds={m: info[m]['bounds'] for m in ns},
            equivalent_of={m: info[m]['equivalent_of'] for m in ns
                           if info[m]['equivalent_of']},
        ))
    groups.sort(key=lambda g: (-len(g['models']), g['canonical']))

    # 真值电路 → 库精确结构匹配
    truth = _truth_circuits()
    tm = {}
    exact, gap = [], []
    for key, t in truth.items():
        cstr, crepr = canonical_of(t['spec'])
        hits = by_canon.get(crepr, [])
        tm[key] = dict(spec=t['spec'], canonical=cstr,
                       library_matches=sorted(hits),
                       in_universe=sorted(m for m in hits if m in U))
        (exact if hits else gap).append(key)

    # X-RSER-K1 / N-nested1 参数域对照（结构同组内）
    notes = [
        'Qw 与 Q 按同一阻抗族归一（窗口幅值参数化 Qw 已含 w_ref 重标定）；'
        '若参数域/窗口参考不同，需按参数转换处理，不能只凭结构折叠。',
        'RL 宏按 (R|L) 并联展开：与显式 R,L 并联同结构，但参数化为 (R,τ)，'
        '映射到 (R,L) 需 L=τ·R 并核对边界。',
        '边界（bounds）动态模型（V-K*/X-*）无法静态比较，参数域等价须人工复核。',
    ]
    out = dict(
        meta=dict(
            generated='2027-01-01', script='research/tools/equiv_audit.py',
            models_total=len(names), universe_n=len(U),
            note='structural_equivalence = 串联/并联结合律+交换律归一；'
                 '参数域等价需单独人工确认'),
        canonical_rules=notes,
        duplicate_groups=groups,
        truth_circuits=tm,
        truth_exact=exact,
        truth_gap=gap,
    )
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    return out


if __name__ == '__main__':
    res = audit()
    print('models', res['meta']['models_total'], 'universe', res['meta']['universe_n'])
    print('duplicate groups', len(res['duplicate_groups']))
    for g in res['duplicate_groups']:
        print(' ', g['canonical'], '->', g['models'],
              'in_universe', g['in_universe'], 'nparam_same', g['nparam_same'],
              'bounds_same', g['bounds_same'])
    print('truth exact', res['truth_exact'])
    print('truth gap', res['truth_gap'])
