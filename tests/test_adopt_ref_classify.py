# -*- coding: utf-8 -*-
"""S2 参考分类工具（adopt_ref_classify.classify）的细类映射测试。"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / 'research' / 'tools'), str(_ROOT / 'app' / 'panel'),
           str(_ROOT / 'app')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import adopt_ref_classify as arc   # noqa: E402


def test_classify_hard_flag_categories():
    c, fine = arc.classify(['Rs 偏差 -100.0% >25%',
                            '多起点不稳（最优起点占比 0.25）'])
    assert fine == {'rsdev', 'unstable'} and c == {'A'}
    c, fine = arc.classify(['R1 贴上界（电阻支路退化为开路/纯电抗）',
                            'CPE 指数贴界'])
    assert fine == {'bound'} and c == {'A'}
    c, fine = arc.classify(['R3 标准误 ±263%（该电阻不可辨识）',
                            '弧尾外推（最慢过程峰位 0.000137 Hz < f_min/2）'])
    assert fine == {'se', 'tail'} and c == {'B'}
    c, fine = arc.classify(['R3 贴上界（…）', 'R3 标准误 ±263%（…）',
                            '弧尾外推（…）'])
    assert c == {'A', 'B'} and fine == {'bound', 'se', 'tail'}
    c, fine = arc.classify([])
    assert c == set() and fine == set()
    # 未识别原因归 B（保守：不剔除）
    c, fine = arc.classify(['某种未知硬门'])
    assert c == {'B'} and fine == {'other'}
    # 规则口径：broad 含 bound，unstable_noconv 不含
    assert 'bound' in arc.RULES['broad']
    assert arc.RULES['unstable_noconv'] == ('unstable', 'noconv')
    assert arc.RULES['unstable_rsdev'] == ('unstable', 'noconv', 'rsdev')
