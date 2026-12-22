# 第三组：早停实现与模型池 / 批次划分

用途：检查竞争等价集合保护是否能够正确实现、是否存在遗漏模型或重复计算。

## 文件

| 文件 | 内容 |
|---|---|
| `fit_route_p9_blocks.py.txt` | **推荐先读**。P9 相关代码块按原始行号导出：阈值常量（L49-63）、`escalation_pool`（L478-498）、`escalation_batches`（L500-544）、`need_escalate`（L546-625）、`_first_rwp`+`early_stop_check`（L627-716）、`_scaled_progress`+`fit_spectrum_auto`（L719-917）。每块带 `# === 原始 Lxx–Lyy ===` 头。 |
| `fit_route.py` | `app/panel/fit_route.py` 完整快照（917 行，42 KB） |
| `fit_cache.py` | `app/panel/fit_cache.py` 完整快照（189 行，统一拟合缓存） |
| `test_route.py` | `tests/test_route.py`（21 项路由断言，含阈值/否决/早停/policy） |
| `POOL_AND_BATCHES.md` | **池与批次说明**：三层池结构、20 模型表、是否遗漏模型、是否重复计算、seed 一致性 |
| `pool_and_batches.json` | 程序化清单：`batch1_core`(13) / `batch2_core`(7) / `blocked`(3) / `model_info` / `total_models=108` |

## 关键函数索引（`fit_route.py`）

| 函数 | 行 | 作用 |
|---|---|---|
| `POLICY` / `K_MULT` / `VETO_*` / `EARLY_STOP_*` | 49–58 | 冻结阈值 |
| `_p9_enabled()` | 61 | `BMDRT_ROUTE_P9` 开关（`0` → fingerprint_v3） |
| `noise_est_d2` | 66 | 旧噪声估计（仅诊断写 `route.noise_d2`） |
| `noise_est_local` | 76 | P9 噪声：5 点局域二次 + 杠杆校正，只用实部，`median/0.6745*100` |
| `resid_structure` | 111 | 残差结构指标 `acf/band/band_max_ratio/bmr_loc/bmr_d2/trend/run/maxpt` |
| `veto_reason` | 194 | 否决判据（`VETO_ACF 0.65 / VETO_BMR 2.5 / VETO_TREND 0.30 / VETO_RUN 0.28`，`bmr_loc<1.0` 时形状不否决） |
| `extract_features` | 227 | 指纹特征（含 `hf_phase` / `top3` 供 `detect_L`） |
| `fingerprint_confidence` | 326 | 置信度（只影响优先级，不删模型） |
| `route_models` | 359 | 首轮短名单（`first_pool`）+ `why` + `flags` |
| `escalation_pool` | 478 | 二档 20 池（=13 核心 + 7 扩展），`blocked` 时剔 3 个 W 类 → 17 |
| `escalation_batches` | 500 | `(pool, batch1, batch2)`，互斥且并集 == 池 |
| `need_escalate` | 546 | 决策表 `(esc, why, meta)` |
| `early_stop_check` | 639 | 早停五条件 |
| `fit_spectrum_auto` | 733 | 调度主流程（首轮 → 决策 → 批一 → 早停 → 批二） |

## 决策表（`need_escalate`）

| # | 条件 | `why` |
|---|---|---|
| ① | 状态 C/D/None 或 chosen rwp 缺失 | `hard` |
| ② | `rwp > max(K_MULT·noise, 0.5)` | `rwp` |
| ③ | 状态 A/B 且 `veto_reason(resid_structure(...))` 非空 | `veto` |
| ④ | 其余 | `stop`（不扩池） |

## 早停五条件（`early_stop_check`，必须全部满足）

1. 状态 A/B 且 chosen 的加权 rwp 有限；
2. `rwp ≤ max(EARLY_STOP_RWP_MULT·noise, 0.5)`，`EARLY_STOP_RWP_MULT=1.50`；
3. chosen 的残差结构干净（`veto_reason` 未命中）；
4. chosen rwp 与**批内 `admissible` 候选**最优 rwp 相差 ≤ `EARLY_STOP_GAP=10%`；
5. 首轮 A 态且 chosen 仍是首轮模型 → chosen 不变且 rwp 漂移 <5%。

`batch2` 为空时强制 `early_stop=False`。返回 `(ok, reasons, meta{state,rwp,thr,veto,resid})`，
`fit_spectrum_auto` 写入 `route.early_stop_detail = {state,rwp,thr,veto,reasons}`。

## 竞争等价集合保护：能不能正确实现？

- `equivalent` 由 `fit_decide.result_state` 在**当次 `fit_spectrum` 的模型集**上算：
  - 批一：16 个 → `res_b1['dec']['equivalent']`；
  - 批二（若跑）：23 个 → `res_b2['dec']['equivalent']`；
  - 早停时最终结果取 `res_b1`，所以 `equivalent` 只覆盖批一 16 个。
- 结构上“保护”靠早停第 4 条（批内 rwp 最优差 ≤10%）+ 第 3 条（残差干净）+ 第 2 条（已到噪声底）。
  它**不**等价于“全池等价保护”：批二 7 个在早停样本里从未被拟合，`equivalent` 里当然看不到它们。
- 经验校验（`04_supplementary/p9_early_stop_verify.json`）：51 条早停样本全部续跑批二 7 个，
  **0 条**出现“批二存在更优可采纳候选”，**0 条**出现 `|ΔBIC|<6` 的批二等价候选，
  **0 条** rwp 改善 >5%。即结构保证是“经验上未被反例打破”，不是数学上的全池保证。
- 非早停样本：批二必跑，`equivalent` 在 23 模型上重算，保护完整。
- 不扩池样本（`stop`，140 条中 68 条）：只在首轮池算 `equivalent`；这是省算力的设计取舍，
  已在验收中用“早停/扩池校准表 + oracle 对比”量化（见 `01_report/P9_FINAL_REVIEW_2026-12-21.md` §4）。

## 是否有遗漏模型 / 重复计算

- **无遗漏**（C1/C2/C3/C4）：池 20 == 旧 20 核心（新增 0 缺 0），P 族 13 全在，`K2/K3` 不被指纹删除，
  无 X 族、无 K4；`blocked` 时恰少 3 个 W 类 P（池 17）。
- **无重复**（C9）：140/140 `fit_counts.pool_n == actual_fits + skipped`；
  `reuse_hits` 是 `prefit` 复用（批一复用首轮、批二复用批一），不计入 `actual_fits`；
  `cache_hits` 与 `actual_fits` 不重叠。
- **seed 一致**：`fit_spectrum(..., seed_basis=pool)` 让批一与整池共用同一 seed 基准，
  抽检 6 条共享模型 `rwp_w` 逐位相同（<1e-6）。
- **auto_L 的 `-L`**：由 `fit_pipeline` 在 `fit_spectrum` 内追加，**不进入** `route` 的池计数
  （`esc_pool_n/batch1_n/batch2_n` 不含 `-L`）；`fit_counts.pool_n` 与 `actual_fits` 含 `-L`。
  这是 C10/C11 检查到的 3 条“超池”样本的来源。
