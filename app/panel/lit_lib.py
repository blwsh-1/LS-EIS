# -*- coding: utf-8 -*-
"""并列骨架（P 族）：一个节点上挂 n 条支路，支路内部还能再嵌套。

为什么单独一层：三种骨架里，
  · S 串联  —— `R + Σ[弧] + [扩散] + [L]`，V 族就是它；
  · N 嵌套  —— `R + (Q | (R + (Q | (R + …))))`，n/a 族的生成器就是它；
  · P 并列  —— `R + (支路₁ | … | 支路ₙ)`，支路内可再嵌套。
V 和 N 都只允许「一个节点两条支路」（Q 与 R+下一层），画不出「同一节点挂
三条以上支路」这种文献里很常见的画法。`adr`（T15）是最简的 P：三条平坦支路；
这里补的是「支路里还能再嵌套」的那一档。

实测（9 条文献电路合成谱，0.3% 噪声）：
  · 三支路 `R+(Q|(R+(Q|R))|(R+L))`       → 本库 0.288%，S/N 只能退化到 0.292%
  · 吸附   `R+(Q|(R+(Q|R|(R+L))))`       → 本库 0.307%，S 完全画不出
  · 四支路 `R+(C|((C|R)+R)|(R+L)|(R+L))` → 本库 0.290%，S 退化到 1.73%
S/N 之所以在头一条上「残差也还行」，是因为串联 R+L 支路的感抗在窗口里被同
节点的 CPE 短路了——数据里没有那个特征，模型退化到更简形状。拓扑上只有 P
能表达，解释机制时必须分清这两件事。

命名 P-<形状>，family='P'。`custom=True`（build_circuit 自带）让 decide 按
自定义拓扑处理：Rs 用高频实部比、参数贴界时告警。
"""

# (模型名, 电路串, 显示名, 出处)
P_CONFIGS = [
    ('P-3branch', 'R+(Q|(R+(Q|R))|(R+L))',
     '三支路：弧 + 弧 + 感抗', 'PPT 第9页 / ZView 常见画法'),
    ('P-ads',     'R+(Q|(R+(Q|R|(R+L))))',
     '吸附模型（三支路内嵌）', 'PPT 第8页 图B'),
    ('P-4branch', 'R+(C|((C|R)+R)|(R+L)|(R+L))',
     '四支路（两段感抗）', 'PPT 第10页 三弧 + 双感抗'),
]


def register_p(models, build_circuit):
    """把 P_CONFIGS 注册进 MODELS，返回模型名列表。"""
    made = []
    for name, spec, label, src in P_CONFIGS:
        md = build_circuit(spec, description=label)
        md['custom'] = True
        md['family'] = 'P'
        md['spec'] = spec
        md['circuit'] = spec
        md['lib_source'] = src
        md['label'] = label
        models[name] = md
        made.append(name)
    return made
