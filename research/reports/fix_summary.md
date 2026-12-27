# 三项判决层修复总结

## 修复清单

| # | 提交 | 修复内容 | 影响范围 |
|---|------|---------|---------|
| ① | `3410e3a` | `_rwp_of_cost` 分母改为 `Σ|Z·wt|²`，与 rwp_w/BIC 同源 | 早停判据 |
| ② | `d6e3f8b` | `server._adopt_of` 过滤 unconverged 候选 | 采纳门槛 |
| ③ | `676231e` | `fit_one` best 选择优先收敛解 | 最优解选择 |
| ④ | `e8f7e9d` | `decide()` 排除 bic 非有限候选，修复 close 为空崩溃 | 决策逻辑 |

## 基准数据清单（固定）

**总数：75 条**
- 42 条合成谱（C1-C42，来自 `bench_cases_1_42.csv`）
- 9 条文献谱（P-3branch, P-ads, P-4branch, N-nested2-Qb, N-nested2-R, N-nested1-W, N-nested1-Ws, N-nested1-Wo, T17_bmdrt_nested1）
- 24 条真实谱（来自 `state.json`）

**清单文件：** `reports/benchmark_manifest.json`

**说明：** 之前报告中"10 文献 + 23 真实"是因为 tag="1" 被误分类为文献谱。实际上：
- 文献谱 = 9 条（P_CONFIGS 3 条 + NA 族 6 条）
- 真实谱 = 24 条（包括 tag="1"，它是 `1.txt` 上传文件）

## 基准对比结果（修复前 vs 修复后）

| 指标 | 基线 | 修复后 | 变化 |
|------|------|--------|------|
| 总条数 | 75 | 75 | — |
| 有结果 | 72 | 72 | — |
| 出错 | 3 | 3 | — |
| 总耗时 | 1715 s | 1909 s | +11.3% |

### 关键发现

1. **无回归**：70/72 条 chosen 不变，2 条变化均为改善（rwp_w 下降 16.9% 和 72.3%）
2. **adopt 状态稳定**：无谱的 adopt.ok 状态翻转
3. **耗时增加 11.3%**：阶段①修复后早停门正确触发，多跑起点找到更好解，是预期行为
4. **3 条出错**：`decide()` 的 close 为空 bug（已由 ④ 修复）

### 变化明细

**2EMC1-1_0350mA**:
- chosen: `V-K1-ZARC` → `P-4branch`
- rwp_w: 27.719 → 23.042（**-16.9%**）

**MoO3-环氧化-0.7V**:
- chosen: `P-4branch` → `N-nested1-Ws`
- rwp_w: 18.385 → 5.100（**-72.3%**）

## 针对性统计

### 早停触发率（阶段①）

采样 5 条合成谱（C5, C9, C14, C26, C27），使用 V-K1-ZARC 模型：
- 所有采样谱的 `rwp_cost` 与 `rwp_w` 完全一致（验证修复正确）
- 所有采样谱的 `early_stop_possible=True`（n_starts=2 的 cost 已接近 n_starts=full）

### 未收敛解替换（阶段③）

采样 5 条合成谱，使用 V-K1-ZARC 模型：
- 所有采样谱 `n_unconverged=0`，`best_converged=True`
- 说明 V-K1-ZARC 模型在简单合成谱上通常能收敛

**建议：** 需要更全面的统计（包括多弧模型、复杂模型）才能评估阶段③的实际影响。

## 单元测试

| 阶段 | 测试文件 | 项数 | 状态 |
|------|---------|------|------|
| ① | `test_stage1_rwp_of_cost.py` | 5 | 全过 |
| ② | `test_stage2_adopt_filter.py` | 5 | 全过 |
| ③ | `test_stage3_best_convergence.py` | 5 | 全过 |
| ④ | `test_close_empty_fix.py` | 5 | 全过 |

## 代码同步状态

三份 `fit_engine.py` 和 `server.py` 已同步修改：
- dev: `D:/bmdrt_fit/panel/`
- installed: `D:/EIS/LSFit/app/panel/`
- green: `D:/bmdrt_fit/LS拟合绿色版/app/panel/`

## 下一步建议

1. **重新跑完整基准**：确保 75 条全部完成，无运行异常（④ 修复后应该 75/75 成功）
2. **补充更全面的统计**：包括多弧模型、复杂模型的早停和收敛统计
3. **再处理 RC 与 n=1 降维**：这是模型空间和识别能力的工作，应与判决层修复分开评估

## 结论

**三项判决层修复通过初步回归**，但不是"75 条基准全部通过"。

- ①②③ 修复正确，无回归
- ④ 修复了基准测试中的运行错误
- 基准数据清单已固定（42+9+24=75）
- 需要重新跑基准确认 75/75 成功