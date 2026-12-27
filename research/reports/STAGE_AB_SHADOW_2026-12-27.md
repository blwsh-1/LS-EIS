# Stage A/B 候选池对等性与特殊弧窗口门控——影子验证报告（2026-12-27）

> **生产默认行为未改变**：两项修正均以环境变量开关落地，默认关闭；不提交、不推送、不改生产池/门控/快照。
> 开关：`BMDRT_POOL_PARITY=1`（Stage A）、`BMDRT_WINDOW_GATE_SHADOW=1`（Stage B）。

## 1. 代码落地（影子开关）

| 阶段 | 文件 | 改动 |
|---|---|---|
| A | `app/panel/fit_route.py` | 新增 `V_PARITY_POOL=('V-K2-ZARC-W',)`、`pool_parity_enabled()`；打开时把 `V-K2-ZARC-W` 与 `X-QSER-K2-ZARC-W` 同放 batch2，共享同一预算/权重/门控 |
| A | `app/panel/fit_pipeline.py` | `seed_basis`：parity 新增模型不占既有模型 seed 编号，单独给 `900+` 槽位；既有 V/P/N/T/X 编号逐位不变 |
| B | `app/panel/fit_decide.py` | 新增 `window_gate_shadow_enabled()`、`candidate_relaxation_scales(model, params)`、`candidate_window_evidence(model, params, f)`；`_slow_tau` / `_tau_list` 在 shadow 下把 X 特殊弧形式 τ 纳入同一窗口/间距判决；`diag[m]['candidate_window']` 输出候选级证据；整谱 `window_evidence.insufficient` 仍只由独立频段/DRT 证据给出 |
| 测试 | `tests/test_pool_parity_window_shadow.py` | 6 项测试（池对等、seed 不漂移、尺度接口、X 免检消除、候选级风险不升级整谱、σ→0 退化等价），注册进 `tests/run_all.py` |

**测试**：139 通过，0 失败。

## 2. 四条 MoO3 实谱三路对照（`stage_ab_shadow_four.json`）

| 谱 | 生产基线 | A（池对等） | B（窗口门） | A+B |
|---|---|---|---|---|
| MoO3-OER-0.7V | X-QSER-K2-ZARC-W / C | **V-K2-ZARC-W / C** | X-K2 / C | **V-K2-ZARC-W / C** |
| MoO3-环氧化-0.7V | X-QSER-K1-ZARC-W / C | X-K1 / C | **T15_bmdrt_adr / C** | **T15_bmdrt_adr / C** |
| MoO3-环氧化-0.8V | X-QSER-K1-ZARC-W / C | **V-K2-ZARC-W / C** | X-K1 / C | **V-K2-ZARC-W / C** |
| MoO3-环氧化-1V | X-QSER-K1-ZARC-W / B | X-K1 / B | X-K1 / B | **X-K1 / B** |

A+B 下三条 X 变化全部回退，仅环氧化-1V 保留 X-K1/B（采纳裕量 1.49×、n1=1.0 活跃约束、`x_state_cap` 封顶 B，未升级）。

关键对照细节（A+B）：
- 环氧化-0.7V：`V-K1-ZARC-W` 与 `X-QSER-K1-ZARC-W` 同时触发「弧尾外推」（外推比 6.32× / 6.77×，`source=zarc` / `x_formal`）；`V-K2-ZARC-W` 与 `X-QSER-K2-ZARC-W` 同时因 R1 标准误 ±57%/±58% 被剔 → 无 X 特例，chosen 回退原 T15/C。
- OER-0.7V：`V-K2-ZARC-W` 2.0181% vs `X-QSER-K2-ZARC-W` 2.0160%（ΔBIC −0.25），两者同过门，`simple_rank_key` 按简约优先取 V-K2-ZARC-W。
- 环氧化-0.8V：`V-K2-ZARC-W` 1.7178% 胜 `X-QSER-K1-ZARC-W` 1.9468%；`X-QSER-K2-ZARC-W` 虽 1.3461% 但 R1 标准误 ±90% 被剔。
- 环氧化-1V：`X-QSER-K1-ZARC-W` 的 `candidate_window` 为 `inside`（无尾部外推风险），其余 V/X 候选门控对称；B 态不变。

## 3. 205 条全量影子回归（`stage_ab_shadow_205.json` / `stage_ab_shadow_diff.json`）

对比基线 `x_integrated_eval.json`（生产默认）：

| 指标 | 结果 |
|---|---|
| chosen 变化 | **8**（全部在 real45；7 条改为 `V-K2-ZARC-W`，1 条为环氧化-0.7V 回退 T15） |
| state 变化 | **2**（均为新候选带来的真实改善：`EIS_state_III_25C01__last` C→A 11.122%→10.022%；`EIS_state_I_25C08__first` B→A 3.781%→3.365%，两条 V-K2-ZARC-W 均无硬门） |
| admissible 变化 | 18（16 条新增 `V-K2-ZARC-W`，1 条环氧化-0.7V 移除 X-K1，1 条 S134_pads_v3 移除 X-K2） |
| 既有候选 Rwp/BIC 漂移 | **0**（逐位一致，seed 不漂移） |
| `search_complete` / `early_stop` | 205/205 完全一致 |
| `unrun_models` 差异 | 仅在 138 条未升 batch2 的谱上多出 `V-K2-ZARC-W`；升 batch2 的 67 条全部实际运行 |
| 运行错误 | 0 |

Stage B 门控实际生效：在 24 条谱上给 X 候选新增硬门（19 条「弧尾外推」：X-K1 8 条、X-K2 11 条；9 条「多弧 τ 间距重合退化」：均为 X-K2），包括 S134_pads_v3 的 X-K2（0.45 dec）被剔出其 admissible。

**synth140 命中率完全不变**：strict 85/140（60.7%，可命中上限 130）、family 111/140（79.3%）、oracle 容差 139/140（99.3%）、状态 A98/B42/C0。

**AUTO_REAL 45 条**（`stage_ab_auto_real_shadow.json`）：与当前生产 AUTO_REAL（`auto_real_gate_recheck_xint_20261227.json`）相比，chosen 变 8 条、state 变 2 条、admissible 变 10 条，与 AUTO 影子 205 的 real45 子集**逐条一致**；无额外变化。（脚本自带对照的 12 条变化是相对于 12-23 旧基线，非本轮生产基线。）

## 4. 验收标准核对

| 检查项 | 验收要求 | 影子结果 |
|---|---|---|
| 候选池 | X-K2 与 V-K2-W 对等运行 | 通过：同入 batch2、同预算/门控，67 条全部实跑，138 条显式记 unrun |
| 门控 | X 特殊弧不再有无条件尾部风险豁免 | 通过：X 与 V 同判据，28 次新增硬门落在 24 条谱 |
| 等价类 | σ→0 等退化不重复计为独立拓扑 | 通过：注册别名 3 个 + σ→0 恒等单测；X-K2 σ1=0 退化已在 P3 审计记录 |
| 初始化 | 旧候选 seed 和结果不漂移 | 通过：205 条既有候选 Rwp/BIC 逐位一致 + 单测 |
| 205 回归 | 无未解释的 chosen/state 变化 | 通过：8 chosen + 2 state 全部可追溯到 V-K2-W 新候选或 X 门控对称化 |
| MoO3 四谱 | 每条变化可追溯 | 通过：2 条候选覆盖、1 条门控豁免、1 条持续形状增益但 B 态封顶 |
| 生产状态 | 仅影子验证通过后才考虑启用 | 通过：两个开关默认关闭，未提交/未推送/未改生产快照 |

## 5. 结论与待决

影子验证在 A、B 两阶段均达到验收标准，且未发现旧候选退化或状态异常放宽。下一步是否把 `BMDRT_POOL_PARITY=1` 与 `BMDRT_WINDOW_GATE_SHADOW=1` 设为生产默认，仍需独立审查后决定；在此之前保持默认关闭。

注意：若启用 Stage A，两处真实谱会由 C→A / B→A（新增 V-K2-ZARC-W 候选的真实改进），需在正式发布说明中列明；启用 Stage B 会移除部分 X 候选的 admissible（含合成 S134 与环氧化-0.7V），属门控对称化的预期收紧。
