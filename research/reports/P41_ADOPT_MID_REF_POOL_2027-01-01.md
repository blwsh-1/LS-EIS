# P41：`adopt_gate` 中段侧翼（mid）参考池口径评审与落地（2027-01-01）

## 0. 结论速览

- **不采纳「mid 参考池只统计硬门可采纳模型」**（P40 字面候选方案）：它会把真实 63 条上 10 条 `mid` 判 C 中的 **9 条**直接放成 A/B，其中包括多条有强证据的真欠拟合（chosen Rwp 9.95%–11.53%、侧翼中段好 4.6–5.7× 且 BIC 好 27–41），放松过度。
- **采纳并落地窄规则 `q16_mid_bic_v1`**（默认开，回滚 `BMDRT_ADOPT_MID_REF=legacy`）：
  **全谱 Rwp 门的参考池与 `adopt_gate` 全部阈值一律不动**（遵守 Q16「全谱 adopt_ref 暂不扩大」），只给中段侧翼的参考池（`band_by_model`）增加一条 BIC 竞争约束——
  被硬门剔除的侧翼，只有在其 **BIC 不输给 chosen 超过 `STATE_EQUIV_DBIC`（=6，代码已有常量）** 时，才可作为「chosen 中段结构缺失」的对照证据。过全部门且中段更好的可用候选不受此限。
- **真实 63 条效果（实跑 `fit_spectrum` 验证，非仅离线推算）**：
  - `chosen` **63/63 不变**，BIC/Rwp 不变，拟合数与耗时不变（只改下游判决参考集）；
  - 状态由 **A22/B10/C31 → A26/B11/C26**（`mid` 判 C 从 10 条减到 5 条：4 条 C→A、1 条 C→B）；
  - 未发生状态变化的 58 条，`adopt` 字典与旧口径**逐字段完全一致**；
  - P40 Q6 扩池引入的两条 A→C 之一 `2EMC1-1_100mA` 恢复为 **A**；另一条 `MoO3-OER-0.8V` **维持 C**——因为它的侧翼不只是中段好，BIC 还比 chosen **好 81–94**，属于有强统计证据支撑的结构缺失警告，不应为消除 C 而消掉。
- **代价/明确披露的行为变化**：`mid` 门的原始经典正例 `2EMC1-1_200mA`（及同族 50mA）在新口径下也由 C 变 A（原因见 §3.3）；如需回到旧行为可一键 `BMDRT_ADOPT_MID_REF=legacy`。
- **合成 140**：**数学上可证明 100% 不变**（Q6 运行结果 A98/B42、无一条 C、`adopt` 全为 `None`、`mid` 触发为 0；收缩 `mid` 池只会减少 `adopt` 拦截，不会把 `adopt=None` 变成非空）。
- **测试**：新增 `tests/test_adopt_mid_ref.py` 3 项，核心全套 **218 通过 / 0 失败**（158.8 s）。

## 1. 问题边界与评审原则

P40 Q6 批二扩池后，出现 2 条 `chosen` 不变、且 chosen 本身就是全池 oracle 最佳可采纳 BIC 模型的 `A→C`：
- `2emc:2EMC1-1_100mA`（chosen `V-K1-ZARC-L`，BIC −663.5，rwp 6.58%）；
- `moo3:MoO3-OER-0.8V`（chosen `N-nested2-R`，BIC −1053.9，rwp 1.64%）。

两者都被扩池新引入的 14 参数 `V-K4-ZARC-L`（硬门未过）触发 `adopt_gate` 的中段侧翼门（`gate='mid'`）。P40 未松阈值掩盖，留下评审问题：「中段侧翼参考池是否应只统计硬门可采纳模型」。

既有约束（必须同时遵守）：
- **Q16 专家决议**（`docs/优化计划.md`）：全谱 `adopt_ref` 暂不扩大到所有硬门（P29/P30 已证明剔除贴界/R SE/弧尾外推等参考会让 12/40 条 adopt 恒过、放行 16% Rwp 欠拟合）；后续按硬门类型/场景逐项研究，每类需反例与回归。
- **不松 `adopt_gate` 阈值**：`ADOPT_RATIO=1.5`、`ADOPT_DELTA=0.8`、`MID_FLANK_MIN_RATIO=1.8`、`MID_FLANK_MIN_GAP=0.5`、`FRONT_RWP_DELTA=0.3` 全部不动。

## 2. 评审方法

1. 用当前默认 AUTO 对 P36 真实 63 条跑一次 `fit_spectrum`（7 进程），落盘每个候选的 `rwp_w`、`bic`、`band`（低/中/高相对 RMS）、`hard` 硬门列表、`rel_se` 等画像：`research/synth_bank/adopt_mid_pool_audit_real63.json`（采集工具 `research/tools/adopt_mid_pool_audit.py`）。
2. 离线模拟时**直接调用原模块 `fd.adopt_gate` 与 `fd.result_state`**，不自己重写判据：
   - `adopt_gate(chosen, rwp_by_model={全谱池}, band_by_model={中段子池})` 天然支持全谱参考池与中段参考池解耦；
   - 先验证旧口径下重算的 `adopt` 与 `decide` 原输出 **63/63 完全相等**（`eq=True`），且 `current` 策略离线状态精确复现 P40 的 **A22/B10/C31**；
   - 再在固定 `chosen`、固定全谱参考池（`adopt_ref_pool` stable）下，比较不同 `band_by_model` 子池规则。
3. 新口径实现后，再跑**实跑验证**（`adopt_mid_pool_audit.py --verify-live`，直接调 `fe.fit_spectrum` 并抽查 `BMDRT_ADOPT_MID_REF=legacy` 实跑回滚），结果见 `research/synth_bank/adopt_mid_ref_live_verify.json`。

## 3. 10 条 `mid` 判 C 的证据分层

当前默认下，真实 63 条共有 **10 条**由 `gate='mid'` 判为 C（若 `adopt` 通过本可为 A 或 B）。它们恰好分成证据方向相反的两组（明细 JSON：`adopt_mid_pool_policies_real63.json`）：

### 3.1 证据强组（5 条，新口径保持 C）

这些谱的侧翼模型不仅中段残差大幅下降，**其整体 BIC 也显著优于 chosen**（chosen 虽是全池最佳可采纳 BIC 模型，但存在整体拟合明显更好的未过门模型）：

| 谱 | chosen（rwp / mid%） | 代表合格侧翼（mid% / 中段倍率 / 相对 chosen ΔBIC） | 新口径 |
|---|---|---|---|
| `state_III_25C01__first` | `V-K1-ZARC-W`（9.95% / 3.53） | `V-K4-ZARC-L`（0.618 / 5.71× / **−34.0**），另有 16 个其它合格侧翼 ΔBIC 全在 −33.6～−53.0 | **保持 C** |
| `state_II_25C01__first` | `V-K1-ZARC-W`（11.53% / 5.28） | `V-K3-ZARC`（1.148 / 4.60× / **−27.4**）等多模型，BIC 好 22–31 | **保持 C** |
| `MoO3-OER-0.8V` | `N-nested2-R`（1.64% / 1.158） | `V-K4-ZARC-L`（0.185 / **6.26×** / **−81.3**）、`X-RSER-K3-ZARC-W`（0.202 / 5.73× / **−93.7**） | **保持 C** |
| `MoO3-OER-0.7V` | `T16_bmdrt_nested2`（1.875% / 1.255） | `P-2arc-LR`（0.596 / 2.11× / **−111.4**，**R SE max 仅 10%**，唯一硬门是单弧 R 贴下界）、`X-RSER-K3-ZARC-W`（ΔBIC −65.2） | **保持 C** |
| `zenodo:...EIS_state_III_25C02__last` | `V-K2-ZARC-W`（6.94% / 1.363） | `V-K4-ZARC-L`（0.399 / 3.42× / **−30.4**，全谱差 1.52pp） | **保持 C** |

典型说明：`MoO3-OER-0.8V` 若按 P40 字面「只用可采纳模型」或按「扩池两条都消 C」思路放松成 A，就会放走一个 BIC 好 81–94、中段残差好 6 倍的真实更优盆地；`MoO3-OER-0.7V` 的 `P-2arc-LR` 连 R SE 都很干净（max 10%，只是其中一个弧退化成短路 R→0 才触硬门），BIC 好 111 且中段好 2.1×，是非常可靠的「少算了一个中频过程」信号。

### 3.2 证据反向组（5 条，新口径放松 C→A/B）

这 5 条的**所有**满足原 mid 数值条件的侧翼候选，BIC 全都**输给 chosen**（ΔBIC > +6），且电阻不可辨识普遍严重（3–4 个 R 的 SE 全在 130%–3000%）：

| 谱 | chosen（BIC / rwp% / mid%） | 全部合格侧翼（mid% / ΔBIC / R SE 情况） | 新状态 |
|---|---|---|---|
| `state_VI_25C42__first` | `V-K1-ZARC`（−385.0 / 26.25 / 6.14） | 仅 `P-2arc-LR`（3.11 / **+20.6** / 3 个 R 中 2 个 SE>100%） | C → **B** |
| `state_VII_25C07__first` | `N-nested2-Qb`（−613.9 / 9.16 / 1.67） | 仅 `V-K4-ZARC-L`（0.835 / **+6.7** / 4/4 R SE>100%，最大 2198%） | C → **A** |
| `2EMC1-1_100mA`（Q6 新增 A→C） | `V-K1-ZARC-L`（−663.5 / 6.58 / 2.09） | 仅 `V-K4-ZARC-L`（1.12 / **+22.9** / 4/4 R SE 138–707%） | C → **A** |
| `2EMC1-1_200mA`（原经典正例） | `V-K1-ZARC-L`（−605.1 / 8.54 / 2.44） | `V-K3-ZARC-L`（1.21 / **+17.9** / 3/3 R SE 260–675%）；`V-K4-ZARC-L`（**+30.9**） | C → **A** |
| `2EMC1-1_50mA` | `V-K1-ZARC-L`（−634.1 / 7.51 / 2.65） | `V-K4-ZARC-L`（1.17 / **+22.0**）；`V-K3-ZARC-L`（1.19 / **+9.1** / 2/3 R SE>50%） | C → **A** |

物理/统计逻辑：一个模型用 11–14 个参数去拟合，结果**整体似然（BIC）比 chosen 还差 6.7–30.9**、电阻参数全部不可辨识，它在中段那一点残差下降完全可能来自参数挤压/补偿，而不是「找到了 chosen 漏掉的结构」。用它推翻一个**过了全部硬门、且是 chosen 全池 BIC 最优可采纳**的模型，证据方向是反的。这 5 条里 chosen 与 P36 全池 oracle 最佳可采纳模型的 BIC 差全部为 0（它们就是全池最优可采纳模型）。

### 3.3 明确披露：经典正例 `2EMC1-1_200mA` 状态变化

`adopt_gate` 2026-12-07 设计 `mid` 门时的 docstring 例子就是 `2EMC1-1_200mA`（原文写 `0200mA`）的 `V-K1-ZARC-L` vs `V-K3-ZARC-L`（全谱 8.54 vs 8.16、中段 2.44 vs 1.21 = 2.03×）。本次审计发现该例的 `V-K3-ZARC-L` 当时同样具有 `ΔBIC = +17.9` 且 3 个 R SE 为 260%–675%。因此本规则会一致地把它与 `100mA`/`50mA` 一起归为「BIC 竞争带外的硬门侧翼」，使 `2EMC1-1_200mA` 由 C 变为 A。

这是规则一致性的直接结果，不是单独为某条谱开后门：若领域专家后续坚持 `2EMC` 这类「同族多电流下 K1-L 系统性缺中频弧」应当保留 C，可用 `BMDRT_ADOPT_MID_REF=legacy` 回滚，或另提「同系列跨条件一致性证据」独立规则，而不靠 BIC 更差的模型单次举证。

## 4. 候选口径横向对比（真实 63 条）

| 候选 `mid` 子池规则 | 状态分布 A/B/C/D | 相对旧口径状态变化 | 评价 |
|---|---|---|---|
| `current`（旧：与全谱参考池相同） | 22 / 10 / 31 / 0 | — | 含 5 条证据反向的 C |
| `admissible_only`（P40 字面候选：只统计过硬门者） | 29 / 12 / 22 / 0 | 9 条 C 全部放成 A/B | **否决**：连 §3.1 证据最强组也几乎全部放走 |
| `bic_le_0`（硬门侧翼须 ΔBIC ≤ 0） | 26 / 11 / 26 / 0 | 5 条（与 `bic_le_6` 完全相同） | 可行，但阈值 0 是新引入数字 |
| **`bic_le_6`（采用：硬门侧翼须 ΔBIC ≤ `STATE_EQUIV_DBIC`=6）** | **26 / 11 / 26 / 0** | **5 条（4 C→A、1 C→B）** | **推荐**：复用现有等价带常量、不造新阈值 |
| `bic_le_10` | 24 / 11 / 28 / 0 | 3 条（多保留 50mA、VII_25C07 的 BIC 差侧翼） | 不如 6 干净 |
| `bic_le_20` | 23 / 11 / 29 / 0 | 2 条 | 混入 +9.1/+17.9 的 BIC 劣势侧翼 |

稳健性说明：阈值在 **0 到 6** 之间任意取值，63 条结果完全一致（放松组最小 ΔBIC 为 +6.7，保留组相关侧翼 ΔBIC 均 ≤ −1.1），不是擦线调出来的点。

## 5. 代码改动与回滚

| 文件 | 改动 |
|---|---|
| `app/panel/fit_decide.py` | 新增 `ADOPT_MID_REF_REVISION='q16_mid_bic_v1'`、`adopt_mid_ref_policy()`（env `BMDRT_ADOPT_MID_REF`，默认 `'q16_bic'`、`legacy/0/off/old` 回旧）、`adopt_mid_ref_pool(chosen, fits, diag, base_pool)`；`decide()` 中 `band_by_model` 改由该子池提供，`rwp_by_model` 仍用原 `adopt_pool`；`rule_fingerprint` 纳入 `ADOPT_MID_REF_REVISION` 与实际策略（`DECISION_VERSION` 按仓库 Q5/Q6/Q8 惯例保持 `p9_decide_v1`）；修正 `adopt_gate` docstring 中与代码不符的「全谱比值 ≥1.2×」表述及侧翼池说明 |
| `app/panel/fit_models.py` | 修正 `FRONT_RWP_DELTA` 过时注释（原写「侧翼允许比 chosen 差多少」，实际代码是 `cur - rw >= 0.3`，即侧翼全谱至少比 chosen 好 0.3pp），**数值未动** |
| `tests/test_adopt_mid_ref.py`、`tests/run_all.py` | 新增 3 项测试并注册进 core |
| `research/tools/adopt_mid_pool_audit.py` | 采集 + `--verify-live` 实跑验证脚本 |

刻意不改的部分（保持一致性与职责边界）：
- `adopt_gate` 函数签名、`MID_FLANK_*` / `FRONT_RWP_DELTA` / `ADOPT_*` 所有阈值；
- 全谱 `adopt_ref_pool`（`stable` / `BMDRT_ADOPT_REF=legacy` 行为不变，遵守 Q16）；
- `panel_meta._adopt_of`：只服务 `rec['adopt'] is None` 的旧存档补算、不回写 state，沿用 P30 以来「旧补算口径不动」的原则；
- `fit_d7_v2.adoption_diagnostics`：Q11 只读诊断，其 docstring 明确声明参考全池含被硬门剔除者，与生产判决解耦，不动。

回滚方式：`set BMDRT_ADOPT_MID_REF=legacy`（立即恢复与旧版逐位一致的 `adopt` 与状态；无需重拟合缓存，磁盘 fit 缓存键不受判决规则影响）。

## 6. 影响面核验

### 6.1 真实 63 条实跑核验（`--verify-live`）
- `chosen` 差异 **0/63**；状态差异**恰好 5 条**（§3.2 表内 4 C→A、1 C→B）；其余 58 条 `adopt` 完全一致；
- legacy 实跑抽查：`2EMC1-1_100mA` 默认 `A (adopt=None)` → legacy 精确复原 `C (gate='mid', flank=V-K4-ZARC-L, mid_ratio=1.86)`；`VI_25C42__first` 默认 `B (adopt=None)` → legacy 精确复原 `C (mid)`。

### 6.2 三张主表（42 条）
用官方 `sched_eval.py --tasks prod,sched --resume --tags <出现过 C 的 tag>` 刷新并合并，与刷新前备份（`output/backup_sched_eval_q16mid/`）逐字段对比：
- **chosen、BIC、models、L1 池 100% 不变**；`sched` 42 行状态全不变；
- 仅 `real22` 两条 `prod` 的 `state`（及 `reason` 文本）变化：`EIS_state_VII_25C07__first` C→A、`EIS_state_VI_25C42__first` C→B；`prod` 与 `sched` chosen 一致率仍为 **38/42（90.5%）**；
- 三表门禁汇总指标 **100% 不变**：`silent_miss_total` 0/0/0、`admissible_recall_mean` 1.0、`regret_bic_max` 4.36/5.93/0.61、`l0_false_kill_band_total` 0/1/0。
- 注：主表 JSON 内的 `oracle`/`oracle_policy` 子记录状态字段、`sched_eval_*_uncached.json` 无缓存快照保留本次规则前记录（它们的 chosen/BIC/门禁指标均不受本规则影响，仅个别行的 `state` 标签为旧参考池口径）。

### 6.3 合成 140
当前 Q6 结果 A98/B42、C/D 为 0、`adopt` 全为 `None`；新规则只会使 `adopt` 从非空变 `None`、不会反向产生拦截，因此 140 条的 `adopt`、`state`、`chosen` 均可证明完全不变（无需重跑）。

## 7. 测试

- 新增 `tests/test_adopt_mid_ref.py`（3 项）：
  1. 子池过滤边界（ΔBIC=6.0 入带 / 6.01 出带、BIC 更优硬门侧翼保留、chosen 恒在、非有限 BIC 兜底、legacy 与上游 `stable` 池交互）；
  2. `decide` 端到端（BIC 差 +30 的硬门侧翼不再压 chosen 且 legacy 下仍压成 `gate='mid'`；BIC 好 −30 的硬门侧翼默认仍压成 `gate='mid'`）；
  3. `rule_fingerprint` 随 `BMDRT_ADOPT_MID_REF` 开关变化。
- 核心全套 `runtime/python.exe tests/run_all.py`：**218 通过 / 0 失败（158.8 s）**。
