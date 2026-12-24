# Stage D7 v2 Shadow 回放结果（2026-12-24）

- 状态：**Shadow 回放完成，默认关（`BMDRT_D7_V2=1` 才启用）；生产 chosen/state/ranking 未改。**
- 代码：`app/panel/fit_d7_v2.py`、`app/panel/fit_auto_real.py`（只读 hook）、`tests/test_d7_v2.py`
- 任务书：`STAGE_D7_V2_SHADOW_TASKBOOK_2026-12-24.md`
- 脚本：`research/tools/staged_d7_v2_shadow.py`、`research/tools/staged_d7_v2_analyze.py`
- 数据：`research/synth_bank/staged_d7_v2_{real45,gaps20,synth140}.json` 与 `_summary.json`
- 回归：`python tests/run_all.py --api` → **102 通过 / 0 失败**（含新增 `test_d7_v2` 10 项）

## 1. 方法

- 语料：real45 + gaps20 + synth140 = **205 条**（real45 与 Stage C 182 重叠 real22 22 条）。
- 运行：`models=['AUTO_REAL']`（**全池、无池级早停**）+ `BMDRT_D7_V2=1`。
  原因：AUTO(p9_v1) 在 synth140/gaps20 大量 early-stop（synth 51/140、gaps 14/20），
  D7 门关 L-chosen 的 40 条里 35 条 unrun 含非 L 模型；用 AUTO 基线比较 `best_nonL` 会失真。
- 阈值：`1.8` 为本轮 Shadow 操作点；`l_advantage_valid=False`（早停/未跑/剪枝导致不对称）时不触发回退。
- 剪枝口径：`skipped`（C4/BIC 前瞻）按“比较不完整”处理 → `l_advantage_valid=False`（保守）。

## 2. real45 结果

| 项 | 数值 |
|---|---|
| action | `none` 24 / `keep_L` 14 / `rollback_nonL` **6** / `keep_L_downgraded` 1 |
| chosen 变化 | 6 条：5 条 MoO3 P-L + `z3633835:state_I` |
| 状态变化 | 2 条：MoO3-OER-0.8V A→B；state_I A→C |
| flags | `structure_unverified_L` 7、`l_rollback` 6、`l_identifiability_weak` 10、`selection_by_exclusion` 10 |

**5 条 MoO3 全部回退且不再给 A**：

| 谱 | 原 chosen/state | v2 chosen | reported | 退化比 |
|---|---|---|---|---|
| MoO3-OER-0.8V | P-arcRL-mix / A | N-nested2-R | B | 1.61× |
| MoO3-OER-0.9V | P-2arc-LR / C | N-nested2-R | C | 1.65× |
| MoO3-OER-1.0V | P-arcLpar / C | V-K1-ZARC-W | C | 1.17× |
| MoO3-环氧化-1.2V | P-3branch / B | V-K2-ZARC | B | 1.09× |
| MoO3-环氧化-1V | P-arcLpar / C | V-K1-ZARC | C | 1.27× |

其他：
- `z3633835:state_I`：P-arcRL/A → V-K2-ZARC/C（回退）。
- `z15795175:ID0001`：P-arcRL1/C 保留但降级（`keep_L_downgraded`）；因 `V-K3-ZARC: skipped`
  导致 `nonL_incomplete`、`l_advantage_valid=False`，未回退（ratio 1.03）。
- 21700 的 6 条 `V-K1-ZARC-L` 有感抗证据，`keep_L` 且不再被误封顶（A 保持 A）。

## 3. gaps20 结果

- action：`none` 11 / `rollback_nonL` 3 / `keep_L` 3 / `keep_L_downgraded` 3。
- **G09_p41**：`P-arcRL-mix` 保留（ratio 9.50×），state B，标 `structure_unverified_L` + `l_identifiability_weak`。
- **G10_p45a**：`P-arcLpar` 保留（ratio 2.35×），A→B（`keep_L_downgraded`）。
- 回退 3 条：G03（ratio 1.00）、G14（1.46）、G17（1.27）；其中 G14/G17 真值含 L，属 1.8 阈值下的预期代价。
- 无效比较 10 条（含 G10/G20：`V-K3-ZARC: skipped` 导致 `nonL_incomplete`）。

## 4. synth140 结果

- action：`none` 81 / `keep_L` 22 / `keep_L_downgraded` 24 / `rollback_nonL` 13。
- 真值指标（140 条；AUTO_REAL 全池基线）：

| 指标 | before | v2 |
|---|---|---|
| `truth_hit_chosen` | 31 | **28** |
| `truth_hit_accepted_effective` | 31 | 28 |
| `truth_hit_admissible`（v2） | — | 41 |
| L 真值命中 | 21 | **18** |
| 非 L 真值命中 | 10 | 10 |

- 丢的 3 条 L 真值均为 ratio<1.8 的回退：S069（1.715）、S073（1.516）、S076（1.346）；
  S069 距 1.8 只差 0.085。其余高优势隐藏 L（S063 21.8×、S072 9.18×、S075 15.3×、S080 13.4× 等）全部保留（chosen 命中，reported B）。
- 非 L 真值 0 误伤。
- 注：AUTO_REAL 全池基线 chosen 命中 31，比 D7 的 AUTO 基线 32 少 1 条（S108：AUTO 早停选 P-arcLpar，
  全池选 T17_bmdrt_nested1），属全池/早停基线差异，不是 v2 造成。
- 无效比较 74/140（多为 skipped 导致）；保守地阻止了回退，因此 L 真值保留数高于此前离线估算的 9/15。

## 5. 待办 / 下一步

1. **convert.py 列偏移修复 + 49 条重导**（会改 real45 两条 RECIRCULATE 基线，需确认后执行）。
2. D7.2-C 专项：G09/G10/S063/S075/S080 + MoO3 五条关早停/加起点、L 轮廓、留出频段预测。
3. D7.2-D 独立合成 split/新 seed 阈值扫描（1.8 vs 1.7 等），报告误保留/误回退；不在本批上调阈值。
4. D7.2-E `selection_by_exclusion` 汇总、K3/K4-RC Shadow 模型。
5. 通过审查后才讨论是否把 v2 证据接入生产/面板；Stage C 快照暂不动。
