# P9 交付材料（2026-12-23，Stage C 冻结快照）

指纹路由 → “低成本排除 + 证据驱动扩池 + 拟合结果复用 + 批次早停” 的模型调度改造（`policy=p9_v1`），经 Stage A（缓存/回滚修复）、Stage B（早停保护升级）、P3（指纹软证据，8° 冻结）与 Stage C（归档重生成 + 101 基线刷新 + LF/MANIFEST 规范化）后的**最终交付快照**。

本目录为四组交付材料的冻结快照，所有文本 JSON/MD/PY 统一 **LF**，MANIFEST 记录原始字节 sha1；**不覆盖** `delivery/P9_2026-12-21/` 历史快照。

| 组 | 目录 | 回答什么 |
|---|---|---|
| 第一组 | `01_report/` | 现在**实际冻结**的规则是什么（任务书 / 验收 / 最终审查 / 阈值表 / SHA） |
| 第二组 | `02_regression_data/` | 逐谱回归数据（140 合成 × P9/基线，真实 22 × P9/基线/回滚，缺口 20） |
| 第三组 | `03_early_stop_code/` | 早停实现代码、判定函数、模型池与批次划分；竞争保护是否成立 |
| 第四组 | `04_supplementary/` | 补充验证：8° 扫描、真实 22 迁移、S066 拆批明细、两套早停重放、101 基线刷新 |

```
delivery/P9_2026-12-23/
├── README.md                          ← 本文件（总索引）
├── MANIFEST.json                      ← 文件清单（大小 / sha1，不含自身）
├── 01_report/
│   ├── P9_TASK_BOOK_2026-12-23.md              任务书（含实施结果与 Stage A/B/C 变更）
│   ├── P9_ACCEPTANCE_2026-12-23.md             验收报告
│   ├── P9_FINAL_REVIEW_2026-12-23.md           ★ 最终审查报告
│   ├── P9_PRODUCTION_CONFIG_AND_THRESHOLDS.md  ★ 当前生产配置与阈值表
│   └── COMMIT_SHAS.md                          ★ 修改前后 commit SHA
├── 02_regression_data/
│   ├── README.md                            数据结构与读数注意
│   ├── route_auto_synth140_p9.json          140 合成 P9（Stage C 重生成）
│   ├── route_auto_synth140.json             140 合成 基线
│   ├── route_auto_real22_p9.json            真实 22 P9（Stage C 重生成）
│   ├── route_auto_real22.json               真实 22 基线
│   ├── route_auto_real22_p9_rollback_ab.json 真实 22 同日回滚 A/B
│   ├── route_auto_gaps20_p9.json / .json    缺口 20 补充（P9 为 Stage C 重生成）
│   ├── delivery_metrics.json                21 项 checks + 早停校准
│   └── per_spectrum_analysis.md             逐谱分析（S066/S118/S137/S024 + 真实 22 迁移）
├── 03_early_stop_code/
│   ├── README.md                            函数索引 + 决策表 + 六条件 + 边界
│   ├── fit_route_p9_blocks.py.txt           ★ 按行号导出的代码块（先读这个）
│   ├── fit_route.py / fit_cache.py / test_route.py   完整快照
│   ├── POOL_AND_BATCHES.md                  三层池 / 20 模型表 / seed 一致性
│   └── pool_and_batches.json                程序化池清单
└── 04_supplementary/
    ├── 8deg_sensitivity_scan.md / p9_8deg_scan.json  8° 阈值敏感性扫描
    ├── real22_model_selection_changes.md/.json       真实 22 逐谱模型选择变化
    ├── S066_batch1_batch2_detail.md/.json            S066 完整批一/批二明细
    ├── p9_early_stop_verify.json                     140 早停 51 条反事实重放
    ├── p9_early_stop_verify_gaps.json                缺口 20 早停 14 条重放
    ├── bench_101_refresh_report.md                   ★ 101 基线刷新报告（92 条）
    ├── bench_101_refresh.json / _legacy30.json       全池 75 / 旧池 30 刷新结果
    └── bench_101_baseline_report_2026-12-12.md       旧 101 报告留档
```

## 一句话结论（详见 `01_report/P9_FINAL_REVIEW_2026-12-23.md`）

- 回归：`tests/run_all.py --api` → **74 passed / 0 failed（181.4 s）**；结构复核 `p9_delivery_audit.py` → **21 / 21 PASS**。
- 140 合成：耗时 **28.7 s vs 基线 25.1 s**（哨兵进批一后早停样本多跑 3 个哨兵，actual 1651 / reuse 563 / skipped 99）；chosen 变 11、state 变 13，A97/B43，早停 51/72；两套早停反事实重放（51+14 条）**仅 1 条等值换名、0 条 rwp 损失**。
- 缺口 20：early 14/14，chosen 变 2（`G08_p25` 换名 `P-arcRL1` 0.3999 A；`G18_p48d`→`T17 B` 0.4244），首轮变 4；`G04_p44a` 由补入 `P-par2-W` 哨兵消灭 −4.55% 早停损失。
- 真实 22：chosen/state/rwp **0 差异**、0 早停、22/22 整池；同日回滚 A/B 判决一致；耗时 P9 **71.6 s** vs 回滚 66.6 s（+7.5%，非省时，如实登记）。
- 101 基线刷新：文献 9 条不可恢复（不伪造），当前权威基线 **92 条**；旧池 30 与旧 `baseline` chosen 74/92 一致、与 `gatefix` 86/92 一致，全池 75 的额外耗时来自 36 个 X 家族模型（见 `04_supplementary/bench_101_refresh_report.md`）。
- 已知边界：`AUTO_REAL` 暂缓、真实谱不早停、`unrun_models` 含首轮已跑 `P-RW` 的保守写法、`P-3branch` 参数可辨识性独立研究、orphan 10 条 `-L ≤4%`、两条真实谱退化登记。

## 复现

```bash
cd "D:/bmdrt_fit/LS拟合绿色版"
python tests/run_all.py --api                              # 74 passed
python research/tools/route_prod_eval.py --synth --workers 7 --out research/synth_bank/route_auto_synth140_p9.json
python research/tools/route_prod_eval.py --gaps  --workers 7 --out research/synth_bank/route_auto_gaps20_p9.json
python research/tools/route_real_eval.py --workers 7 --out research/synth_bank/route_auto_real22_p9.json
BMDRT_ROUTE_P9=0 python research/tools/route_real_eval.py --workers 7 --out research/synth_bank/route_auto_real22_p9_rollback_ab.json
python research/tools/p9_delivery_audit.py                 # 21/21 PASS，写 delivery_metrics.json
python research/tools/p9_8deg_scan.py                      # 8° 扫描
python research/tools/p9_s066_detail.py                    # S066 拆批明细
python research/tools/p9_stagec_pack.py                    # 复制快照 + LF + MANIFEST
git log -1 --format='%H %s'
```

101 刷新（耗时较长，约 43 / 17 分钟）：

```bash
python research/tools/bench_101_refresh.py --pool all   --workers 6 --out research/reports/bench_101_refresh.json
python research/tools/bench_101_refresh.py --pool legacy --workers 6 --out research/reports/bench_101_refresh_legacy30.json
```

## 版本

- 修改前：`8400856efbcb9d335bfb2320bae3097fdf0f7194`
- 生产冻结：`e456eb78b0f91872009c3289fee3c5bab87eda52`（Stage C 对 `app/`、`tests/` 零改动）
- 提交链与回滚：见 `01_report/COMMIT_SHAS.md`
- 回滚：`BMDRT_ROUTE_P9=0`
