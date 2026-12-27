# Stage D 生产默认开启前独立审计（2026-12-27）

> 全程只读：未改生产代码、门控、默认开关或生产快照；未提交/推送。
> 审计对象：`BMDRT_POOL_PARITY=1` 与 `BMDRT_WINDOW_GATE_SHADOW=1` 影子结果。
> 产物：`stage_d_d1_hard_gates.json/.csv`、`stage_d_d2_chosen.json`、`stage_d_d3_state_upgrades.json`、
> `stage_d_d4_coverage.json`、`stage_d_d5_prod_off_check.json`。

## 总判定

D1 未发现误杀：28 次新增硬门中 **26 次与既有硬门重叠**，仅 **2 次真正改变 admissible**，逐条核验后均有独立证据支持。
D2 8 条 chosen 变化全部可追溯到新候选 `V-K2-ZARC-W` 的实跑或 X-K1 窗口门对称化；无等价类虚增、无门控不对称。
D3 2 条 A 态升级按既有 A 态定义全部满足，但其中 1 条存在 Q1 标准误 126% / CI 越界，需要在发布说明中如实标注。
D4 `search_complete` 语义为「条件计划池完成」，205 条中无一条把它误报为全注册池完成；AUTO 与 AUTO_REAL 一致。
D5 开关关闭时与当前生产基线抽检 8/8 逐位一致，139 项测试全部通过。

## D1 — 28 次新增硬门逐条核验

分类总览（完整 28 行含触发参数、Rwp、BIC、其他硬门、种子稳定性见 `stage_d_d1_hard_gates.csv`）：

| 门型 | 数量 | 与既有硬门重叠 | 唯一决定 admissible | 独立频段证据 | 候选 Rwp 优于 chosen | 中位 max_corr |
|---|---:|---:|---:|---:|---:|---:|
| 弧尾外推 | 19 | 18 | 1 | 18 | 12 | 0.9912 |
| 多弧 τ 间距重合退化 | 9 | 8 | 1 | 3 | 3 | 1.0000 |
| 合计 | 28 | 26 | **2** | 21 | 15 | — |

### 关键回答

1. **19 次弧尾外推：不是「只是 τ 落在窗外」**。19/19 的最慢尺度都来自 X 特殊弧（`x_formal`），外推比 2.08×–1482×（中位约 12×）；18/19 有独立频段证据（数据 `-Im Z` 峰贴 `f_min`，`window_insufficient=True`），18/19 同时已有 R 贴界/标准误>50%/Q 贴界硬门，中位 `max_corr=0.9912`。唯一决定 admissible 的 1 条是 `MoO3-环氧化-0.7V | X-QSER-K1-ZARC-W`：形式峰位 0.014779 Hz（6.766× 低于 `f_min=0.1`），`R1=13002 Ω`、`rel_se(R1)=11.9%`、`max_corr=0.9261`、3 组 seed 完全一致；与同谱 `V-K1-ZARC-W`（6.32×）同时中门，不存在 X 特例。代价是 chosen 回退到 `T15_bmdrt_adr`（Rwp 4.392%→5.103%，两态均为 C），这是消除门控不对称的有意收紧，而非拟合改进。
2. **9 次 τ 间距重合退化：绝大多数是真实数值退化**。8/9 已有其他硬门（R/Rs 贴界、CPE/Q 贴界、SE>50%），中位 `max_corr=1.0000`；τ 间距 0.0002–0.4694 dec。唯一决定 admissible 的 `S134_pads_v3 | X-QSER-K2-ZARC-W`：τ 间距 0.4525 dec、`max_corr=0.9989`（R2↔R1）、`cond_number=890`、`n1=1.0000` 贴界、95% CI 越界、`identifiable` 对 R1/R2 为 False、3 组 seed 稳定；且 Rwp 0.608% 劣于 chosen `P-arcLpar` 0.463%（ΔBIC 76.4），移除它只把次优可用候选说明改为 `P-arcRL1`，chosen/state 不变。
3. **是否有误杀更优且可辨识候选**：没有。15 条候选 Rwp 优于当时 chosen，其中 14 条另有独立硬门；唯一例外就是上述 `MoO3-环氧化-0.7V | X-QSER-K1-ZARC-W`，其 `V-K1-ZARC-W` 同构对照在同样判据下也被剔，且独立频段证据表明低频弧尾未测到。16 个边界案例（2 条决定性 + 14 条更优 Rwp）做了 3 组 seed 多起点反事实重拟合，结论见 CSV。

## D2 — 8 条 chosen 变化

| 谱 | 基线 → 影子 | 新 chosen 关键诊断 | 3 seed 稳定性 |
|---|---|---|---|
| MoO3-OER-0.7V | X-K2 C → V-K2-W C | rwp 2.018%, frac_best 1.0, max_corr 0.968, hard=[] | 3/3 一致 |
| MoO3-环氧化-0.7V | X-K1 C → T15 C | rwp 5.103%, 无硬门，Rct 标准误 ±48%（C 态） | 3/3 一致 |
| MoO3-环氧化-0.8V | X-K1 C → V-K2-W C | rwp 1.718%, frac_best 1.0, hard=[] | 生产 seed 稳定；压力测试见下 |
| EIS_state_III_25C01__last | V-K1-W C → V-K2-W A | 详见 D3 | 3/3 一致 |
| EIS_state_IV_35C02__first | P-par2-W C → V-K2-W C | rwp 2.638%, frac_best 0.75, hard=[] | 3/3 一致 |
| EIS_state_IX_35C01__first | N-nested2-R C → V-K2-W C | rwp 3.435%, frac_best 0.75, hard=[] | 3/3 一致 |
| EIS_state_I_25C08__first | P-arcRL B → V-K2-W A | 详见 D3 | 3/3 一致 |
| EIS_state_V_25C02__first | V-K1-W C → V-K2-W C | rwp 3.804%, frac_best 0.75, hard=[] | 3/3 一致 |

- **等价类与门控对称**：`V-K2-ZARC-W` 与 `X-QSER-K2-ZARC-W` 在 σ1→0 时退化到不同拓扑（X 退化为无 W 的 `V-K2-ZARC`），不是注册别名。7 条 V-K2-W 胜出谱中 5 条 X-K2 的 σ1=0（W 支路未启用）；OER-0.7V 中 σ1=195.76≠0，两者 ΔBIC 仅 −0.25，按 `simple_rank_key` 取简约的 V-K2-W；其余谱 V/X 若同触门（如环氧化-0.7V 的 R1 SE ±57%/±58% + 弧尾外推）完全同口径。
- **压力测试发现的唯一多盆地**：`MoO3-环氧化-0.8V` 的 V-K2-W 在 seed 0/29 下落到 rwp 1.306% 的盆地，但该解 σ1=0、n2=0.3036 贴 CPE 下界、R2 标准误 ±115%、max_corr=1.0、条件数 1.7e301，被既有硬门剔除；生产确定性 seed 命中的 1.718% 解无硬门。多盆地不构成误判风险。
- 所有 8 条新 chosen 均无硬门，且均无非 X 独占豁免；更低 BIC 的竞争候选均因 R 标准误/Rs 贴下界/弧尾外推等既有门被剔。

## D3 — 2 条 state 升级逐项复核

A 态既有定义：`chosen` 非空、无等价带、无 surrogate、无 `x_window_risk`、无 `x_state_cap`、通过采纳门槛（`adopt_gate`）。两条均满足，且各自 `result_state` 输出「唯一可采纳」。

| 谱 | 旧 → 新 | Rwp / BIC | frac_best / max_corr / cond | 参数边界与相关性 | 3 seed | 更低 BIC 但被硬门排除 |
|---|---|---|---|---|---|---|
| EIS_state_III_25C01__last | C → A | 11.122% → 10.022% / −596.979 | 0.75 / 0.9894 / 110.26 | **Q1 rel_se 126%、`identifiable[Q1]=False`、95% CI 越界 Q1/n1/n2**；R1 ±43%、R2 ±28%（warn，未达硬门） | 3/3 一致 | V-K3-ZARC-L −601.619（R1 SE ±84%）、V-K3-ZARC −598.862（R3 SE ±63%） |
| EIS_state_I_25C08__first | B → A | 3.781% → 3.365% / −858.885 | 1.0 / 0.9891 / 77.49 | 全部参数 `identifiable=True`，仅 95% CI 越界 n2（warn）；无边界/强相关硬门 | 3/3 一致 | P-2arc-LR −900.285（R3 SE ±99%）、P-3arcRL −873.385（R1 SE ±64%）、P-ads（CPE 贴界） |

**审计意见**：升 A 不是单次偶然优化结果，也不依赖 X 或任何新增门控豁免（两条都是 V-K2-ZARC-W 通过既有全部门禁）。但第一条的 Q1 标准误 126% / CI 越界提示：A 态在现有定义下表示「通过现有数值门的唯一候选」，并不等价于「全部参数完全可辨识」。若启用 Stage A，建议在发布说明中把这一点与两条 C→A / B→A 一并列出，避免下游把 Q1 当可靠定量参数引用。

## D4 — 搜索覆盖语义

- 代码事实：`fit_route.py:1309-1311` `unrun_models=[m for m in pool if m not in _fits_fin]`、`search_complete=(not route['unrun_models'])`；`fit_auto_real.py:366` 同口径。因此 `search_scope='full_pool'` 与 `search_complete=True` 指**本次条件计划池**完成，不是完整注册模型库全部搜索完成。
- 205 条数据核对：67 条 `search_complete=True`（基线与影子均 True，且 `V-K2-ZARC-W` 全部实跑）；138 条基线与影子均 `search_complete=False`，其 `unrun_models` 仅多出 `V-K2-ZARC-W`；**0 条出现 `search_complete=True` 却漏跑 parity 模型**，`search_complete` 与「parity 模型是否实跑」逐条一致。
- AUTO 与 AUTO_REAL：3 条抽检（OER-0.7V、环氧化-0.7V、EIS_state_III_25C01__last）的 `search_scope`/`search_complete`/`early_stop`/`unrun_models` 一致；AUTO_REAL 45 条 chosen/state 变化与 AUTO 影子逐条一致。
- 报告措辞要求：下游须写「条件池搜索完成（未跑模型见 `unrun_models`）」，不得写「全模型库已搜索完成」。

## D5 — 最终只读回归

- 139 项测试全部通过（含新增 6 项 Stage A/B 影子测试）。
- 生产开关关闭时（`BMDRT_POOL_PARITY` / `BMDRT_WINDOW_GATE_SHADOW` 均未设），对 8 条代表谱（4 条 MoO3 + 2 条升级谱 + S134 + S049）复跑，chosen/state/Rwp/BIC/admissible 与 `x_integrated_eval.json` **8/8 逐位一致**。
- 205 条 / real45 / synth140 / 四谱专项产物均保持只读，未覆盖任何生产快照与 tracked 基线。

## 交付清单（供独立复核）

1. `research/reports/STAGE_AB_SHADOW_2026-12-27.md`
2. `research/synth_bank/stage_ab_shadow_diff.json`
3. `research/synth_bank/stage_ab_shadow_205.json`
4. `research/synth_bank/stage_ab_auto_real_shadow.json`
5. `research/synth_bank/stage_ab_shadow_four.json`
6. **本轮新增 28 次硬门逐条明细**：`research/synth_bank/stage_d_d1_hard_gates.csv` 与 `.json`
7. 本轮审计报告 `research/reports/STAGE_D_INDEPENDENT_AUDIT_2026-12-27.md`，及 D2/D3/D4/D5 JSON。

## 开关建议（维持你的判断，不自行启用）

- `BMDRT_POOL_PARITY`：调用路径与资源开销已核对（仅 batch2 +1 模型，67 条实跑、138 条显式 unrun，seed 与旧结果零漂移），可进入生产评审；默认仍关。
- `BMDRT_WINDOW_GATE_SHADOW`：D1 逐条核验未发现误杀，但「环氧化-0.7V chosen 回退且 Rwp 变差」属科学判据取舍，是否接受应由你决定；默认仍关。
- 环氧化-1V X-K1 维持 B 态；生产快照、git 提交与推送均不动。
