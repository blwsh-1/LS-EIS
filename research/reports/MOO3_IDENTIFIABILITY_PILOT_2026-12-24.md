# MoO3 14 条“可辨识性”归因 + 数据侧约束重拟合试点

日期：2026-12-24  
性质：只读探索（不改生产代码、硬门、阈值、chosen/state、Stage C 快照）。  
数据：`research/moo3_full_analysis_20261214/raw/MoO3-*.xlsx`（14 条，0.1 Hz–100 kHz，61 点）；  
　　　生产 AUTO 结果 `research/synth_bank/route_auto_moo3_series.json`；  
　　　窗口/KK/DRT 证据 `research/synth_bank/moo3_d4_light.json`。  
脚本：`research/tools/moo3_identifiability_pilot.py`（Part A + 基线）、`moo3_identifiability_pilot_b.py`（Part B 约束重拟合）。  
产物：`research/synth_bank/moo3_identifiability_pilot.json`，日志 `research/synth_bank/_moo3_ident_pilot.log`。

## 0. 一句话结论

**“C 态”不等于“参数不可辨识”，更不等于“数据没有信息”。** 14 条里 8 条 C：其中 7 条的“全池最优”只是被硬门剔除的**退化拟合**（5 条仅因 `Rs 贴下界`，2 条仅因 `CPE 指数贴界`），chosen（唯一可采纳者）相对全池最优的 Rwp 比 1.52–3.93×（按设计全池最优含被剔模型）而落入 C。用数据高频截距约束 Rs 后，这些“更优模型”的 Rwp 从 0.36–1.19% 升到 **1.24–2.25%**（升 1.4–5.6×）——说明原优势来自 Rs→0/支路退化的参数补偿，**硬门没有误杀**；但约束后的 Rwp 已与 chosen（1.62–2.97%）持平甚至更低，且 10/14 条有窗口证据 → **主要矛盾是“窗口未覆盖 + 模型库/参照的退化最优”，不是数据本身不可辨识**。真正的数据侧解法是：高频端延伸/夹具补偿分离 Rs、低频端补测到弧尾闭合、以及多谱联合（同系列共享参数）。

## 1. Part A：C 态归因（读生产结果 + 窗口证据）

归因口径：把“比 chosen 好到满足 adopt 比例（Rwp < chosen/1.5）”的模型列为更优被剔模型；`primary` 取最先满足的分类（单因可救：被剔最优只有 Rs 贴下界或 CPE 指数贴界一种硬门原因）。窗口标志 = band 判据（`-Im Z` 峰贴 f_min）或 DRT 窗外 Rp 占比 ≥30%。

状态分布：A 2 / B 4 / C 8。C 8 条：

| 谱 | chosen（态） | chosen Rwp% | 全池最优（Rwp%） | chosen/最优 | 最优被剔原因 | 窗口标志（band / DRT 窗外Rp%） | primary |
|---|---|---:|---|---:|---|---|---|
| OER-0.7V | V-K1-ZARC-W (C) | 2.97 | P-2arc-LR (1.19) | 2.50× | Rs 贴下界（唯一） | 是 / 是 (100%) | clean_rescue:rs_at_lo |
| OER-0.9V | P-2arc-LR (C) | 1.20 | P-3arcRL (0.36) | 3.37× | Rs 贴下界（唯一） | 否 / 否 (0%) | clean_rescue:rs_at_lo |
| OER-1.0V | P-arcLpar (C) | 2.73 | P-3arcRL (1.61) | 1.70× | CPE 指数贴界（唯一） | 否 / 否 (29.6%) | clean_rescue:cpe_bound |
| OER-1.1V | V-K1-ZARC-W (C) | 1.62 | P-2arc-Win (0.52) | 3.11× | Rs 贴下界（唯一） | 是 / 是 (32.1%) | clean_rescue:rs_at_lo |
| 环氧化-0.7V | P-par2-W (C) | 4.10 | P-3arcRL (2.14) | 1.91× | R1 标准误 ±60% + 弧尾外推 | 是 / 是 (94.0%) | blocked_rel_se |
| 环氧化-0.8V | V-K1-ZARC-W (C) | 2.12 | P-3arcRL (0.54) | 3.93× | Rs 贴下界（唯一） | 否 / 否 (0%) | clean_rescue:rs_at_lo |
| 环氧化-1.0V | P-arcLpar (C) | 3.35 | P-3arcRL (2.21) | 1.52× | CPE 指数贴界（唯一） | 是 / 是 (39.5%) | clean_rescue:cpe_bound |
| 环氧化-1.1V | V-K1-ZARC-W (C) | 1.97 | P-3arcRL (0.58) | 3.42× | 全池最优 P-3arcRL 因 R1 SE ±109%；更强的单因候选 P-2arc-Win (0.86%) 仅 Rs 贴下界（Part B 靶） | 是 / 是 (34.5%) | clean_rescue:rs_at_lo（取 P-2arc-Win） |

汇总：
- C 8 条中 **7 条**存在“单一硬门原因”的被剔更优模型：5 条 `Rs 贴下界`、2 条 `CPE 指数贴界`；1 条（环氧化-0.7）由 R1 标准误 + 弧尾外推拦下且窗口标志极重（DRT 窗外 Rp 94%）。
- **窗口证据**：14 条中 10 条有窗口信号（band 判据开口 6 条；DRT 窗外 Rp ≥30% 10 条）；C 的 8 条里 5 条同时有窗口信号（OER-0.7、OER-1.1、环氧化-0.7/1.0/1.1）。无窗口信号的 3 条 C（OER-0.9、OER-1.0? 见上表 29.6% 否、环氧化-0.8）依然因退化最优被剔。
- 设计事实（`fit_decide.py:1513` 附近）：`adopt_gate` 的“全池最优”刻意**包含被硬门剔除的候选**（注释：“真正贴合这条谱的结构在数值上不可辨识，说明缺的是结构、不是参数”）。因此这些 C 首先意味着“存在数值退化的更优拟合”，不是“chosen 的参数不可辨识”。

## 2. Part B：数据侧约束重拟合（Rs 贴下界的 5 条）

做法：对 5 条 `clean_rescue:rs_at_lo` 的最优被剔模型（P-2arc-LR / P-3arcRL / P-2arc-Win）：
- 先跑生产 AUTO 取该模型原拟合 `p`（与 `route_auto_moo3_series.json` 逐条一致：chosen/state/Rwp 同）；
- `fix`：把 Rs 固定为数据高频截距 `rs_hf = median(Re Z 最高 3 点)`（与生产 Rs 偏差门同口径），其余参数自由重拟合（log 参数空间、与生产相同权重 `wt=1/max(|Z|,floor)`、≥16 个起点，含“Rs→R1 转移”守恒起点）；
- `floor`：Rs ≥ 0.98·rs_hf 的软下界再拟合（同一套起点）。
- 输出：Rwp、与 chosen 的 ΔBIC（同 n=122、k=nparam 口径，负值=更优）、R 参数 rel_se、贴界、剩余硬门原因。

| 谱 | 被剔模型 | 基线 Rwp%（退化解） | fix Rwp%（Rs=rs_hf） | floor Rwp%（Rs≥0.98rs_hf） | chosen Rwp% | fix/floor 相对 chosen ΔBIC | fix/floor 剩余硬门 |
|---|---|---:|---:|---:|---:|---|---|
| OER-0.7V | P-2arc-LR | 1.19 | **2.25** | 2.10 | 2.97 | −48.9 / −66.2 | fix: 无（R1 SE 12%，R 全可辨识）；floor: R3 SE ±35530% |
| OER-0.9V | P-3arcRL | 0.36 | 1.60 | 1.32 | 1.20 | +79.4 / +32.4 | fix: R2 SE ±65%（不可采纳）；floor: R1 SE ±57% + n1 贴界 |
| OER-1.1V | P-2arc-Win | 0.52 | 1.54 | **1.24** | 1.62 | +6.0 / −46.5 | fix/floor 无硬门（n1 贴界仅告警级？见 JSON）；R1 SE 39%/36% |
| 环氧化-0.8V | P-3arcRL | 0.54 | 1.51 | 1.24 | 2.12 | −54.7 / −101.4 | fix: R2 SE ±70%；floor: R2 SE ±57% + n2 贴界 → 仍不可采纳 |
| 环氧化-1.1V | P-2arc-Win | 0.86 | 1.66 | 1.42 | 1.97 | −23.5 / −61.0 | fix/floor 无硬门；R1 SE 33%/43% |

观察：
1. **退化优势被数据约束消掉大半**：固定 Rs 后 5 条基线 Rwp 从 0.36–1.19% 全部升到 1.51–2.25%（升 1.3–4.5×）；floor 约束为 1.24–2.10%。说明原来的“更优”是靠 Rs→0 + 支路退化（如 P-3arcRL 的 Q1=0 使 R1 退化成纯串联电阻等价于 Rs；P-2arc-LR / P-2arc-Win 让高频 CPE 尾/σ 吸收高频实部）换来的，**没有可用的物理含义**。
2. **约束后模型在数值上与 chosen 持平甚至更好**（Rwp 4/5 低于 chosen；ΔBIC fix 3/5、floor 4/5 为负），但 clean 度不够：fix 2/5 仍因 R 标准误 ±65–70% 被拒（OER-0.9、环氧化-0.8），floor 另外让 OER-0.7 的 R3 贴界退化（SE ±35530%）；OER-0.9 约束后的 Rwp 1.32–1.60% 仍差于 chosen 1.20%。**没有一条能干净地 C→A/B**。
3. **C 态根源拆成两层**：①“全池最优参照”是退化解（已确认，7/8 条）；②移除退化解后，可采纳模型与数据之间剩 1.2–2.2% 的残差差距（OER-0.7/1.1/环氧化-1.1 等），这不是参数不可辨识，而是**结构/窗口问题**（低频尾部未闭合、高频弧尾未衰减完）。
4. 口径提醒：`rs_hf` 是数据在 100 kHz 的实测实部，严格说它包含尚未衰减完的弧尾贡献（Rs 应 ≤ rs_hf 而非 ≥），所以 `floor=0.98·rs_hf` 是**强数据先验探针**（用来测量“把 Rs 拉回高频实部附近要付多少 Rwp 代价”），不是可写进生产的物理下界；`fix` 同理。本试验不提出新判据。

## 3. 回到问题：从数据本身能做什么

| 观测结论 | 数据侧可行动作 |
|---|---|
| 10/14 有窗口信号（band 6；DRT 窗外 Rp ≥30% 10；环氧化-0.7 窗外 Rp 94%） | 低频延伸：按 D1 口径补测到弧尾闭合（常需 ≤0.003 Hz；对环氧化-0.7 这类 94% Rp 在窗外的谱要更低或改时域 PITT/GITT 补低频）。低频尾闭合后，高 K 模型不再需要靠额外弧去“接住”尾巴 |
| Rs 贴下界 5/8 C 都源于 Rs 与高频未衰减弧尾/纯 R 支路互换 | 高频延伸 + 夹具/线缆短路-开路校准：测到 1–3 MHz 或确认 100 kHz 处 `ωL/|Z|` 与 CPE 尾已可忽略，让 Rs 真正可分辨；同时避免 P 族中多一个与 Rs 等价的纯 R 支路（模型侧去冗余） |
| 约束后 fix 3/5、floor 4/5 的 ΔBIC 低于 chosen 且多数 R 可辨识，但仍有 2/5 因 R SE ±57–70% 被拒 | 三弧 P 模型在本窗口内参数仍不够（叠弧）；多谱联合（MoO3 同一电极 7 电位共享 Rs/n；LCO 已有 9 态 ×3 温度）能把共享参数与趋势的 SE 压下来 |
| 环氧化-0.7 独立卡在 R1 SE ±60% + 弧尾外推 | 先按低频补测/时域补低频，再重估；单靠现 61 点在 0.1 Hz 窗内无法把 R1 与相邻弧分开 |
| 6/14 A/B 已可用；8/14 C 中仅 1 条（环氧化-0.7）属“当前窗+模型下确实难辨识”，其余 7 条可通过补窗口/去退化模型改善 | 不要把所有 C 写成“不可辨识”；面板/报告按 D4 的归因字段区分“窗口不足 / 硬门退化 / 采纳门槛 / 真不可辨识” |

## 4. 产物与复现

```bash
python research/tools/moo3_identifiability_pilot.py     # Part A（~2 s）+ 5 条生产 AUTO 基线（~90 s，5 进程并行）
python research/tools/moo3_identifiability_pilot_b.py   # Part B 约束重拟合（~30 s，8 进程）
```
- `research/synth_bank/moo3_identifiability_pilot.json`：`part_a`（14 行归因 + tally + 每条 `better_excluded` 明细）、`baselines`（生产 AUTO 取回的 p/rwp/BIC/hard）、`part_b_constrained`（10 组 fix/floor 结果：Rwp、BIC、rel_se、贴界、剩余硬门）。
- 对生产/阈值/决策代码零改动；本轮未改 `fit_decide`、`fit_models`、`fit_pipeline`；未动 Stage C 快照。
- 未做/待定：CPE 贴界 2 条（OER-1.0、环氧化-1.0）的“n 上限约束/RC 降维”试验（P-3arcRL 被剔只因 n>1.0）；低频补测后的真实重拟合验证（需要新数据）；多谱联合拟合（pilot 未实现）。
