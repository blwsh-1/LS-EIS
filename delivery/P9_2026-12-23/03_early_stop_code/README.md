# 第三组：早停实现与模型池 / 批次划分

用途：检查竞争等价集合保护是否能够正确实现、是否存在遗漏模型或重复计算。
本组代码快照对应 `e456eb7` 冻结生产代码（Stage C 零生产代码改动）。

## 文件

| 文件 | 内容 |
|---|---|
| `fit_route_p9_blocks.py.txt` | **推荐先读**。P9/Stage B/P3 相关代码块按原始行号导出：常量（L49–97）、`series_l_evidence`（L367–399）、`escalation_pool`（L593–637）、`escalation_batches`（L640–693）、`need_escalate`（L696–782）、`_first_rwp`+`_competition_report`（L797–867）、`early_stop_check`（L870–985）、`fit_spectrum_auto`（L988–1242）。每块带 `# === 原始 Lxx–Lyy ===` 头。 |
| `fit_route.py` | `app/panel/fit_route.py` 完整快照（1242 行） |
| `fit_cache.py` | `app/panel/fit_cache.py` 完整快照（280 行，统一拟合缓存） |
| `test_route.py` | `tests/test_route.py`（32 项路由断言，含 S066/S097/G04 真实端到端与 P3 软证据） |
| `POOL_AND_BATCHES.md` | **池与批次说明**：三层池结构、20 模型表、是否遗漏模型、是否重复计算、seed 一致性 |
| `pool_and_batches.json` | 程序化清单：`batch1`(16=核心 13+哨兵 3) / `batch2`(4) / `blocked` / `model_info` / `total_models=108` |

## 关键函数索引（`fit_route.py`）

| 函数 / 常量 | 行 | 作用 |
|---|---|---|
| `POLICY` / `K_MULT` / `VETO_*` / `EARLY_STOP_*` | 49–58 | 冻结阈值 |
| `HF_PHASE_TRIGGER` / `STRONG` / `GREY` | 71–73 | P3 软证据分级（8° 唯一候选触发；12°/4° 仅分级） |
| `SENTINEL_MODELS` / `LOW_PRIORITY_MODELS` | 94–95 | Stage B 三哨兵 / 四低优先级 |
| `_p9_enabled()` | 99 | `BMDRT_ROUTE_P9` 开关（`0` → fingerprint_v3） |
| `noise_est_d2` | 104 | 旧噪声估计（仅诊断写 `route.noise_d2`） |
| `noise_est_local` | 114 | P9 噪声：5 点局域二次 + 杠杆校正，只用实部，`median/0.6745*100` |
| `resid_structure` | 149 | 残差结构指标 `acf/band/band_max_ratio/bmr_loc/bmr_d2/trend/run/maxpt` |
| `veto_reason` | 232 | 否决判据（`VETO_ACF 0.65 / VETO_BMR 2.5 / VETO_TREND 0.30 / VETO_RUN 0.28`，`bmr_loc<1.0` 时形状不否决） |
| `extract_features` | 265 | 指纹特征（含 `hf_phase` / `top3` / `top3_im_pos`） |
| `series_l_evidence` | 367 | P3 软证据四级 `strong/mid/weak/none`（只审计与文案，零行为变更） |
| `fingerprint_confidence` | 402 | 置信度（只影响优先级，不删模型；`series_L` 按软证据分档） |
| `route_models` | 450 | 首轮短名单（`first_pool`）+ `why` + `flags['soft']` |
| `escalation_pool` | 593 | 二档 20 池兼容包装（=`escalation_batches(...)[0]`） |
| `escalation_batches` | 640 | `(pool, batch1, batch2)`，互斥且并集 == 池 |
| `need_escalate` | 696 | 决策表 `(esc, why, meta)` |
| `_first_rwp` + `_competition_report` | 797–867 | 竞争报告 `{best,best_model,gain,competitors,unrun_sentinels}` |
| `early_stop_check` | 870 | 早停**六条件**（原五条件 + 必要竞争哨兵）+ `stopped_by` |
| `fit_spectrum_auto` | 1002 | 调度主流程（首轮 → 决策 → 批一 → 早停 → 批二） |

## 决策表（`need_escalate`）

| # | 条件 | `why` |
|---|---|---|
| ① | 状态 C/D/None 或 chosen rwp 缺失 | `hard` |
| ② | `rwp > max(K_MULT·noise, 0.5)` | `rwp` |
| ③ | 状态 A/B 且 `veto_reason(resid_structure(...))` 非空 | `veto` |
| ④ | 其余 | `stop`（不扩池） |

## 早停六条件（`early_stop_check`，必须全部满足）

1. 状态 A/B 且 chosen 的加权 rwp 有限；
2. `rwp ≤ max(EARLY_STOP_RWP_MULT·noise, 0.5)`，`EARLY_STOP_RWP_MULT=1.50`；
3. chosen 的残差结构干净（`veto_reason` 未命中）；
4. chosen rwp 与**批内 `admissible` 候选**最优 rwp 相差 ≤ `EARLY_STOP_GAP=10%`；
5. 首轮 A 态且 chosen 仍是首轮模型 → chosen 不变且 rwp 漂移 <5%；
6. **必要竞争哨兵（`N-nested2-R`、`P-2arc-Win`、`P-par2-W`）全部已运行且未 skipped**（池里没有的哨兵不要求，blocked 时剔除 W 类哨兵属已验证排除）。

`stopped_by` 四值：`none`（真早停）、`competition`（仅第 6 条失败）、`conditions`（其他条件失败）、`state`（批一 C/D 不可采纳）。
`batch2` 为空时强制 `early_stop=False`。

## 「计算早停」vs「搜索完成」

| 路径 | `search_scope` | `search_complete` | `unrun_models` |
|---|---|---|---|
| 不扩池（首轮 A 态直接返回） | `first_only` | `False`（恒） | 二档池里未跑的 |
| 批一后早停 | `batch1_only` | `False` | `list(b2)`（通常 4 个，blocked 3 个） |
| 批二跑完（整池） | `full_pool` | `(unrun_models == [])` | `[m for m in pool if m not in fits]` |

早停层只表示「计算可以停」；**是否搜索完成由 `search_complete` 单独回答**。回滚路径（`BMDRT_ROUTE_P9=0`）保持旧字段集，不写这些字段。

## 竞争等价集合保护：能不能正确实现？

- `equivalent` 由 `fit_decide.result_state` 在**当次 `fit_spectrum` 的模型集**上算：早停时只覆盖批一 19–23 个，**不是全池等价**。
- 结构上靠早停第 4 条 + 第 3 条 + 第 2 条 + 新增第 6 条（哨兵必跑）保护。
- 经验校验（`04_supplementary/p9_early_stop_verify.json` 51 条 + `p9_early_stop_verify_gaps.json` 14 条，共 65 条早停反事实重放）：140 仅 `S108_p39_v7` 等值换名（`T17` ↔ `P-arcLpar` 同 rwp 0.439 B）、缺口 20 全 0 变化；**rwp 损失 >5% 的 0 条**。Stage A→B 的关键改善：`S097_p03_v6` 由批一损失 −1.9% 变为批一即 `N-nested2-R A 0.4296`，`G04_p44a` 补入 `P-par2-W` 哨兵后消灭 −4.55% 损失。
- 非早停样本：批二必跑，`equivalent` 在整池上重算，保护完整；不扩池样本只在首轮池算 `equivalent`（省算力取舍，已由校准表量化）。

## 是否有遗漏模型 / 重复计算

- **无遗漏**（C1/C2/C3/C4）：池 20 == 旧 20 核心（新增 0 / 缺 0），P 族 13 全在，K2/K3 不被指纹删除，无 X 族、无 K4；`blocked` 时恰少 3 个 W 类 P（池 17）。
- **无重复**（C9）：140/140 `fit_counts.pool_n == actual_fits + skipped`；`reuse_hits` 是 `prefit` 复用（批一复用首轮、批二复用批一），不计入 `actual_fits`；`cache_hits` 与 `actual_fits` 不重叠。
- **seed 一致**：`fit_spectrum(..., seed_basis=pool)` 让首轮、批一与整池共用同一 seed 基准（Stage B 修正首轮错位）。
- **auto_L 的 `-L`**：由 `fit_pipeline` 在 `fit_spectrum` 内追加，**不进入** `route` 的池计数（`esc_pool_n/batch1_n/batch2_n` 不含 `-L`）；`fit_counts.pool_n` 与 `actual_fits` 含 `-L`。这是 C10/C11 检查到的 3 条“超池”样本（`S049/S096/S100`）的来源。
