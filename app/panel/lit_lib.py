# -*- coding: utf-8 -*-
"""P 族（PPT 文献电路库）：并列骨架 + 弧内感性支路 + 无弧直扩散。

骨架分三种：
  · S 串联  —— `R + Σ[弧] + [扩散] + [L]`，V 族就是它；
  · N 嵌套  —— `R + (Q | (R + (Q | (R + …))))`，n/a 族的生成器就是它；
  · P 并列  —— `R + (支路₁ | … | 支路ₙ)`，支路内可再嵌套。V 和 N 都只允许
    「一个节点两条支路」（Q 与 R+下一层），画不出「同一节点挂三条以上支路」这种
    文献里很常见的画法。`adr`（T15）是最简的 P：三条平坦支路。

本库（family='P'）三类来源：
  · 并列骨架（PPT 第 8/9/10 页）：P-3branch / P-ads / P-4branch；
  · 弧内感性支路（PPT 第 5/15/10/42 页）：P-arcRL（两弧）/ P-3arcRL（三弧）——
    `(Q|(R+L))` 形态，L 在该弧自己的并联支路里；V 族的 `-L` 只能串在主干末尾，
    表达不了。注意它只在 `R/(2πL)` 低于弧峰时才有真的感抗回环。
    **命名口径**：报告一律叫「弧内感性支路模型」；被拟合选中只说明该谱形可由
    这个拓扑描述，不等于证明吸附中间体/钝化膜/NDR 等机理——物理解释需独立实验。
    （P-ads 的「吸附」只是 PPT 文献的原始称谓，同样是命名而非结论。）
  · 无弧直扩散（PPT 第 20 页）：P-RW = `R+W`，V 族 K≥1 同样表达不了。

实测（9 条文献电路合成谱，0.3% 噪声）：
  · 三支路 `R+(Q|(R+(Q|R))|(R+L))`       → 本库 0.288%，S/N 只能退化到 0.292%
  · 文献称吸附 `R+(Q|(R+(Q|R|(R+L))))`   → 本库 0.307%，S 完全画不出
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
     '三支路内嵌（文献称吸附模型）', 'PPT 第8页 图B'),
    ('P-4branch', 'R+(C|((C|R)+R)|(R+L)|(R+L))',
     '四支路（两段感抗）', 'PPT 第10页 三弧 + 双感抗'),
    ('P-arcRL',   'R+(Q|R)+(Q|(R+L))',
     '弧内感性支路：两弧 + 支路内 R+L', 'PPT 第5页 / 第15页'),
    ('P-3arcRL',  'R+(Q|R)+(Q|R)+(Q|(R+L))',
     '弧内感性支路：三弧 + 支路内 R+L', 'PPT 第10页 / 第42页'),
    ('P-RW',      'R+W',
     '无弧直扩散（半无限 Warburg）', 'PPT 第20页 类直线'),
    # --- 2026-12-21 缺口探针 + 离线 A/B 补入（见 research/reports/
    # NEW_MODELS_AB_2026-12-20.md、GAP_CIRCUITS_PROBE_2026-12-20.md）------
    # 20 条 PPT 缺口电路里 4 条残差显著劣化/结构被单弧代理；下列拓扑对
    # 应不规则画法。只在用户勾 P 族（或指纹路由命中）时参与，不改默认 V 池。
    ('P-arcRL1',    'R+(Q|(R+L))',
     '单弧 + 弧内串联 R+L', 'PPT 缺口 G08 / P25'),
    ('P-2arc-LR',   'R+(Q|R)+(Q|R)+(L|R)',
     '两弧 + 末端并联 L∥R', 'PPT 缺口 G09 / P41'),
    ('P-arcRL-mix', 'R+(Q|((R|(R+L))+(Q|R)))',
     '弧内 R∥(R+L) + 内层弧', 'PPT 缺口 G10 / P45-102a'),
    ('P-2arc-Win',  'R+(Q|(R+W))+(Q|(R+W))',
     '两弧各自弧内 Warburg', 'PPT 缺口 G11 / P45-102d'),
    ('P-par2-W',    'R+((C|R)|(C|R))+(C|R)+W',
     '三并联 RC + W（理想 C 弧）', 'PPT 缺口 G04 / P44a'),
    # 2026-12-21 第二轮缺口补入：140 条合成谱 p39 电路此前无同构模型，oracle
    # 10 条里 8 条只能拿 V-K1-RC 11–35% 顶替；本模型单模型在 p39 10/10 到
    # 噪声底（0.37–0.87%），L 真值恢复 0.1–3%；弧内 (L|R) 初值走 _l_init_par。
    ('P-arcLpar',   'R+(Q|(R+(L|R)))',
     '弧内并联 L∥R：单弧 + 支路内 L∥R', 'PPT 第39页 / 缺口 P39'),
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
