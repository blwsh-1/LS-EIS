# Track 2：搜索完整性（N-nested1-Wo 升批一）+ P 族替代拟合保护

- 日期：2026-12-27
- 性质：路由小改 + 只读诊断/状态降级；**不改 chosen / BIC / admissible / 硬门**。
- 文件：
  - `app/panel/fit_route.py`：`N-nested1-Wo` 从 `LOW_PRIORITY_MODELS` 移入 batch1 核心；
  - `app/panel/fit_decide.py`：`diag[m]` 补 `frac_best`；新增 `_p_surrogate_info()` 与
    `result_state` 集成（`surrogate` 字段 + state A→B + state_note 说明）；
  - `tests/test_p_surrogate_guard.py`（新增 6 项）、`tests/test_route.py`（批一/批二
    计数与 unrun 断言更新）、`tests/run_all.py` 注册。
  - 开关：`BMDRT_P_SURROGATE_GUARD=0` 可关闭 P 替代保护（默认开）。

## 1. 搜索完整性：N-nested1-Wo 升入 batch1

- 动机：S084_nested1_v3 的真值等价候选 N-nested1-Wo 原在 batch2，被早停跳过
  （`unrun_models` 含它）；虽然该例 BIC 仍输 P-arcRL1，但“真值近亲是否已排除”
  必须与搜索边界分开。
- 改动后池大小不变（二档核心 20 = b1 17 + b2 3，原为 16+4；并入首轮
extra 后如 S066 为 23 = b1 20 + b2 3，原为 19+4）；**pool 集合与
seed 不变，拟合数值逐位不变**。
- 205 条验证（`track2_eval.json` vs `q_bound_ab_new.json`）：
  - chosen 变化 **0**，全部 Rwp 逐位一致（`same_rwp_max_abs_diff=0.0`）；
  - early_stop 变化 0，search_complete 变化 0；
  - admissible 仅在 38 条上新增 `N-nested1-Wo`（无删除、无其他模型变化）；
  - 早停样本中 `N-nested1-Wo` 未跑数 **0**（剩余 77 条 unrun 均为首轮即停、
    未进入二档池的正常情况）。
- 测试基线更新：`test_escalation_batches_split`（17/3/20）、`test_s066`
  （batch1_ran 17 / batch2_ran 3 / b1 20）、`test_s097`（batch1_n 20 / batch2_n 3 /
  unrun 3 个）、`test_g04`（unrun 2 个）。

## 2. P 族替代拟合保护

规则（`_p_surrogate_info`，只读）：
1. chosen 属 `P-*` 族；
2. chosen 的 `frac_best < 0.5`（多起点最优占 <50%；custom 族只告警不硬剔）；
3. 存在 hard 为空的非 P 可用候选，取 BIC 最优者，与 chosen 的
   `ΔBIC = BIC(alt) - BIC(chosen) < 50`（chosen 即使不差也触发）；
满足则 `result_state` 把 state 降为 **B**，`state_note` 写
「P 族替代拟合（…frac_best=…；最佳非 P 可用候选 … ΔBIC=…<50 未排除）；
拓扑不可采信，仅作等效经验拟合，建议增加起点/换初值复核」，并输出
`surrogate` 字典（model/frac_best/alt/dbic/…）。

阈值依据：census 旧数据中真 P 且 frac_best<0.5 的样本与最佳非 P 可用候选
ΔBIC 均 ≥60；50 有实测间隔。本批 205 实测命中 6 条（4 条 A→B，2 条原已 B）。

### 205 条结果（Track 2 vs Track 1 基线，AUTO）

- chosen 变化 **0**、Rwp 变化 **0**、admissible 变化仅新增 N-nested1-Wo（见上）。
- state 变化 4 条，均为 **A→B**：
  1. `S030_K3_v9`：P-2arc-LR，frac_best=0.25，alt=V-K2-ZARC，ΔBIC=19.9；
  2. `S084_nested1_v3`：P-arcRL1，frac_best=0.25，alt=N-nested1-Wo，ΔBIC=28.4；
  3. `G17_p48c`（gaps20）：P-ads，frac_best=0.25，alt=V-K2-ZARC，ΔBIC=19.9；
  4. `z3633835:EIS_state_I_25C08__first`（real45）：P-arcRL，frac_best=0.1667，
     alt=N-nested2-R，ΔBIC=44.1。
- 另 2 条触发 surrogate 但原已 B：`S131_pads_v0`（P-arcLpar）、
  `MoO3-环氧化-1.2V`（P-3branch）。
- 状态分布：synth140 A101/B39 → A99/B41；gaps20 A10/B10 → A9/B11；
  real45 A13/B5/C27 → A12/B6/C27（无 A/B→C 退化）。
- synth140 命中率不变：V 真值→P 仍为 1/50（S030，现为 B 态非 A 态）；
  P 真值族分布不变，chosen 未动。
- 说明：`G17_p48c` 真值电路 p48c 含 L（`R+(Q|R)+(Q|(R|(R+L)))`），P-ads 是
  库内替代且多起点不稳 → 降 B 反映低可辨识（不是判它一定不是 P）；real 的
  `z3633835:EIS_state_I_25C08__first` 由 A 降 B 是本轮唯一真实谱状态变化，
  需知悉。

## 3. AUTO_REAL（D6）与一致性

- 新结果：`research/synth_bank/auto_real_gate_recheck_track2_20261227.json`
  （tracked `auto_real_gate_recheck.json` 仍为旧基线备份）。
- 与 Track 1 新界结果（`auto_real_gate_recheck_newbound_20261227.json`）比较：
  chosen 变化 **0**，state 变化 **1**（即上面的 `z3633835:EIS_state_I_25C08__first`
  A→B），与 AUTO 臂完全一致。
- AUTO vs AUTO_REAL 在 real45 上 chosen/state 差异 **0**。

## 4. 测试

- `python tests/run_all.py`：**123 通过，0 失败**（79.4s）。
- 新增 `test_p_surrogate_guard.py` 6 项：A→B 降级、ΔBIC≥50 不触发、frac_best 稳定不触发、
  无 P 内替代不触发、仅 P chosen 生效、env 关闭可回滚。
