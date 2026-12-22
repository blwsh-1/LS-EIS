# -*- coding: utf-8 -*-
"""P9 交付：把早停相关实现按块导出成可读源码摘录（带原始行号）。

输出：delivery/P9_2026-12-21/03_early_stop_code/fit_route_p9_blocks.py.txt
只读，不改生产代码。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = (ROOT / 'delivery' / 'P9_2026-12-21' / '03_early_stop_code'
       / 'fit_route_p9_blocks.py.txt')

BLOCKS = [
    ('常量与开关（POLICY / K_MULT / VETO_* / EARLY_STOP_*）', 49, 63),
    ('escalation_pool（兼容包装）', 478, 498),
    ('escalation_batches（批次划分）', 500, 544),
    ('need_escalate（决策表）', 546, 612),
    ('_first_rwp + early_stop_check（早停五条件）', 627, 716),
    ('fit_spectrum_auto（主流程）', 719, 917),
]


def main():
    src = (ROOT / 'app' / 'panel' / 'fit_route.py').read_text(
        encoding='utf-8').splitlines()
    out = ['# P9 早停实现源码摘录（自 app/panel/fit_route.py，'
           '行号为该文件原始行号）', '',
           '> 自动生成：`python research/tools/p9_export_code.py`。'
           '与仓库当前工作区的 fit_route.py 逐行一致。', '']
    for t, a, b in BLOCKS:
        out.append(f'## {t}  (L{a}–L{b})')
        out.append('')
        out.append('```python')
        out.extend(src[a - 1:b])
        out.append('```')
        out.append('')
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text('\n'.join(out), encoding='utf-8')
    print('wrote', OUT, len('\n'.join(out)), 'chars')


if __name__ == '__main__':
    main()
