# P36：Q2 真实谱全池审计（2027-01-01）

## 1. 范围与方法

- 4 个来源、**64 条去重后 63 条**（holdout 的 `real:...EIS_state_V_25C02__first` 与 real22 重复，保留 real22 那份）：
  real22 22、moo3 14、2emc 9、holdout 18（9 合成 + 9 real；real 里去掉重复那条）。
- 每条谱跑两路（生产入口 `fit_spectrum`，`BMDRT_SEED_MODE=model`，无磁盘缓存，逐任务 `fit_cache.reset()`）：
  - **prod**：现行默认 AUTO（指纹首轮 + 二档 + 早停 + C4）；
  - **oracle**：全池 `U0`（76 规范模型）× 完整生产预算，关 C4（`PRUNE_CORR=10`）与 BIC 前瞻
    → **competitive oracle**（真实谱没有真值，只能称“竞争力 oracle”，不是真值）。
- 脚本 `research/tools/real_fullpool_audit.py`，7 workers，总墙钟 4686.7 s（各谱墙钟受 7 并发争用影响，**不作绝对耗时结论**）；
  全部 63 条 `ok=True`，0 异常。

## 2. 总体结果（63 条）

| 指标 | 值 |
|---|---:|
| 状态分布 A/B/C/D | 22 / 8 / 33 / 0 |
| oracle 至少有一个可采纳解 | 60 / 63（3 条 RECIRCULATE 无） |
| prod chosen 在 oracle 门控下可采纳 | 60 / 60（3 条无 chosen） |
| prod 落在 oracle 竞争带（ΔBIC≤6） | 45 / 60 = 75.0% |
| ΔBIC(prod − oracle best admissible) | 中位 0.0；均值 23.3；最大 +610.0 |
| oracle 存在干净胜出（第一、二名 ΔBIC≥6） | 42 / 63 |
| 干净胜出被 prod 选中 | 32 / 42（76.2%） |
| 干净胜出状态：recovered / not_run | 32 / **10**（无 hard_rejected、无 lower_bic、无 other） |
| 竞争带召回（oracle 带内模型被 prod 评过的比例）均值 | 0.656 |

### 按来源

| 来源 | n | 状态 A/B/C | oracle 可采纳 | 带内 | 干净胜出 | 恢复/漏 | 带召回均值 | prod 墙钟均值 s | oracle 墙钟均值 s |
|---|---:|---|---:|---:|---:|---|---:|---:|---:|
| real22 | 22 | 3/2/17 | 20 | 14 | 13 | 9 / 4 | 0.611 | 68.3 | 505.3 |
| moo3 | 14 | 2/5/7 | 14 | 9 | 9 | 4 / 5 | 0.529 | 73.7 | 490.6 |
| 2emc | 9 | 6/0/3 | 9 | 9 | 9 | 9 / 0 | 1.000 | 38.1 | 124.8 |
| holdout | 18 | 11/1/6 | 17 | 13 | 11 | 10 / 1 | 0.633 | 38.5 | 425.6 |

## 3. 关键发现：漏掉的干净胜出 **全部** 在 AUTO 声明池之外

prod 的 route `coverage.stage` 在 63 条上全是 `legacy_auto`，`declared_models` 只有
**23–28 个**（25 个基础 + 触发 L 证据时加 3 个 `V-K*-ZARC-L` → 28），不是 76 全库。
`search_complete=True`（55/63）只表示「**声明池**跑完」，不是「全库跑完」；8 条 False 全是 holdout 合成。

- **10 条 not_run 干净胜出全部 `cw ∉ declared_models`**（10/10）；
- 42 条干净胜出里，32 条在声明池内的 **32/32 全部恢复**，0 条被硬门误杀、0 条 BIC 更低。
  → 现行 AUTO 的**池内选择与门控没有明显漏判**；漏的是**池外 48 个从未被声明的模型**。

10 条 not_run 明细（ΔBIC 为 prod chosen 相对 oracle 干净胜出的差值）：

| 谱 | 干净胜出（oracle） | prod chosen（state） | ΔBIC |
|---|---|---|---:|
| real22 EIS_state_I_25C08__first | `V-K4-ZARC-L` | P-arcRL (B) | +610.0 |
| moo3 OER-1.1V | `X-QSER-K2-ZARC-Ws` | C | +241.7 |
| moo3 环氧化-1.1V | `X-QSER-K2-ZARC-Ws` | C | +166.5 |
| real22 EIS_state_IV_35C02__first | `X-RSER-K3-ZARC-W` | V-K1-ZARC-W (C) | +63.3 |
| holdout EIS_state_IV_45C01__last | `V-K2-ZARC-W` | C | +56.8 |
| real22 EIS_state_IX_35C01__first | `V-K2-ZARC-W` | T16 (C) | +52.1 |
| real22 EIS_state_VII_25C07__first | `N-nested2-Qb` | V-K1-ZARC-W (C) | +41.7 |
| moo3 环氧化-0.8V | `V-K1-ZARC-Ws` | C | +27.3 |
| holdout EIS_state_III_25C02__last | `V-K2-ZARC-W` | C | +22.9 |
| moo3 OER-1.2V | `X-QSER-K2-ZARC-Ws` | B | +8.1 |

- 这些不是个例：`EIS_state_IV_35C02__first` 的 `X-RSER-K3-ZARC-W` 正是 12-31 C4 落默认后
  sched 路线选中的那个（−946.71 vs prod −883.37）——sched 的 L0 全库遍历能跑到它，prod 声明池不能。
- holdout 5 条 out-of-band 落后里还含 `real:EIS_state_I_25C01__first +17.4`、
  `real:EIS_state_III_25C02__last +22.9`，以及合成 `S084_nested1_v3 +10.2`。

### 干净胜出模型频次（全 63 条、oracle 干净胜出 42 条内）

`V-K1-ZARC-L` 18（全部 recovered，auto_L 补 L 有效）；`X-QSER-K2-ZARC-Ws` 4（全落空）、
`V-K2-ZARC-W` 2、`P-RW` 2、`N-nested1-Ws` 2、`P-arcLpar` 2、`P-arcRL` 2；
其余 1 次：`X-RSER-K3-ZARC-W`、`V-K4-ZARC-L`、`V-K1-ZARC-W`、`N-nested2-Qb`、`N-nested1-Wo`、
`P-3branch`、`P-par2-W`、`X-QSER-K1-ZARC-W`、`V-K1-ZARC-Ws`、`P-3arcRL`。

## 4. 结论与落地含义（对应 Q2/Q6/Q4）

1. **真实谱上 prod 的主要缺口是搜索范围，不是选择规则**：池内 32/32 干净胜出都选中；
   10 条漏掉全部因为模型没被声明（`cw ∉ declared_models`）。`search_complete`/`unrun_models`
   目前是「声明池级」而非「全库级」，评估时不可当作全库覆盖。
2. **Q6 二档池增加真实证据候选**（不能凭 1 次就进池，先 A/B）：`X-QSER-K2-ZARC-Ws`(4)、
   `V-K2-ZARC-W`(2)、`X-RSER-K3-ZARC-W`(1)、`V-K4-ZARC-L`(1)、`N-nested2-Qb`(1)、
   `V-K1-ZARC-Ws`(1)；以及把「全库 oracle 审计」作为新增模型的常设入口。
3. **Q4/Q7**：全池 L0 遍历（sched 路线）在真实谱上能捞回上述 10 条中的若干（如 state_IV、
   state_IX）；但 7 并发下 oracle 均 425 s/谱、prod 均 57 s/谱，**不能默认全池**；
   `AUTO_FULL_SEARCH` 仅作关键谱/发表/争议拓扑的显式选项。
4. **Q15**：这 10 条漏例是 scheduler shadow 记分板的直接证据（scheduler 走 L0 全库），
   继续 shadow 观察而非默认 on；观察指标里应加「oracle 干净胜出是否在声明池内」这一列。
5. 真实谱仍无真值：以上「干净胜出」是 **competitive oracle**（76 模型全预算无剪枝的最优可采纳），
   不等于化学真值；`state C` 33/63 也提示许多真实谱本身不可辨识。

## 5. 产物

- 脚本：`research/tools/real_fullpool_audit.py`（`--resume/--summarize/--limit/--sources`）
- 数据：`research/synth_bank/real_fullpool_audit.json`（meta：63 条 / 去重 1 条 / 4686.7 s；
  `results[*]` 含 prod、oracle、route、derived 全部字段；`summary` 含按来源与全量统计）
- 测试：`tests/test_real_fullpool_audit.py`（`_derive` 三态纯函数 + 汇总一致性，已注册 run_all core）
- 关联：P35（L0 diag 消融）、P33/P34（等价审计与三指标）
