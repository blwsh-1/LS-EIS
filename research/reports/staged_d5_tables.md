# Stage D5 Shadow 复杂度受控选择：数据表

> 数据：`research/synth_bank/staged_d5_complexity_shadow.json`；由 `research/tools/staged_d5_shadow_analyze.py` 生成。

## T1 复杂度元数据概览

- 模型总数：108；家族：M=3、N=5、P=12、T=18、V=34、X=36
- 参数量分布：1 参=1 个，2 参=1 个，3 参=2 个，4 参=3 个，5 参=14 个，6 参=17 个，7 参=5 个，8 参=8 个，9 参=18 个，10 参=4 个，11 参=6 个，12 参=10 个，13 参=3 个，14 参=5 个，15 参=9 个，16 参=2 个
- 结构归约关系：boundary=2，limit=42，strict=45，topological=109

## T2 Shadow 总表（按语料）

| 语料 | n | 状态 A/B/C/D | 近优 tie>1 | 可采纳均值 | shadow_changed | 严格降维 | 同复杂度换族 | 证据支持 | 不可区分 | 仅候选 | 严重不可辨识 | 一般告警 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| synth140 | 140 | 97/43/0/0 | 43 | 6.2 | 9（6.4%） | 1 | 8 | 99 | 2 | 39 | 25 | 18 |
| gaps20 | 20 | 10/10/0/0 | 10 | 8.0 | 5（25.0%） | 1 | 4 | 11 | 3 | 6 | 8 | 6 |
| real22 | 22 | 8/4/10/0 | 6 | 8.9 | 1（4.5%） | 0 | 1 | 20 | 0 | 2 | 7 | 7 |
| moo3_14 | 14 | 2/4/8/0 | 6 | 9.6 | 1（7.1%） | 0 | 1 | 13 | 0 | 1 | 5 | 3 |

## T3 严格降维（shadow 比生产 chosen 更简）的后果

| 语料 | 严格降维数 | 平均少参数 | Δ参数量合计 | Rwp 变化中位% | 最大恶化% | 恶化>5% 条数 | 改善>5% 条数 | 降维去向（Top） |
|---|---|---|---|---|---|---|---|---|
| synth140 | 1 | -1.00 | -1 | 2.81 | 2.81 | 0 | 0 | P-arcRL1×1 |
| gaps20 | 1 | -1.00 | -1 | 0.20 | 0.20 | 0 | 0 | N-nested1-Ws×1 |
| real22 | 0 | — | 0 | — | — | 0 | 0 | — |
| moo3_14 | 0 | — | 0 | — | — | 0 | 0 | — |

## T4 生产 chosen 家族分布 vs Shadow 推荐家族分布

| 语料 | 生产 V/X/N/P/T/M | shadow V/X/N/P/T/M | 严格降维前家族 |
|---|---|---|---|
| synth140 | 71/0/3/57/9/0 | 71/0/3/65/1/0 | 0/0/0/1/0/0 |
| gaps20 | 5/0/2/11/2/0 | 5/0/2/13/0/0 | 0/0/1/0/0/0 |
| real22 | 14/0/1/7/0/0 | 14/0/1/7/0/0 | 0/0/0/0/0/0 |
| moo3_14 | 7/0/1/6/0/0 | 7/0/1/6/0/0 | 0/0/0/0/0/0 |

## T5-synth140 严格降维逐条（1 条）

| 谱 | 生产 chosen | 态 | k | Shadow | k | Rwp | Shadow Rwp | ΔRwp% | ΔBIC vs 最简 | 直接归约 |
|---|---|---|---|---|---|---|---|---|---|---|
| S128_p3branch_v7 | P-arcLpar | B | 6 | P-arcRL1 | 5 | 1.3664 | 1.4047322053081932 | 2.805 | -1.942 | — |

## T5-gaps20 严格降维逐条（1 条）

| 谱 | 生产 chosen | 态 | k | Shadow | k | Rwp | Shadow Rwp | ΔRwp% | ΔBIC vs 最简 | 直接归约 |
|---|---|---|---|---|---|---|---|---|---|---|
| G15_p06 | N-nested2-R | B | 7 | N-nested1-Ws | 6 | 0.4712 | 0.47214925706449434 | 0.201 | 4.329 | — |

## T6-synth140 同复杂度换族/同负载候选（8 条，不属严格降维）

| 谱 | 生产 chosen | 态 | Shadow | Rwp | Shadow Rwp | ΔRwp% | ΔBIC(shadow-chosen) |
|---|---|---|---|---|---|---|---|
| S102_p39_v1 | T17_bmdrt_nested1 | B | P-arcLpar | 0.8691 | None | None | 0.0 |
| S105_p39_v4 | T17_bmdrt_nested1 | B | P-arcLpar | 0.3705 | None | None | 0.0 |
| S106_p39_v5 | T17_bmdrt_nested1 | B | P-arcLpar | 0.4302 | None | None | 0.0 |
| S107_p39_v6 | T17_bmdrt_nested1 | B | P-arcLpar | 0.4086 | None | None | 0.0 |
| S110_p39_v9 | T17_bmdrt_nested1 | B | P-arcLpar | 0.4387 | None | None | 0.0 |
| S109_p39_v8 | T17_bmdrt_nested1 | B | P-arcLpar | 0.3884 | None | None | 0.0 |
| S114_p40_v3 | T17_bmdrt_nested1 | B | P-arcLpar | 0.4277 | None | None | 0.0 |
| S140_pads_v9 | T17_bmdrt_nested1 | B | P-arcLpar | 1.5738 | None | None | 0.0 |

## T6-gaps20 同复杂度换族/同负载候选（4 条，不属严格降维）

| 谱 | 生产 chosen | 态 | Shadow | Rwp | Shadow Rwp | ΔRwp% | ΔBIC(shadow-chosen) |
|---|---|---|---|---|---|---|---|
| G07_p40 | T17_bmdrt_nested1 | B | P-arcLpar | 0.3861 | None | None | 0.0 |
| G18_p48d | T17_bmdrt_nested1 | B | P-arcLpar | 0.4244 | None | None | 0.0 |
| G14_p28_3 | P-arcRL-mix | B | P-3branch | 0.3998 | 0.4004359239189347 | 0.159 | 0.362 |
| G09_p41 | P-arcRL-mix | B | P-2arc-LR | 0.3698 | 0.373403546131962 | 0.974 | 2.334 |

## T6-real22 同复杂度换族/同负载候选（1 条，不属严格降维）

| 谱 | 生产 chosen | 态 | Shadow | Rwp | Shadow Rwp | ΔRwp% | ΔBIC(shadow-chosen) |
|---|---|---|---|---|---|---|---|
| MoO3-环氧化-1.2V | P-3branch | B | P-2arc-LR | 1.2267 | 1.2483301711897274 | 1.763 | 4.27 |

## T6-moo3_14 同复杂度换族/同负载候选（1 条，不属严格降维）

| 谱 | 生产 chosen | 态 | Shadow | Rwp | Shadow Rwp | ΔRwp% | ΔBIC(shadow-chosen) |
|---|---|---|---|---|---|---|---|
| MoO3-环氧化-1.2V | P-3branch | B | P-2arc-LR | 1.2267 | 1.2483301711897274 | 1.763 | 4.27 |

