# -*- coding: utf-8 -*-
"""
注册混合 RC/ZARC 模型
支持 K=2 的部分降维
"""
import sys
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))

import re
import numpy as np
from circuit_builder import build_circuit
import fit_engine as fe


def _register_mixed_vk(models, K=2):
    """注册 K 弧的混合 RC/ZARC 模型。

    对于 K=2，支持：
    - V-K2-RC-ZARC: 第一条弧是 RC，第二条是 ZARC
    - V-K2-ZARC-RC: 第一条弧是 ZARC，第二条是 RC

    不支持全 RC（V-K2-RC 已存在）和全 ZARC（V-K2-ZARC 已存在）。
    """
    made = []

    if K < 2:
        return made

    # 生成所有混合组合（排除全 RC 和全 ZARC）
    for mask in range(1, 2**K - 1):  # 排除 0 (全ZARC) 和 2^K-1 (全RC)
        # mask 的每一位表示一条弧：0=ZARC, 1=RC
        arc_types = []
        for i in range(K):
            if mask & (1 << i):
                arc_types.append('RC')
            else:
                arc_types.append('ZARC')

        # 构建电路串
        circuit_parts = ['R']  # Rs
        for arc_type in arc_types:
            if arc_type == 'RC':
                circuit_parts.append('(R|C)')
            else:
                circuit_parts.append('ARC')

        circuit = ' + '.join(circuit_parts)

        # 构建模型名
        arc_str = '-'.join(arc_types)
        model_name = f'V-K{K}-{arc_str}'

        # 构建描述
        desc_parts = ['Rs']
        for i, arc_type in enumerate(arc_types, 1):
            if arc_type == 'RC':
                desc_parts.append(f'1×R‖C')
            else:
                desc_parts.append(f'1×R‖CPE')
        desc = ' + '.join(desc_parts)

        # 构建模型
        try:
            md = build_circuit(circuit, desc)
            md['circuit'] = circuit
            md['K'] = K
            md['diffusion'] = None
            md['with_L'] = False

            # 注册
            models[model_name] = md
            made.append(model_name)

            print(f"✓ 注册混合模型: {model_name}")
            print(f"  电路: {circuit}")
            print(f"  参数: {md['param_names']}")
            print(f"  参数数量: {md['nparam']}")

        except Exception as e:
            print(f"✗ 注册失败 {model_name}: {e}")

    return made


def test_mixed_models():
    """测试混合模型注册。"""

    print("="*80)
    print("测试混合模型注册")
    print("="*80)

    # 注册 K=2 的混合模型
    print("\n注册 K=2 混合模型...")
    made = _register_mixed_vk(fe.MODELS, K=2)

    print(f"\n共注册 {len(made)} 个混合模型")

    # 验证模型
    print("\n验证注册的模型...")
    for name in made:
        if name in fe.MODELS:
            md = fe.MODELS[name]
            print(f"  ✓ {name}: {md['nparam']} 参数")
        else:
            print(f"  ✗ {name}: 未找到")


if __name__ == '__main__':
    test_mixed_models()