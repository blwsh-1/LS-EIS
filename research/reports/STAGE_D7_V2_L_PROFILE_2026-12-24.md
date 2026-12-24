# Stage D7 v2 / Q12：L 参数 profile likelihood 专项（2026-12-24）

状态：**只读研究，不改生产判决、不改 D7 1.8 判据、不改 Stage C 快照。**

工具：`research/tools/staged_d7_v2_profile.py`
数据：`research/synth_bank/staged_d7_v2_profile.json`

## 1. 方法

13 条重点谱：

- 直接决定 Q7 的 3 条回退样本：`S069_arcRL_v8`、`S073_arc3RL_v2`、`S076_arc3RL_v5`
- 不同优势水平的对照：`S063_arcRL_v2`、`S075_arc3RL_v4`、`S080_arc3RL_v9`、`G09_p41`、`G10_p45a`
- MoO3 五条回退谱：OER-0.8V / OER-0.9V / OER-1.0V / 环氧化-1.0V / 环氧化-1.2V

每条先跑 AUTO_REAL 取 `best_L_model` 的参考解 `p_ref`，然后固定 `L1` 在网格
（含 `L=0` 与 `L_ref`，对数网格覆盖 1/100×–30×）上重新优化其余参数：

- 多起点（warm-start 沿网格双向延续 + 邻点精修 + 扰动起点）；
- 目标函数与 `fit_core` 完全同源：`r=(Zm−Z)·wt`，`wt=1/max(|Z|, floor)`，
  `RSS_w=Σ|r|²=2·cost`；
- `dof=2N−nparam`，`σ̂²=RSS_w(ref)/dof`，
  `Δχ²(L)=(RSS_w(L)−RSS_w(ref))/σ̂²`（未知方差下与 F(1,dof) 等价）；
- 标称阈值：单侧 95% 2.706、双侧 95% 3.841、单侧 99% 6.635；
  **未做参数化 bootstrap 校准**（`calibrated=false`）。

数值处理：

- 并联支路模型在 `L=0` 处 `ls_topo` 的 `1/L` 会出 NaN；用 `1e-12`–`1e-6`
  代理（`zero_point_status=proxy`），G10 的 `P-arcLpar` 在代理点均不收敛，
  记为 `failed_degenerate`，不强行给 `L=0` 数值；
- 额外记录 `acf` 与 AR(1) 校正 `Δχ²_ar1 = Δχ²·(1−acf)/(1+acf)`，仅作诊断，
  不是正式校准。

## 2. 结果（13 条）

| 谱 | 模型 | ratio | L_ref (H) | rwp_ref | 标称 95% CI (H) | Δχ²(L=0) | AR1 校正 | acf | 状态 |
|---|---|---:|---:|---:|---|---:|---:|---:|---|
| S069_arcRL_v8 | P-arcRL | 1.72 | 0.01152 | 1.216% | [0.01068, 0.01238] | 143.7 | 59.8 | 0.41 | supports_nonzero_L (evaluated) |
| S073_arc3RL_v2 | P-3arcRL | 1.52 | 0.01162 | 0.428% | [0.009681, 0.01348] | 144.1 | 75.0 | 0.32 | supports_nonzero_L (evaluated) |
| S076_arc3RL_v5 | P-3arcRL | 1.35 | 0.02202 | 0.466% | [0.01949, 0.02486] | 82.5 | 35.2 | 0.40 | supports_nonzero_L (evaluated) |
| S063_arcRL_v2 | P-arcRL | 21.82 | 0.2434 | 0.401% | [0.2424, 0.2446] | 54331.5 | 22827.5 | 0.41 | supports_nonzero_L (evaluated) |
| S075_arc3RL_v4 | P-3arcRL | 15.31 | 0.7957 | 0.860% | [0.7675, 0.8179] | 16557.8 | 8888.3 | 0.30 | supports_nonzero_L (evaluated) |
| S080_arc3RL_v9 | P-3arcRL | 13.41 | 0.3124 | 0.393% | [0.3098, 0.3150] | 7624.7 | 5085.2 | 0.20 | supports_nonzero_L (evaluated) |
| G09_p41 | P-arcRL-mix | 9.50 | 0.1651 | 0.370% | [0.1620, 0.1684] | 10126.0 | 4709.6 | 0.37 | supports_nonzero_L (evaluated) |
| G10_p45a | P-arcLpar | 2.35 | 1.393 | 0.383% | [1.349, 1.437] | — | — | 0.46 | supports_nonzero_L (failed_degenerate) |
| MoO3-OER-0.8V | P-arcRL-mix | 1.61 | 0.06387 | 1.018% | [0.05038, 0.07397] | 177.0 | 33.5 | 0.68 | supports_nonzero_L (evaluated) |
| MoO3-OER-0.9V | P-2arc-LR | 1.65 | 0.001243 | 1.201% | [0.0003472, 0.003103] | 21.5 | 1.8 | 0.85 | supports_nonzero_L (proxy 1e-8) |
| MoO3-OER-1.0V | P-arcLpar | 1.17 | 0.04804 | 2.734% | [0.03549, 0.06237] | 63.8 | 2.9 | 0.91 | supports_nonzero_L (proxy 1e-12) |
| MoO3-环氧化-1V | P-arcLpar | 1.27 | 0.1824 | 3.348% | [0.1409, 0.2286] | 80.3 | 4.3 | 0.90 | supports_nonzero_L (proxy 1e-12) |
| MoO3-环氧化-1.2V | P-3branch | 1.09 | 0.08518 | 1.227% | [0.05303, 0.1619] | 20.4 | 8.5 | 0.41 | supports_nonzero_L (evaluated) |

## 3. 关键发现

1. **条件于各自的 P-L 拓扑，13 条的 L≠0 都被支持**（CI 有限且多数很窄），
   包括 5 条 MoO3。CI 宽度：S069 ±8%、MoO3-OER-0.8 ±19%、MoO3-OER-0.9
   较宽（0.00035–0.0031 H）。
2. **"L 可辨识"不能作为保留/回退判据。** 按 Q7 的"ratio 不大但 L 可辨识→
   不自动删除"，5 条 MoO3 会全部保留（`rel_se_L` 0.10–0.48、profile CI 有限），
   与 v2 的回退目标直接冲突。profile 检验的是"给定这个拓扑，L 是否被需要"，
   不能区分"隐藏真实 L"与"用 L 吸收高频形状"。
3. **残差频率相关是真实混杂。** MoO3 的 `acf` 0.68–0.91，AR(1) 校正后
   `Δχ²(L=0)` 从 20–177 降到 1.8–33.5；synth 真值 `acf` 0.20–0.41，校正后
   仍 35–22828。校正后 MoO3-OER-0.9（1.8）、OER-1.0（2.9）、环氧化-1.0（4.3）
   的 L 证据明显减弱；OER-0.8（33.5）与环氧化-1.2（8.5）仍较强。
   → 标称 Δχ² 不能直接当证据，需 block / 参数化 bootstrap 校准。
4. **S069 与 MoO3-OER-0.8 几乎不可分。** ratio 1.715 vs 1.611，CI 相对宽度
   ±8% vs ±19%，AR1 校正 Δχ² 59.8 vs 33.5。1.8 阈值是**政策线**而非统计边界：
   阈值在 1.61–1.72 之间移动会同时改变这两条的归属；S069 被回退是因为
   1.715 恰好落在 1.8 下方。任何"按可辨识性豁免 1.8"的规则都会同时放过
   MoO3-OER-0.8。
5. **跨拓扑比较才是判别层。** L 模型相对最佳非 L 拓扑（N-nested2-R /
   P-2arc-Win 等）的差异，以及残差相关感知的检验（block bootstrap、留出
   频段预测），才是"隐藏 L vs 形状自由度"的区分来源；profile 只回答
   "给定拓扑 L 是否需要"。

## 4. 局限

- 标称 χ² 假设 iid 残差；EIS 残差频率相关，有效样本量小于 2N。
- σ̂² 来自模型残差（含模型失配），不是独立噪声估计。
- profile 网格上少数点出现局部极小/不单调（曲线保留 `n_ok`），CI 由
  `L_ref` 附近二分得到，未做全局 profile 保证。
- L=0 在并联支路拓扑中数值退化（`1/L`）；proxy 点（1e-12–1e-8）与
  G10 的 `failed_degenerate` 需在引用时注明。
- 未做 bootstrap 校准；未对竞争拓扑做 profile；未做留出频段 CV。

## 5. 下一步建议

1. 对 13 条（至少 MoO3 5 + S069/S073/S076）做**残差块 bootstrap**（或按
   `acf` 估计的块长），校准 Δχ² 阈值与 CI；再看 L=0 是否仍被排除。
2. 对 S069 vs MoO3-OER-0.8 做**跨拓扑**对比（P-L vs N-nested2-R /
   P-2arc-Win）：同一数据上两类的 ΔBIC、留出高频段预测误差、参数稳定性。
3. 在独立合成集上做阈值扫描前，不修改 1.8；S069/S073/S076 仅作为"政策代价"
   记录，不单独调阈值。
