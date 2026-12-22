# 阶段 B 报告：早停保护升级 + 真实谱逐条贡献分析

- 基准：Stage A 提交 `8964b5b`（`a453558` + Stage A 修复）
- 日期：2026-12-22
- 验收口径（用户原话）：**不因早停错误地宣称搜索完成，不遗漏已知有竞争力的拓扑**
- 冻结项（未动）：`K_MULT=1.40`、`VETO_ACF=0.65/VETO_BMR=2.5/VETO_TREND=0.30/VETO_RUN=0.28/VETO_BMR_FLOOR=1.0`、`EARLY_STOP_RWP_MULT=1.50`、`EARLY_STOP_GAP=0.10`、`STATE_EQUIV_DBIC=6.0`、`PRUNE_CORR=0.995`、判决层、`AUTO_REAL` 未开发
- 结论：**P1 早停保护升级完成并验收通过**；P2 真实 22 条逐条贡献分析完成；三组回归（140/20/22）与两套早停重放已按最终代码重跑；测试 **72 通过 / 0 失败**

---

## 0. 一句话总结

把「计算早停」与「搜索完成」拆成两个概念：早停时 route 必须如实写 `search_scope / search_complete / unrun_models`，且未跑过**必要竞争哨兵**不得宣称已排除；哨兵集合由 140/20/22 实证选出（`N-nested2-R`、`P-2arc-Win`、`P-par2-W`），其中 `P-par2-W` 是 Stage B 复审时由缺口 G04 实证后**补入**的（初版漏掉它会让 G04 早停在 0.4516 而丢掉已知可竞争的 0.4319）。首轮 `seed_basis` 与批一/整池统一（修掉 Stage A 发现的 seed 错位）。

---

## 1. 规则改变（`app/panel/fit_route.py`，未动任何冻结阈值）

### 1.1 模型三档分类

| 档 | 模型 | 批次 | 说明 |
|---|---|---|---|
| 核心（13） | `P-arcRL P-3arcRL P-arcRL1 P-arcLpar P-3branch P-ads P-arcRL-mix P-2arc-LR V-K1-ZARC-W N-nested1-W N-nested1-Ws T16_bmdrt_nested2 T17_bmdrt_nested1` | batch1 | 140 合成里最常被选中 |
| **必要竞争哨兵** | `N-nested2-R`、`P-2arc-Win`、**`P-par2-W`** | batch1 | **未运行不得宣称已排除**（判据第 6 条） |
| 低优先级特殊 | `P-4branch`、`T15_bmdrt_adr`、`P-RW`、`N-nested1-Wo` | batch2 | 140/20/22 中从未以干净拟合实质胜过批一，留批二；早停时未跑，route 如实写 `unrun_models` |

- 池集合与 P9 相同（20 个二档模型），只把 3 个哨兵从 b2 移到 b1。
- `blocked` 时 W 类（`P-RW / P-2arc-Win / P-par2-W`）从 b1、b2 一并剔除（证据矛盾，属"已验证的排除依据"，不算未跑哨兵）；`N-nested2-R` 是 NA，不受 blocked 影响。
- 实际批次规模：正常 b1 16 / b2 4（+首轮 3~7 个并入 b1）；blocked b1 15 / b2 3。

### 1.2 `_competition_report`（新增）

`dict(best, best_model, gain, competitors, unrun_sentinels)`：
- `best / best_model`：**已跑**、未 skipped、无 `gates.hard` 候选里 rwp 最小者；
- `gain`：chosen 相对 best 的劣化比例（0 表示 chosen 即已跑内最优）；
- `competitors`：`m != chosen` 且 `rwp < chosen·(1+EARLY_STOP_GAP)` 的可采纳候选 `[model, rwp, bic]`；
- `unrun_sentinels`：哨兵里缺 / skipped / 不在 ran 的模型。

> 口径注意：多个候选在 1e-7 量级并列时 `best_model` 取决于 `fits` 遍历顺序（S097 实测 `N-nested2-R` 与 `P-arcRL-mix` 并列 0.4296，`best_model` 取 `N-nested2-R` 或 `P-arcRL-mix` 由字典序/插入序决定，`gain` 均为 0）。测试断言写成「`best` ≈ 0.4296 且 `best_model in admissible`、`gain == 0.0`」，不绑死并列者名字。

### 1.3 `early_stop_check` 第 6 条 + `stopped_by`

原 5 条（状态 A/B、Rwp ≤ 1.50·noise、残差干净、批内最优差 ≤10%、首轮 A 稳定）不变；新增第 6 条：
> 必要竞争哨兵（`sentinels`，默认 `SENTINEL_MODELS`）都已运行且未 skipped；未跑者列出并 `fail`，文案 `必要竞争哨兵未运行（...）→ 不能宣称已排除竞争拓扑`。

`meta` 新增 `competition / competition_ok / unrun_sentinels / stopped_by`：
- `stopped_by='none'`：满足全部条件 → 真的早停；
- `stopped_by='competition'`：仅第 6 条失败（其它条件都过）→ 为跑哨兵继续；
- `stopped_by='conditions'`：其他条件失败（含 Rwp 超线等）→ 跑批二；
- `stopped_by='state'`：批一状态 C/D 不可采纳 → 必然不停。

**2026-12-22 复审修正**：`state` 分支原先一律写 `unrun_sentinels=全部哨兵 / competition_ok=False`，与「哨兵其实已跑」矛盾（真实 22 有 10 条 `stopped_by='state'`，哨兵都在 `fits` 里）。已改为调 `_competition_report` 按 fits 如实统计 → 这 10 条现在 `unrun_sentinels=[] / competition_ok=True`（仍是 `early_stop=False`，不影响行为）；并在 `test_early_stop_check_rules` 补了断言。

### 1.4 「计算早停」vs「搜索完成」：route 三个新字段

| 路径 | `search_scope` | `search_complete` | `unrun_models` |
|---|---|---|---|
| 不扩池（首轮 A 态直接返回） | `first_only` | `False`（恒） | 二档池里未跑的（多为 20 个） |
| 批一后早停 | `batch1_only` | `False` | `list(b2)`（通常 4 个或 3 个） |
| 批二跑完（整池） | `full_pool` | `(unrun_models == [])` | `[m for m in pool if m not in fits]` |

早停层（`early_stop`）只表示「计算可以停」；**是否搜索完成由 `search_complete` 单独回答**，三路径互斥且必写其一。回滚（`BMDRT_ROUTE_P9=0`）路径保持旧 12 键，不写这些字段（Stage A 行为不变）。

### 1.5 首轮 `seed_basis` 统一（修 Stage A §3 的 seed 错位）

`fit_spectrum_auto` 首轮改为 `fit_spectrum(..., seed_basis=_sb0)`，`_sb0 = escalation_batches(sel+extra, ft=ft)[0]`（仅 `_p9_enabled()`；回滚保持 `None` → 旧口径）。`fit_pipeline._seed_of`：V 模型按 V 子序列 `100+i`，其余按整池下标 `100+i`。
- 140：首轮 `first_state/first_rwp` **0 条**变化（140 首轮池里 V 模型为主）。
- 缺口 20：**4 条**首轮数值变（G08/G09/G14/G17，均因首轮里含非 V 模型），最终 chosen 仅 G08 变（见 §4.2）。
- 真实 22：首轮/最终 0 差异。

---

## 2. 哨兵选择的实证依据（P2：真实 22 逐条贡献分析）

详见 `research/reports/REAL22_CONTRIBUTION_ANALYSIS_2026-12-22.md`（365 行，逐条 7 列 + 新增候选命中统计，由 `research/tools/p9_real22_contribution.py` 只读重排旧归档生成，未重跑拟合）。要点：

| 指标 | 数值 |
|---|---|
| 谱数 / 扩池 | 22 / 22 |
| 首轮选中 / 批一 / 批二 | 13 / 8 / 1 |
| 拓扑改变（chosen 变） | 9 |
| 状态改变 | 4 |
| Rwp 改善 >5% | 7 |
| 首轮状态 | A12 / C10 |
| 最终状态 | A8 / B4 / C10 |
| 新增候选进入 admissible 次数前列 | P-par2-W 21、P-4branch 19、T15 16、V-K1-ZARC-W 14、P-arcRL1 14、N-nested1-W 13、P-arcLpar 11、T17 11、P-RW 10、N-nested2-R 6、N-nested1-Ws 6 |

**真实 22 归档里批二模型相对最终 chosen 的竞争状态**（新 `_stageb` 归档，逐模型统计；`hard`=被硬门剔除）：

| 模型 | 干净优于 chosen | 10% 内 | 更差 | 硬门剔除 |
|---|---|---|---|---|
| `N-nested2-R` | **1** | 3 | 2 | 16 |
| `T15_bmdrt_adr` | 1（2EMC1-1_5mA：29.05 vs P-RW 30.11，但 BIC 更差 −326 vs −337，C 态不采纳） | 0 | 15 | 6 |
| `P-2arc-Win` | 0 | 1 | 0 | 21 |
| `P-par2-W` | 0 | 1 | 20 | 1 |
| `P-4branch` | 0 | 0 | 19 | 3 |
| `N-nested1-Wo` | 0 | 1 | 3 | 18 |
| `P-RW`（首轮常带） | 0 | 1 | 13 | 8 |

- 真实 22 逐条计数（`rwp < chosen` 的条数 / 其中被硬门剔除）：`P-2arc-Win` 12 / 11（仅 `MoO3-环氧化-0.9V` 2.2728 vs 2.2787 干净但差 0.26%）；`N-nested2-R` 7 / 6（仅 `MoO3-OER-1.1V` 1.5871 vs 1.6229 干净）；`P-par2-W` 1 / 1；`N-nested1-Wo` 2 / 2；`T15_bmdrt_adr` 1 / 0（2EMC1-1_5mA，BIC 更差 −326 vs −337，C 态不采纳）；`P-RW`、`P-4branch` 0。
- 这正是"可验证的排除依据"：哨兵进批一后，早停时竞争集合报告里能看到它们"已跑且被硬门/更差排除"，而不是"没跑所以不知道"；`N-nested2-R` 是 140 里唯一由批二干净胜出的样本（S097）。

---

## 3. 早停安全验证（两套反事实重放）

口径与生产完全一致（首轮/批一 `seed_basis=pool`、`prefit` 复用、`sentinels=池内哨兵`），只把「批一后早停」换成「继续跑到整池」。新归档：

| 重放 | 样本 | 重放数 | chosen 变 | state 变 | gain>5% | gain>10% | wall |
|---|---|---|---|---|---|---|---|
| 140 合成 | 51 条早停 | 51 | **1**（`S108_p39_v7`，等价换名 0.439→0.439） | 0 | 0 | 0 | 425.7 s |
| 缺口 20 | 14 条早停 | 14 | **0** | 0 | 0 | 0 | 115.6 s |

- **140 重放**：51 条里唯一 `chosen_changed` 是 `S108_p39_v7`（批一 `P-arcLpar` 0.439 B → 整池 `T17_bmdrt_nested1` 0.439 B，`rwp_gain = −0.0`，BIC 等价并列，与旧重放同一现象）。**相对旧重放（`p9_early_stop_verify.json`）的改善**：`S097_p03_v6` 从「批一 P-arcRL 0.4378 → 整池 N-nested2-R 0.4296（改判 B→A，gain −1.9%）」变为「批一即 N-nested2-R 0.4296 → 整池同」（gain 0）——**哨兵进批一消灭了唯一的早停损失**。`rwp_gain` 全部 ≥ 0（最差 0.0）。
- **缺口重放**：14 条全部 `b1_chosen == full_chosen`、`b1_rwp == full_rwp`、`rwp_gain == 0.0`。初版（哨兵仅 2 个）时 `G04_p44a` 有 `−4.55%` 损失（批一 `P-2arc-Win` 0.4516 vs 整池 `P-par2-W` 0.4319）→ 补入 `P-par2-W` 哨兵后该损失消除。
- 注：`S084_nested1_v3` 在旧重放里 `N-nested1-Wo` 0.887 不如批一 `P-arcRL1` 0.805（批一更优），故 `N-nested1-Wo` 不构成哨兵（注释已按实况修正）。

---

## 4. 三组回归（最终代码，`*_stageb.json`）

**归档策略**：新结果写 `route_auto_*_p9_stageb.json`，**不覆盖**旧 `route_auto_*_p9.json`。原因：旧归档是 `a453558` 交付快照的引用对象（`delivery_metrics.json`、`p9_delivery_audit.py` 的 C7/C8/C14 断言按旧批次数 13/7 写死）；Stage C 再统一重生成/更新。旧归档保留可做逐条 diff。

### 4.1 140 合成（`route_auto_synth140_p9_stageb.json`，wall 551.6 s，7 workers）

| 项 | 旧 P9 | Stage B | 说明 |
|---|---|---|---|
| chosen 变 | — | **1**：`S097_p03_v6` `P-arcRL B 0.4378` → `N-nested2-R A 0.4296` | 哨兵进批一的收益 |
| state 变 | — | 1（同上 B→A） | |
| early_stop 集合 | 51 | **51（同一集合）** | 早停样本不增不减 |
| escalated | 72 | 72 | |
| selected_from | first 86 / batch1 53 / batch2 1 | first 86 / batch1 54 / batch2 **0** | batch2 来源消失（`N-nested2-R` 在批一） |
| search_scope | （无） | first_only 68 / batch1_only 51 / full_pool 21 | 三路径互斥 |
| search_complete | （无） | True 21（全为 full_pool） / False 119 | 早停 51 条全部 `False`，`unrun_models` 非空 |
| b1n 分布 | 16:61, 15:5, 19:4, 17:2 | 19:61, 18:5, 22:4, 20:2 | +3（3 哨兵）；blocked 7 条少 1 |
| b2n 分布 | 7:65, 6:7 | 4:65, 3:7 | |
| actual_fits | 1498 | 1651（+153） | 早停样本多跑 3 哨兵 |
| reuse_hits | 500 | 563（+63） | |
| secs 合计 | 2798.2 | 3605.0 | 机器差异混杂（同机 S002 2.27 s vs 旧 3.14 s 更快，见 Stage B 笔记）；分组 median：first 2.25→3.07、early 30.12→42.47、full 39.9→50.4 |

早停元信息（140）：`stopped_by`: none 51 / conditions 21（None 68 为未扩池）；所有 72 条扩池记录 `competition_ok=True`、`unrun_sentinels=[]`（哨兵都跑了）。早停时 `unrun_models` 分布：`['P-4branch','T15_bmdrt_adr','P-RW','N-nested1-Wo']` 50 条 + `['P-4branch','T15_bmdrt_adr','N-nested1-Wo']` 1 条（blocked，S131_pads_v0）。
> 发现：`P-RW` 虽在 batch2 名单，但多数谱的**首轮池**（W 类指纹）已带它 → 早停时它其实已跑，`unrun_models` 里一般仍含它（因为 b2 名单未扣除首轮已跑）。属如实声明（保守方向），Stage C 可考虑把 `unrun_models` 改成「池内未跑的」（与 `full_pool` 口径一致），未改。

**重点样本（新归档精确字段）**

| 样本 | chosen / state / rwp | early | b1n/b2n, b1ran/b2ran | selected_from | scope / complete / unrun | stopped_by |
|---|---|---|---|---|---|---|
| `S066_arcRL_v5` | `N-nested2-R A 1.4508` | False（`Rwp 1.451% > 1.314%`） | 19/4, 16/4 | batch1 | full_pool / True / [] | conditions（comp.best `P-3branch` 1.4326, gain 0.0127；competitors 含 P-2arc-Win 1.5387） |
| `S097_p03_v6` | `N-nested2-R A 0.4296` | True | 19/4, 16/0 | batch1 | batch1_only / False / `[P-4branch,T15_bmdrt_adr,P-RW,N-nested1-Wo]` | none（comp.best 0.4296, gain 0.0，competitors 含 P-2arc-Win 0.4327 / P-arcRL 0.4378） |
| `S108_p39_v7` | `P-arcLpar B 0.439` | True | 19/4, 14/0 | batch1 | batch1_only / False / 同上 | none（重放整池换名 T17 同值，gain 0） |
| `S131_pads_v0`（blocked） | `P-arcLpar B 0.7438` | True | 20/3, 15/0 | batch1 | batch1_only / False / `[P-4branch,T15_bmdrt_adr,N-nested1-Wo]` | none（comp.best `P-3branch` 0.7215，gain 0.0309） |

### 4.2 缺口 20（`route_auto_gaps20_p9_stageb.json`，wall 116.9 s）

| 项 | 旧 P9 | Stage B |
|---|---|---|
| chosen 变 | — | **2**：`G08_p25`（`P-3branch A 0.3999` → `P-arcRL1 A 0.3999`）、`G15_p06`（`N-nested1-Ws A 0.4721` → `N-nested2-R B 0.4712`） |
| state 变 | — | 1：`G15_p06` A→B |
| rwp 变 | — | 1：`G15_p06` 0.4721→0.4712 |
| early_stop | 11 | **14**（+G04_p44a、G08_p25、G11_p45d，无移除） |
| escalated | 13 | 14（G08 首轮 A→C） |
| selected_from | first 7 / batch1 11 / batch2 2 | first 6 / batch1 14 / batch2 0 |
| search_scope | （无） | first_only 6 / batch1_only 14 |
| search_complete | （无） | 全 False（无 full_pool：全部扩池样本都早停） |
| b1n / b2n | 16:11,17:1,15:1 / 7:11,6:2 | 19:12,20:1,18:1 / 4:12,3:2 |
| actual / reuse | 239 / 71 | 278 / 54 |
| secs 合计 | 495.7 | 717.6（median first 5.24→5.12，early 31.17→45.67） |

**逐条解释（2 条 chosen 变化 + 2 条只改早停不改结果）**

1. **`G04_p44a`**（真实电路 `R+((C|R)|(C|R))+(C|R)+W` 即 **P-par2-W**）：初版哨兵 2 个时批一早停在 `P-2arc-Win A 0.4516`（`search_scope=batch1_only`、`unrun_models` 含 `P-par2-W`）——**漏掉已知可竞争拓扑**，正是验收要防的。补 `P-par2-W` 为哨兵（b1n=20）后：批一选中 `P-par2-W A 0.4319`（`competition.best_model='P-par2-W'`、gain 0、competitors 仅 `P-2arc-Win 0.4516`），`early_stop=True`，`unrun=['P-4branch','T15_bmdrt_adr','N-nested1-Wo']`（归档 44.5 s / 单线程 22.8 s）。**最终结果与旧 P9 相同（chosen/state/rwp 全同），只是提前在批一停**。
2. **`G11_p45d`**（`R+(Q|(R+W))+(Q|(R+W))` 即 `P-2arc-Win` 电路）：旧 P9 `P-2arc-Win A 0.4101` 来自 **batch2**（b1 不早停）；新批次 `P-2arc-Win` 已进批一 → 批一选中同一模型同一 rwp 0.4101 并**早停**（`stopped_by='none'`、`competition.best_model='P-2arc-Win'`、competitors 空），`unrun=['P-4branch','T15_bmdrt_adr','P-par2-W','N-nested1-Wo']`。数值 0 差异。
3. **`G15_p06`**：旧 `N-nested1-Ws A 0.4721`；新 `N-nested2-R B 0.4712`（rwp −0.2%，BIC `−1358.18` vs `−1362.51`，ΔBIC=4.3 < 6 → "BIC 近优集合内简约优先" → 状态 B）。原因是 `N-nested2-R` 哨兵进批一后与 `N-nested1-Ws` 并列可采纳，按近优简约规则改判；不是早停导致（早停前已选中）。
4. **`G08_p25`**（`R+(Q|(R+L))` 即 `P-arcRL` 最小形态）：首轮 `seed_basis` 统一后 `P-3branch`（首轮池 7 个之一，非 V）多起点解变了——旧首轮 `P-3branch A 0.3999`（n2=1.0 无 hard）；新首轮 `P-3branch` 解劣化（n2=0.3 贴下界、Q2 贴下界、R1↔R2 ρ=1.0000、条件数 3.9e11 → 硬门）→ 首轮 C 27.1318 → 扩池 → 批一 `P-arcRL1 0.3999 A` 早停。**最终 rwp 仍 0.3999、state A，仅 chosen 换名（且换了参数化更简约的 5 参 P-arcRL1）**。这是 `seed_basis` 统一的副作用，如实记录。
5. **首轮数值变但最终不变（3 条）**：`G09_p41`（首轮 C 12.7539→A 3.5206）、`G14_p28_3`（A 0.5963→B 0.5963）、`G17_p48c`（C 13.9604→A 0.5916），最终 chosen/state/rwp 均不变（扩池仍发生且早停）。

### 4.3 真实 22（`route_auto_real22_p9_stageb.json`，wall 184.3 s）

| 项 | 旧 P9 | Stage B |
|---|---|---|
| chosen / state / rwp 差异 | — | **0 / 0 / 0** |
| early_stop | 0 | 0 |
| escalated | 22 | 22 |
| selected_from | first 13 / batch1 8 / batch2 1 | first 13 / batch1 9 / batch2 0 |
| search_scope | （无） | full_pool 22 |
| search_complete | （无） | True 22（`unrun=[]`） |
| b1n / b2n | 16:8,15:1,17:3,14:1,18:1,19:7,20:1 / 7:16,6:6 | 20:3,19:8,18:1,17:1,21:1,22:7,23:1 / 3:6,4:16 |
| actual_fits / reuse | 520 / 372 | 520 / 438 |
| secs 合计 / median | 1026.2 / 47.27 | 1233.7 / 59.09（机器差异混杂；实际拟合次数相同，仅批次重排） |

- 唯一 `selected_from` 变：`MoO3-环氧化-0.7V` 的 `P-par2-W`（C 4.1047）由 batch2 → batch1（哨兵），结果不变。
- `stopped_by`：`state` 10（批一 C，必然不早停）、`conditions` 12（Rwp>1.5·noise，21 条里 12 条）；`competition_ok` 22/22 True、`unrun_sentinels` 全空（复审修正后）。
- 真实 22 的 12 条 `conditions` 拒绝原因全部含 `Rwp ... > ...`（其中 11 条同时含残差否决 `bmr/trend` 等；无 `competition` 拒绝）→ 真实谱上「早停保护」当前不改变任何判决，只是把边界写清楚。

---

## 5. 测试（`tests/test_route.py`，共 30 个 `test_*`，全部通过）

`python tests/run_all.py --api` → **72 通过 / 0 失败（94.2 s）**。Stage B 新增/改动的测试：

| 测试 | 类型 | 耗时 | 守住什么 |
|---|---|---|---|
| `test_escalation_batches_split`（改） | 单测 | 0.00 s | 3 哨兵在 b1、4 个低优先级在 b2；`len(b1)=16, len(b2)=4, len(p2)=20`；blocked 时 W 类（含 2 个 W 哨兵）全剔除、NA 哨兵保留 |
| `test_early_stop_check_rules`（改） | 单测 | 0.00 s | 第 6 条：哨兵未跑 → `competition_ok=False`、`stopped_by='competition'`；跑过才 ok；skipped 视为未跑；硬门候选不算竞争；`state` 分支不得把已跑哨兵写成未跑 |
| `test_early_stop_sentinel_blocks_search_claim`（改） | 单测 | 0.00 s | 池里没有的哨兵不要求（blocked 边界） |
| `test_s066_early_stop_regression` | **真实端到端**（固件 `tests/fixtures/s066_arcRL_v5.json`） | ~10.7 s | S066 永不早停（1.451 > 1.314；放宽到 1.70 会误停）；`full_pool / complete=True / unrun=[]`；`stopped_by='conditions'`；哨兵在 b1（b1n=19/b2n=4） |
| `test_s097_batch1_sentinel_keeps_competitive_topology` | **真实端到端**（固件 `s097_p03_v6.json`） | ~23 s | 哨兵进批一后批一即选 `N-nested2-R A 0.4296` 并早停；`batch1_only / complete=False / unrun=4 个`；`competition.gain=0`、`best_model in admissible` |
| `test_artificial_batch1_gap_under_10pct_stops_and_declares_scope` | 人工构造（monkeypatch，零拟合） | 0.01 s | 批一差距 5.26%<10% → 早停、未跑批二、`calls==[3,19]`、`competition.best=0.475 / best_model=P-arcRL / gain=0.5/0.475−1`、`unrun==b2` |
| `test_artificial_batch2_improves_10_20pct_blocks_stop` | 人工构造（monkeypatch） | 0.01 s | 批一差距 13.4%（10–20% 区间）→ 拒绝早停、确实跑批二、`full_pool / complete=True` |
| `test_artificial_batch2_changes_topology_and_state` | 人工构造（真拟合计 3.8 s，小池 monkeypatch） | 3.8 s | 批一 C → 批二 `P-par2-W A 0.6044`，`selected_from='batch2'`、`complete=True`、`batch2_ran=1` |
| **`test_g04_par2w_sentinel_keeps_known_competitive_topology`**（复审新增） | **真实端到端**（固件 `tests/fixtures/g04_p44a.json`） | ~23 s | 批一即选 `P-par2-W A 0.4319` 并早停（`batch1_only / complete=False / unrun=3`）、`competition.best_model='P-par2-W'`、`gain=0`；守住"P-par2-W 必须是哨兵" |

- 3 个固件（`s066_arcRL_v5.json`、`s097_p03_v6.json`、`g04_p44a.json`，各 ~3.3 KB）随 `tests/fixtures/` 入库，不依赖 `research/`。
- 用户原文的 4 条人工构造测试：「批一差距<10%」→ 测试 6；「批二改善 10–20%」→ 测试 7；「批二改变最终拓扑」+「批二改变可采纳状态」→ 测试 8（C→A 同时改两项），另由 S097/S066/G04 的真实端到端覆盖 A↔B。

---

## 6. 复现命令

```bat
python tests/run_all.py --api
python research/tools/route_prod_eval.py --synth --workers 7 --out research/synth_bank/route_auto_synth140_p9_stageb.json
python research/tools/route_prod_eval.py --gaps  --workers 7 --out research/synth_bank/route_auto_gaps20_p9_stageb.json
python research/tools/route_real_eval.py --workers 7 --out research/synth_bank/route_auto_real22_p9_stageb.json
python research/tools/p9_early_stop_replay.py --archive research/synth_bank/route_auto_synth140_p9_stageb.json --out research/synth_bank/p9_early_stop_verify_stageb.json --workers 7
python research/tools/p9_early_stop_replay_gaps.py --workers 7
python research/tools/p9_stageb_diff.py --tag all
```
（`route_prod_eval.py` 产出 `route_auto_*_p9*.json` 需自己传 `--out`；上述三条用 `_stageb` 名。）

---

## 7. 复审视点与遗留（如实登记，未改冻结阈值）

1. **`P-par2-W` 升哨兵**是 Stage B 复审中由缺口 G04 实证补入的（初版漏它 → G04 早停损失 4.5%）。两套早停反事实（140 51 条 + 缺口 14 条，共 65 条）按最终哨兵集合均已 0 损失（140 仅 S108 等值换名）。`N-nested1-Wo`、`P-4branch`、`T15` 在 140/20/22 中无干净胜出 → 留批二（但 `N-nested1-Wo` 自谱 0.5999、`P-4branch` 自谱 0.5993 提示：极端电路下批二模型仍可能被早停漏掉——140 里这两类电路首轮都是 C 走整池，故未触发；列为 Stage C 的观察项，不改当前规则）。
2. **`seed_basis` 统一的副作用**：缺口 20 里 4 条首轮数值变（G08/G09/G14/G17），最终 chosen 仅 G08 换名（rwp 同 0.3999）。属 `P-3branch` 多起点在「首轮池 vs 整池」seed 变化下解不同的固有敏感性（Stage A 已指出该模型可辨识性问题，单列研究，不放松门禁）。若 Stage C 要更稳，可评估「模型名哈希 seed」（不再依赖池排序），但会改变全部既有数值，须单独立项。
3. **耗时**：Stage B 让早停样本多跑 3 个哨兵（actual +153/140、+39/20），但 22 真实谱 actual 不变（520→520，仅批次重排）。归档 wall 与旧值不可直接比（不同时段机器负载差异：同谱 S002 3.14→2.27 s）。Stage C 需同日基准重测。
4. **`unrun_models` 口径**：早停路径写 `list(b2)`（b2 名单），未扣除首轮已跑（如 `P-RW` 常已在首轮池）。属保守写法（多列不算隐瞒），与 `full_pool` 的「池内未跑」口径略不同；Stage C 可统一为「池内未跑」，但要同步改测试。
5. **归档命名**：`_stageb` 新归档不覆盖旧 `route_auto_*_p9.json`；`delivery_metrics.json` 与 `p9_delivery_audit.py` 的 C7/C8/C14 仍对旧归档（批次数 13/7 断言），Stage C 统一重生成。
6. **未改**：`K_MULT/VETO_*/EARLY_STOP_RWP_MULT/EARLY_STOP_GAP/STATE_EQUIV_DBIC/PRUNE_CORR`、`fit_decide` 判决层、`fit_cache.py`（Stage A 已修）、`AUTO_REAL` 未开发。

---

## 8. 文件清单（Stage B）

| 文件 | 改动 |
|---|---|
| `app/panel/fit_route.py` | 三档分类常量（3 哨兵）、`_competition_report`、`early_stop_check` 第 6 条 + 4 值 `stopped_by` + state 分支如实统计、`fit_spectrum_auto` 首轮 `seed_basis`、三路径 `search_scope/search_complete/unrun_models`、route 新增 `competition*/stopped_by` |
| `tests/test_route.py` | 改 3 个既有测试 + 新增 5 个（S066、S097、G04、3 个人工构造） |
| `tests/fixtures/` | 新增 `s066_arcRL_v5.json`、`s097_p03_v6.json`、`g04_p44a.json` |
| `research/tools/p9_early_stop_replay.py` | 首轮 `seed_basis=pool`、`sentinels=池内哨兵`、`--archive` 参数 |
| `research/tools/p9_early_stop_replay_gaps.py` | 新增（缺口 14 条早停重放） |
| `research/tools/p9_real22_contribution.py` | 新增（真实 22 逐条贡献分析） |
| `research/tools/p9_stageb_diff.py` | 新增（新旧归档 diff 汇总） |
| `research/reports/REAL22_CONTRIBUTION_ANALYSIS_2026-12-22.md` | 新增（P2 报告） |
| `research/reports/STAGE_B_EARLY_STOP_2026-12-22.md` | 新增（本报告） |
| `research/synth_bank/route_auto_{synth140,gaps20,real22}_p9_stageb.json` | 新增（最终三组回归） |
| `research/synth_bank/p9_early_stop_verify{,_gaps}_stageb.json` | 新增（两套早停重放） |
| `research/synth_bank/real22_contribution_analysis.json` | 新增（P2 明细 JSON） |
