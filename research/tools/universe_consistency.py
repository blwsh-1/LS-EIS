# -*- coding: utf-8 -*-
"""universe/注册表一致性检查（2027-01-01，纯静态，不拟合）。

检查项：
  1. universe(U0) 去重、均在 MODELS、无已登记别名（equivalent_of）；
  2. equivalent_of 目标存在且 canonical() 幂等；
  3. universe 内结构等价重复（读 equiv_audit.json）告警；
  4. MODELS 中非别名却不在 universe 的模型清单（区分历史模板/未入族）。
输出：research/synth_bank/universe_consistency.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

OUT = ROOT / 'research' / 'synth_bank' / 'universe_consistency.json'


def check():
    import fit_models as fm
    import model_registry as mr
    U = mr.universe()
    issues, warns = [], []
    if len(U) != len(set(U)):
        issues.append('universe 有重复项')
    missing = [m for m in U if m not in fm.MODELS]
    if missing:
        issues.append(f'universe 中不在 MODELS: {missing}')
    aliases_in_u = [m for m in U if mr.is_alias(m)]
    if aliases_in_u:
        issues.append(f'universe 含已登记别名: {aliases_in_u}')
    bad_eq = []
    for m, md in fm.MODELS.items():
        eq = md.get('equivalent_of') if isinstance(md, dict) else None
        if eq and eq not in fm.MODELS:
            bad_eq.append((m, eq))
    if bad_eq:
        issues.append(f'equivalent_of 指向不存在模型: {bad_eq}')
    non_idem = [m for m in fm.MODELS if mr.canonical(mr.canonical(m)) != mr.canonical(m)]
    if non_idem:
        issues.append(f'canonical 非幂等: {non_idem[:8]}')
    # 结构等价重复（universe 内）
    dup_u = []
    try:
        d = json.load(open(ROOT / 'research' / 'synth_bank' / 'equiv_audit.json',
                           encoding='utf-8'))
        for g in d.get('duplicate_groups') or []:
            iu = [m for m in (g.get('in_universe') or [])
                  if m in U]
            if len(iu) > 1:
                dup_u.append(dict(canonical=g.get('canonical'), models=iu,
                                  bounds_same=g.get('bounds_same')))
    except Exception as e:
        warns.append(f'读取 equiv_audit.json 失败: {e}')
    if dup_u:
        warns.append(f'universe 内存在未折叠结构重复 {len(dup_u)} 组: '
                     f'{[g["models"] for g in dup_u]}')
    # 非别名、不在 universe 的模型
    excluded = sorted(m for m in fm.MODELS
                      if m not in set(U) and not mr.is_alias(m))
    excluded_family = sorted(
        m for m in excluded
        if (fm.MODELS.get(m) or {}).get('family') in ('V', 'NA', 'P', 'X'))
    if excluded_family:
        warns.append(f'有族属但不在 universe 的模型 {len(excluded_family)} 个: '
                     f'{excluded_family}')
    res = dict(
        meta=dict(generated='2027-01-01', universe_id=mr.universe_id(),
                  universe_n=len(U), models_n=len(fm.MODELS),
                  ok=not issues),
        issues=issues, warnings=warns,
        duplicate_groups_in_universe=dup_u,
        excluded_non_alias_n=len(excluded),
        excluded_non_alias_family=excluded_family,
    )
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1),
                   encoding='utf-8')
    return res


if __name__ == '__main__':
    r = check()
    print(json.dumps(r['meta'], ensure_ascii=False))
    print('issues', r['issues'])
    print('warnings', r['warnings'])
    print('excluded_non_alias_family', r['excluded_non_alias_family'])
