# AUTO_REAL 45 条真实谱在新硬门下的复核（2026-12-25）

**目的**：R/Rs 贴上界硬门（`6ba966b`，2026-12-25 14:31）在 AUTO 路径做过 205 条普查与 50 条受影响谱验证；
`AUTO_REAL`（D6 v0）与 AUTO 共用 `fit_decide.decide`，其 45 条真实谱尚未复核。本脚本只读重跑
生产 `fit_spectrum(models=['AUTO_REAL'])`（不改代码、不改基线），逐条对比基线
`research/synth_bank/staged_d6_auto_real_shadow.json`（12-23 22:28 生成；当时 45/45 的 AUTO 与 AUTO_REAL
chosen/state 完全一致）。

**语料**：45 条 = real22（含 MoO3-OER-0.7V）+ real_eis_new 22（`staged_d6_auto_real_shadow.load_specs()`）。
**运行**：`research/tools/auto_real_gate_recheck.py --workers 3 --fresh`，进程内 `fc.reset()`，单线程 BLAS；
45/45 完成，0 失败，wall 632 s，逐条耗时中位约 41 s（与基线 45 条合计 CPU 2384 s 一致）。
**产物**：`research/synth_bank/auto_real_gate_recheck.json`，日志 `research/synth_bank/_auto_real_gate_recheck.log`。

## 1. 汇总

| 指标 | 值 |
|---|---:|
| 完成 / 失败 | 45 / 0 |
| chosen / state / admissible 全同（完全不变） | **29 / 45** |
| chosen 变化 | **2**（均为 state C；state 无变化） |
| state 变化 | **0** |
| admissible 集合变化 | 16 条谱（全部是移除，无新增；共移除 20 个拟合） |
| Rwp 变化 | 仅上述 2 条 changed-chosen 谱（+0.2618 / +0.9980 pp），其余 43 条逐位相同 |
| 新硬门命中（R@hi hard 拟合） | 33/45 条谱、**128 个拟合** |
| 其中原先在 admissible、现被移除 | 20 个拟合（16 个来自新门、在 13 条谱；4 个来自旧门 `abc71b0`、在 3 条谱） |
| 残留 R@hi 且 admissible | **0** |

## 2. 两条 chosen 变化与归因

| 谱 | 基线 chosen / state / Rwp% | 复核后 chosen / state / Rwp% | 变化来自 |
|---|---|---|---|
| `MoO3-OER-0.9V` | P-2arc-LR / C / 1.2007 | **P-3branch** / C / 1.4625 | **本轮新硬门 `6ba966b`**：P-2arc-LR 的 `R2 贴上界（电阻支路退化为开路/纯电抗，参数不可辨识）` 被硬剔（与 AUTO 路径复核结果逐项一致：P-2arc-LR→P-3branch，C 不变） |
| `MoO3-环氧化-0.7V` | P-par2-W / C / 4.1047 | **T15_bmdrt_adr** / C / 5.1027 | **不是本轮新门**：P-par2-W 现犯 `弧尾外推（最慢过程峰位 0.0277 Hz < f_min/2=0.05 Hz）`；来自更早的 `abc71b0`（12-23 23:19，`_slow_tau` 弧尾门纳入理想 C 弧），晚于本基线生成时间（12-23 22:28），属**基线过期**。现场重跑 AUTO 同谱同样得 T15/C/admissible 相同 |

- `MoO3-OER-0.9V`：新门还使 P-arcRL（R1 贴上界）与 V-K2-ZARC（R2 贴上界）落入 hard；
  新 chosen `P-3branch` 的 `state_note` 仍为 C（拟合最优但未过采纳门槛，1.463% vs 池最优 0.356%）。
- `MoO3-环氧化-0.7V`：P-par2-W 与 P-4branch 的 hard 均来自旧 `abc71b0`（原基线里两者 hard=[]）；
  同一谱的 P-3branch/P-ads/P-arcLpar 在原基线中早已被其它 hard 理由（弧尾外推 / R2 SE ±199125%）挡在
  admissible 之外，因此不在上一轮"受影响 50 条"清单里，不影响上一轮新门验收结论。

## 3. admissible 移除明细（16 条谱，20 个拟合）

**仅由新门 `6ba966b` 造成（13 条谱、16 个拟合，全部为 R@hi）**：

| 谱 | 被移除的模型 |
|---|---|
| `2EMC1-1_200mA` | P-arcLpar |
| `2EMC1-1_500mA` | P-4branch |
| `2EMC1-1_5mA` | P-arcLpar, P-arcRL1 |
| `2EMC1-1_750mA` | N-nested1-W |
| `MoO3-OER-0.7V` | P-arcLpar |
| `MoO3-OER-0.9V` | P-2arc-LR（chosen 变化，见上） |
| `z15422339:ID01 / ID10 / ID20 / ID30 / ID54` | P-arcLpar（各 1） |
| `z3633835:EIS_state_III_25C01__last` | P-arcLpar |
| `z3633835:EIS_state_I_25C08__first` | P-2arc-Win, P-3branch, P-arcRL-mix |

**含旧门 `abc71b0` 移除（3 条谱、4 个拟合，均非 R@hi）**：

| 谱 | 被移除的模型（理由） |
|---|---|
| `MoO3-OER-1.3V` | P-4branch（弧尾外推） |
| `MoO3-环氧化-0.7V` | P-par2-W（弧尾外推；chosen 变化）、P-4branch（弧尾外推） |
| `z3633835:EIS_state_IV_35C02__first` | P-4branch（弧尾外推） |

合计 16 + 4 = 20，与 `comparison.changed_admissible` 逐条一致；无新增 admissible 项。
所有移除的 16 个新门拟合均已在复核运行中带 `R2/R1/R3 贴上界` 的 hard 理由，故 45 条谱的
`residual_rhi_admissible` 均为空。

## 4. 解释与后续

1. **新硬门对 AUTO_REAL 45 条真实谱的主判决影响只有 1 条 chosen**（`MoO3-OER-0.9V` P-2arc-LR→P-3branch，
   state 仍为 C）；**没有 state 变化**（B→A 的 3 条均来自合成谱，不在真实 45 条内），没有新增 admissible，
   没有 Rwp 回退担忧（两条 changed 均为 C 态，`state_note` 均要求"参数不要引用"）。
2. **`MoO3-环氧化-0.7V` 的 chosen 变化是上一笔未刷新的基线**（`abc71b0` 在 12-23 23:19 合入，基线 22:28
   生成）；它同时意味着 `staged_d6_pool_rc_x_eval.json`（12-23 21:19）、`staged_d7_v2_real45*` 等 12-23
   基线都早于 `abc71b0`，其与现生产的差异不全是本轮新门造成。**下次启用 AUTO_REAL / D7 shadow 前应
   刷新这些基线**（至少 real45 的 chosen/state/admissible）。
3. 与 AUTO 路径的一致性：上一轮 AUTO 路径对 `MoO3-OER-0.9V` 的复核（P-2arc-LR→P-3branch，C）与本轮
   AUTO_REAL 结果一致；`MoO3-环氧化-0.7V` 现生产 AUTO 与 AUTO_REAL 同样都选 T15/C（现场同谱跑过两臂）。
   其余 43 条本轮未重跑 AUTO 臂；按上一轮 205 普查结论，其 AUTO 输出在新门下若有变化仅可能是已列出的
   3 条合成谱 + OER-0.9，故 real45 其余 44 条应与 AUTO_REAL 一致。
4. 未做的事：未覆盖 `AUTO_REAL` 的 QSER-W 影子/证据层字段对比（`route` 内），本轮只对比主判决字段
   （chosen/state/admissible/equivalent/Rwp）；如需可后续补一个同格式对比。未改动任何生产代码与基线 JSON。

## 5. 产物

- 脚本：`research/tools/auto_real_gate_recheck.py`
- 数据：`research/synth_bank/auto_real_gate_recheck.json`
- 日志：`research/synth_bank/_auto_real_gate_recheck.log`
- 关联：`research/reports/CUSTOM_R_BOUND_GATE_LANDING_2026-12-25.md`（本轮新硬门落地报告）
