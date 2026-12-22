# P9 交付材料（2026-12-21）

指纹路由 → “低成本排除 + 证据驱动扩池 + 拟合结果复用 + 批次早停” 的模型调度改造（`policy=p9_v1`）。
本目录为四组交付材料的冻结快照，可直接作为 GitHub 仓库下的独立目录。

| 组 | 目录 | 回答什么 |
|---|---|---|
| 第一组 | `01_report/` | 现在**实际冻结**的规则是什么（任务书 / 审查报告 / 阈值表 / SHA） |
| 第二组 | `02_regression_data/` | 逐谱回归数据（140 合成 × P9/基线，真实 22 × P9/基线/回滚） |
| 第三组 | `03_early_stop_code/` | 早停实现代码、判定函数、模型池与批次划分；竞争等价集合保护是否成立 |
| 第四组 | `04_supplementary/` | 补充验证：8° 扫描、真实 22 迁移、S066 拆批明细、101 条基线报告 |

```
delivery/P9_2026-12-21/
├── README.md                          ← 本文件（总索引）
├── MANIFEST.json                      ← 文件清单（大小 / sha1）
├── 01_report/
│   ├── P9_TASK_BOOK_2026-12-21.md          任务书（含 §6 实施结果）
│   ├── P9_ACCEPTANCE_2026-12-21.md         验收报告
│   ├── P9_FINAL_REVIEW_2026-12-21.md       ★ 最终审查报告（本轮新写）
│   ├── P9_PRODUCTION_CONFIG_AND_THRESHOLDS.md ★ 当前生产配置与阈值表
│   └── COMMIT_SHAS.md                      ★ 修改前后 commit SHA
├── 02_regression_data/
│   ├── README.md                            数据结构与读数注意
│   ├── route_auto_synth140_p9.json          140 合成 P9
│   ├── route_auto_synth140.json             140 合成 基线
│   ├── route_auto_real22_p9.json            真实 22 P9
│   ├── route_auto_real22.json               真实 22 基线
│   ├── route_auto_real22_p9_rollback_ab.json 真实 22 回滚 A/B
│   ├── route_auto_gaps20_p9.json / .json    缺口 20 补充
│   ├── delivery_metrics.json                21 项 checks + 早停校准
│   └── per_spectrum_analysis.md             ★ 逐谱分析（S066/S118/S137/S024 + 真实 22 迁移）
├── 03_early_stop_code/
│   ├── README.md                            函数索引 + 决策表 + 五条件 + 边界
│   ├── fit_route_p9_blocks.py.txt           ★ 按行号导出的代码块（先读这个）
│   ├── fit_route.py / fit_cache.py / test_route.py   完整快照
│   ├── POOL_AND_BATCHES.md                  三层池 / 20 模型表 / seed 一致性
│   └── pool_and_batches.json                程序化池清单
└── 04_supplementary/
    ├── 8deg_sensitivity_scan.md             8° 阈值敏感性扫描（+ .json）
    ├── real22_model_selection_changes.md    真实 22 逐谱模型选择变化（+ .json）
    ├── S066_batch1_batch2_detail.md         S066 完整批一/批二明细（+ .json）
    ├── p9_early_stop_verify.json            51 条早停反事实重放（批二逐模型）
    └── bench_101_baseline_report.md         101 条基线报告（2026-12-12）
```

## 一句话结论（详见 `01_report/P9_FINAL_REVIEW_2026-12-21.md`）

- 回归：`tests/run_all.py --api --workers 4` → **63 passed / 0 failed**（30.4 s）。
- 结构复核：`p9_delivery_audit.py` → **21 / 21 PASS**。
- 140 合成：耗时 **20.0 s vs 25.1 s（−20.3%）**，`actual 1498 / reuse 500 / skipped 99`，早停 51/72；
  chosen 变 12（换名 3 + 改进 5 + 早停损失 1 + K_MULT 收窄 3），**无 >5% 退化**（max regret 1.019）。
- 真实 22：**判决 22/22 与基线一致**（含 state 与 rwp），`early_stop=0`，**基本无省时**（同日回滚 A/B −2.4%）。
- 早停反事实重放（51 条）：chosen 变 2（`S097_p03_v6` 1.9% + A→B；`S108_p39_v7` 同 rwp 换名），
  rwp 增益 >5% 的 **0 条**。
- 已知边界：`AUTO_REAL` 未新增（暂缓）、真实谱不早停、`equivalent` 为批内等价（非全池）、
  `K_MULT 0.95→1.40` 导致的 3 条收窄（S024/S118/S137）与 3 条 oracle `-L` 不可达（改善 ≤4%）。

## 复现（4 进程口径）

```bash
cd "D:/bmdrt_fit/LS拟合绿色版"
python tests/run_all.py --api --workers 4
python research/tools/p9_delivery_audit.py
python research/tools/p9_8deg_scan.py
python research/tools/p9_s066_detail.py
python research/tools/p9_early_stop_replay.py --workers 4     # ~9 分钟
python research/tools/p9_delivery_docs.py
python research/tools/p9_export_code.py
git log -1 --format='%H %s'
```

## 版本

- 修改前：`8400856efbcb9d335bfb2320bae3097fdf0f7194`
- 修改后：见 `01_report/COMMIT_SHAS.md`（由 `git rev-parse HEAD` 写入）
- 回滚：`BMDRT_ROUTE_P9=0`
