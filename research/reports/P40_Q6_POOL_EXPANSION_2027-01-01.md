# P40：Q6 二档批二证据扩池（2027-01-01）

## 1. 结论

按评审 Q6 的口径——**保留原二档核心作兜底、不按短期胜出频率替换核心、只增补有独立证据支撑的模型**——把 Q2 真实全池审计（P36）漏判干净胜出对应的 **6 个模型加入批二**（不进批一、不占批一早停窗口、不参与首轮指纹）。默认开启，回滚开关 `BMDRT_Q6_POOL=0`。

在 Q2 真实 63 条 ON/OFF 紧邻配对评估上效果非常显著：
- P36 漏掉的 **10 个池外干净胜出全部找回（10/10 成为 chosen）**，此前已恢复的 **32/32 全部守住**；
- 相对全池 oracle 的竞争带命中（BIC ≤ oracle_best_BIC + 6）在 60 条有 oracle 可采纳解的谱上从 **45/60（75%）→ 59/60（98.3%）**（全 63 条口径同为 45 → 59）；
- **6 个新增模型每一个都至少当选过一次 chosen**（合计贡献全部 14 处 chosen 改动），没有“凑数零产出”模型；
- 代价：无缓存配对计时（18 条真实谱）墙钟 **57.6 → 73.9 s（均值比 1.28×，配对比值中位 1.21×，实跑拟合 26.2 → 30.8 次/谱）**。这是为覆盖真实谱结构付出的明确算力成本，不能忽略。

## 2. 扩池内容（`fit_route.py`）

新增常量 `Q6_POOL_REVISION = 'q6_evidence_v1'`、`Q6_B2_MODELS`（加入 `b2_core` 位于 `X_POOL_MODELS` 之后、`LOW_PRIORITY_MODELS` 之前），`q6_pool_enabled()` 读 `BMDRT_Q6_POOL`（默认 `'1'`，`0/false/no/off` 回滚）。

| 模型 | 参数量 | 证据来源 | Q2 63 条实测 fitted / pass_gate / chosen |
|---|---:|---|---:|
| `X-QSER-K2-ZARC-Ws` | 9 | Q2 干净胜出 **4 次**（原池只有 W 版 `X-QSER-K2-ZARC-W`，缺短尾 Ws） | 56 / 12 / **4** |
| `V-K2-ZARC-W` | 8 | Q2 干净胜出 2 次 + 批二已有 `X-QSER-K2-ZARC-W` 的 V 对等对照（原需 `BMDRT_POOL_PARITY=1` 才进池；与 parity 开关叠加自动去重） | 56 / 12 / **5** |
| `V-K1-ZARC-Ws` | 6 | Q2 干净胜出 1 次 + Q7 彻底模式在环氧化-0.8V 独立复核印证（−27.3 BIC） | 56 / 7 / **1** |
| `N-nested2-Qb` | 9 | Q2 干净胜出 1 次（嵌套 Qb 支路代表） | 56 / 1 / **1** |
| `X-RSER-K3-ZARC-W` | 11 | 三源印证：Q2 干净胜出 + Q13 C4 专题 state_IV（−26.1 BIC）+ Q7 彻底模式 | 56 / 2 / **2** |
| `V-K4-ZARC-L` | 14 | Q2 干净胜出（`EIS_state_I_25C08__first` 全池 ΔBIC +610）；**注意不按 L 指纹门控**（该谱 `hf_phase=-10.2°` 为容抗，按 L 证据门控会漏掉它），放批二靠 C4/前瞻/批二早停约束 | 56 / 1 / **1** |

默认池规模（无 extra 时）：`pool 22 → 28`、`batch1` 17 不变、`batch2 5 → 11`。
`route` 新增 `pool_revision`（`q6_evidence_v1` / `pre_q6`）；`rule_fingerprint` 纳入 `Q6_POOL_REVISION` 与 `q6_pool_enabled()` 实际状态。`BMDRT_ROUTE_P9=0` 的旧回滚路径保持原集合不动。

## 3. 真实 63 条 A/B 结果（`q6_pool_eval.py` → `q6_pool_eval_real63.json`）

方法：每条谱在同一 worker 任务内先跑 OFF（`BMDRT_Q6_POOL=0`）再跑 ON（默认），共用进程内/磁盘缓存同源基础拟合；全池 oracle 基准取 P36 `real_fullpool_audit.json` 的 `oracle_best_bic` 与 `clean_winner`。
（修正记录：原审计 JSON 的 `band_models` 截断为前 12 个，不能直接当竞争带名单；本报告统一按 `BIC ≤ oracle_best_BIC + 6` 判定。）

| 指标 | OFF（Q5 批二） | ON（Q6 批二） |
|---|---:|---:|
| 竞争带命中（60 条有 oracle 可采纳解分母） | 45/60（75.0%） | **59/60（98.3%）** |
| 竞争带命中（全 63 条） | 45/63 | **59/63** |
| 干净胜出命中 chosen（42 条有干净胜出的分母） | 32/42 | **42/42** |
| 其中 P36 原 `not_run` 10 条：chosen=cw / 已拟合 cw / 带内 | 0 / 0 / 0 | **10 / 10 / 10** |
| 其中 P36 原 `recovered` 32 条：chosen=cw / 带内 | 32 / 32 | **32 / 32**（零回退） |
| chosen 变化条数 | — | **14 条，14/14 chosen 的 BIC 均改善**（BIC 平均改善幅度大） |
| 状态分布 A / B / C | 22 / 8 / 33 | 22 / 10 / 31 |
| 状态细项变化 | — | 升 5：`C→A` 1（OER-1.1V）、`C→B` 3、`B→A` 1（I_25C08）；降 2：`A→C` 2 |
| 均实跑候选数 | 24.71 | 29.03（+4.32/谱） |
| 均墙钟（同任务紧邻、含缓存复用） | 15.54 s | 17.78 s（1.144×） |

典型找回（OFF → ON）：
- `EIS_state_I_25C08__first`：`P-arcRL` B（−830.9，rwp 3.78%）→ `V-K4-ZARC-L` **A**（−1441.0，rwp **0.264%**，BIC 改善 **610**）；
- `MoO3-OER-1.1V`：`P-3branch` C → `X-QSER-K2-ZARC-Ws` **A**（BIC −1095.5 → **−1337.2**，rwp 1.33% → **0.494%**）；
- `MoO3-OER-1.2V`、`环氧化-1.2V`：同换到 `X-QSER-K2-ZARC-Ws`（各自 BIC 更优或带内）；
- `EIS_state_IV_35C02__first`：→ `X-RSER-K3-ZARC-W`（−946.7，rwp 2.20%，state 仍 C，与调度路线一致）；
- `EIS_state_IX_35C01__first`：连 Q8 救出的 `N-nested2-R`（−811.4）也被池内更优的 `V-K2-ZARC-W`（−854.0）取代。

## 4. 两条 `A→C`（chosen 未变）的归因与处理（不隐瞒）

以下两条 chosen 和它的 BIC/Rwp **完全没变**，且 chosen 本身就是全池 oracle 最优：
- `2emc:2EMC1-1_100mA`：chosen 仍为 `V-K1-ZARC-L`（BIC −663.5，rwp 6.58%），A→C；
- `moo3:MoO3-OER-0.8V`：chosen 仍为 `N-nested2-R`（BIC −1053.9，rwp 1.64%），A→C。

原因：扩池后 `V-K4-ZARC-L` 在这两条谱上被拟合出来（**在该两谱上未过硬门**，63 条里 `V-K4-ZARC-L` 仅 1 条过硬门即 I_25C08），全谱 Rwp 略低（6.03 vs 6.58；1.02 vs 1.64），触发 `adopt_gate` 既有的 `mid` 侧翼门（`adopt_pool` 按设计包含硬门剔除候选，S2 只排除“多起点不稳/未收敛”两类 flag）：chosen 中段残差 vs `V-K4-ZARC-L` 中段为 2.085% vs 1.118%（差 1.86×）和 1.158% vs 0.185%（差 6.26×），且全谱差 ≥ `FRONT_RWP_DELTA`，于是判 chosen“两端靠扩散/感抗吸收、中段结构仍缺” → `state='C'`。

这是 **`adopt_gate` 中段侧翼引用高参未过门模型**的规则效应被新模型触发，不是拟合或选模退化。本次**不为了消除这两条 C 去改 `adopt_gate` 阈值**（避免为指标放松判据）；列入后续规则评审候选问题：“中段侧翼参考池是否应只统计硬门可采纳或限制参数可辨识模型”，留专家评审/单独 A/B 裁决。

## 5. 合成 140 影响

`route_auto_synth140_20270101_q6.json`（Q8 也默认开，0 error，wall 373.2 s 含大量磁盘缓存命中）：

| 指标 | Q5（无 Q8 无 Q6） | Q6 批次 |
|---|---:|---:|
| strict / named | 83 / 80 | 84 / 81 |
| 同族 | 110（78.6%） | 108（77.1%） |
| oracle_tol（容差） | 139/140 | **140/140（有效 122/122）100%**（与 Q8 持平） |
| 状态 A/B/C/D | 99 / 41 / 0 / 0 | 98 / 42 / 0 / 0 |

与 Q5 相比 chosen/state 不同的 5 条：S076、S069（Q8 复核作用，已在 P39 归因），以及 Q6 扩池带来的 3 条 `V-K1-ZARC-Ws` 进入 chosen：
- `S111_p40_v0`（真值 p40 无库模型）：rwp 1.4659 → **1.3377**（拟合明显变好，B 不变，仍非 strict）；
- `S131_pads_v0`：`P-arcLpar`（0.7438）→ `V-K1-ZARC-Ws`（0.7383 略好，B 不变，同族命中 P→V 少 1）；
- `S140_pads_v9`：`P-arcRL-mix`（rwp 1.5738）→ `V-K1-ZARC-Ws`（rwp 1.6465 略高但参数更少/BIC 带内简约优先，B 不变，同族 P→V 少 1）。
合成 strict 本身不受 Q6 负面冲击（C/D 保持 0，oracle 容差保持 100%），同族 −2 来自上述 pads 的 B 态 V/P 竞争。

## 6. 三张主表与无缓存计时表刷新（当前默认 Q5+Q8+Q6 全口径）

只刷新了受影响列；`sched`、`oracle`、`oracle_policy` 三列在 **42/42 上 chosen 完全不变**（与旧主表核对，oracle 列亦 0 变化）。`prod` 列变化：moo3 6 条、real22 6 条、stress 0 条，全部是 Q6 扩池（含 Q8）带来的 chosen 改善或带内更新。

**最有价值的交叉验证：prod AUTO 与全库 L0 调度器（sched）的 chosen 一致率大幅收敛**：

| 数据集 | prod 与 sched chosen 一致（旧 → 新） | sched 质量（不变） |
|---|---|---|
| moo3 | 8/14 → **13/14** | silent 0、recall 1.0、regret max 4.36、带内误杀 0 |
| real22 | 14/22 → **20/22** | silent 0、recall 1.0、regret max 5.93、带内误杀 1（ID30） |
| stress | 5/6 → 5/6 | silent 0、recall 1.0、regret max 0.61、带内误杀 0 |
| 合计 | **27/42（64.3%）→ 38/42（90.5%）** | 三张表全部 silent 0、截断 0 |

**无缓存计时（`BMDRT_FIT_CACHE_DIR=`，6 workers，prod/sched 新跑）与代价说明**：
- 新的无缓存均值：moo3 prod 66.7 / sched 58.1 s（sched/prod 0.87×）；real22 prod 70.9 / sched 48.9 s（0.69×）；stress prod 81.9 / sched 63.2 s（0.77×）。
- prod 无缓存墙钟相比 P37 时的约 50 / 50 / 61 s 水平上升，来自 **Q8 复核 + Q6 批二扩池**叠加；扩池单项的无缓存净代价由 `q6_timing_uncached.py` 实测：**18 对真实谱 OFF 57.64 s → ON 73.93 s（比值 1.28×、配对比值中位 1.21×）**。
- 战略含义（供 Q15 参考）：在真实谱上“用固定批二扩池补覆盖”与“直接用 L0 全覆盖 → 晋级 L1 的调度路线”相比，**调度路线如今反而更便宜（无缓存 48.9–63.2 s vs prod 66.7–81.9 s）**，且 silent 0、recall 1.0；是否把默认 AUTO 切到调度路线仍是独立决策（本次不改 `BMDRT_SCHED` 默认 `off`）。

## 7. 测试与文件

- 测试更新：`test_route.py`（池尺寸、Q6 成员、S066/S097/G04 未跑集合按集合核对）、
  `test_pool_parity_window_shadow.py`（parity 与 Q6 叠加去重）、`test_x_state_guard.py`（X 计数默认 4，Q6=0 时 2，均只在批二）。
- 新增 `tests/test_q6_pool.py`（3 项：universe 成员与批二归属、env 回滚与 parity 去重/blocked 行为、`rule_fingerprint` 随开关变化），注册进 `run_all.py`。
- **核心全套 `tests/run_all.py`：215 通过 / 0 失败（163.3 s）**。
- 代码/工具/数据：
  - `app/panel/fit_route.py`、`app/panel/fit_decide.py`
  - `research/tools/q6_pool_eval.py`、`q6_timing_uncached.py`
  - `research/synth_bank/q6_pool_eval_real63.json`、`q6_timing_uncached.json`、`route_auto_synth140_20270101_q6.json`、刷新后的 `sched_eval_{ds}.json` 与 `sched_eval_{ds}_uncached.json`
- 回滚：`set BMDRT_Q6_POOL=0`（只回滚 Q6 批二扩池，保留 Q5/Q8）。
