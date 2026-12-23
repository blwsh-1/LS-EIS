# -*- coding: utf-8 -*-
"""P9 交付：把早停相关实现按块导出成可读源码摘录（带原始行号）。

输出：delivery/P9_2026-12-23/03_early_stop_code/fit_route_p9_blocks.py.txt
只读，不改生产代码。行号对应 Stage C 提交前的 app/panel/fit_route.py（1242 行，
含 Stage B 哨兵/竞争报告与 P3 软证据）。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DELIV = 'P9_2026-12-23'   # Stage C 交付目录（不覆盖 P9_2026-12-21 历史快照）
OUT = (ROOT / 'delivery' / DELIV / '03_early_stop_code'
       / 'fit_route_p9_blocks.py.txt')

BLOCKS = [
    ('常量与开关（POLICY / K_MULT / VETO_* / EARLY_STOP_* / HF_PHASE_* / 哨兵）', 49, 97),
    ('series_l_evidence（P3 软证据分级，仅元数据）', 367, 399),
    ('escalation_pool（兼容包装）', 593, 637),
    ('escalation_batches（批次划分：核心 13 + 哨兵 3 / 低优先级 4）', 640, 693),
    ('need_escalate（决策表）', 696, 782),
    ('_first_rwp + _competition_report（竞争报告）', 797, 867),
    ('early_stop_check（早停六条件 + stopped_by）', 870, 985),
    ('_scaled_progress + fit_spectrum_auto（主流程 + search_scope/unrun_models）', 988, 1242),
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
