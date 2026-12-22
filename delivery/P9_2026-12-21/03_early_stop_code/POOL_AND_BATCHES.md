# P9 模型池定义与批次划分（供检查「遗漏模型 / 重复计算」）

本目录对应交付清单第三组：

| 文件 | 内容 |
|---|---|
| `fit_route_p9_blocks.py.txt` | 按块导出的源码：常量、`escalation_pool`、`escalation_batches`、`need_escalate`、`_first_rwp` + `early_stop_check`、`fit_spectrum_auto`（带 `fit_route.py` 原始行号） |
| `fit_route.py` | 完整文件快照（917 行） |
| `fit_cache.py` | 统一缓存（`fit_cache_key` / `fit_one_cached`） |
| `test_route.py` | 21 项路由测试（含早停、批次、否决、缓存） |
| `pool_and_batches.json` | 池与批次的程序化清单（由本目录脚本生成） |

---

## 1. 三个池的层级（`fit_route.py`）

```
首轮池 first_pool        指纹规则给出（3–7 个；route_models）
   │  证据不足（need_escalate → hard / rwp / veto）
   ▼
二档筛选池 pool          20 核心 ∪ first_pool ∪ extra（实测 21–26）
   ├─ batch1             first_pool ∪ extra ∪ 13 个核心   （实测 16–19，按首轮并集大小浮动）
   └─ batch2             pool \ batch1                     （7 个；blocked 时 4 个）
```

- `escalation_batches(extra, ft)` 返回 `(pool, batch1, batch2)`；`escalation_pool()` 只是 `[0]` 的兼容包装。
- `pool = batch1 + [m for m in batch2 if m not in batch1]`，三者均已去重、只含 `MODELS` 中存在的模型。
- `blocked` 只剔除 3 个 W 类 P 模型（`P-RW` / `P-2arc-Win` / `P-par2-W`），且只从 batch2 剔。

## 2. 二档池 20 个模型（= 旧 fingerprint_v3 的 20 核心，逐个核对一致）

| 批次 | 模型清单 | 数 |
|---|---|---|
| **batch1** | `P-arcRL`, `P-3arcRL`, `P-arcRL1`, `P-arcLpar`, `P-3branch`, `P-ads`, `P-arcRL-mix`, `P-2arc-LR`, `V-K1-ZARC-W`, `N-nested1-W`, `N-nested1-Ws`, `T16_bmdrt_nested2`, `T17_bmdrt_nested1` | 13 |
| **batch2** | `P-4branch`, `T15_bmdrt_adr`, `P-RW`, `P-2arc-Win`, `P-par2-W`, `N-nested2-R`, `N-nested1-Wo` | 7 |

核对结果（`p9_delivery_audit.py` 检查项 C1–C6）：

| 检查 | 结果 |
|---|---|
| `batch1 ∪ batch2 == pool` 且互斥 | ✅ 20 = 13 + 7 |
| 与旧 20 核心一致（新增 0 / 缺少 0） | ✅ |
| P 族 13 个全部在池内 | ✅（`P-*` 12 个 + `T15_bmdrt_adr`，`family=='P'` 共 13） |
| 池内不含 X 族、不含 K4、不含 `V-K*` 无 W 者 | ✅ |
| blocked 时恰少 3 个 W 类 P | ✅ 17 |
| `extra` 去重 + 过滤库外名 | ✅ |

## 3. 是否遗漏模型？

**二档池不变（20 个核心与旧版完全相同）**，所以「漏模型」只可能来自两处，都已核对：

1. **`auto_L` 追加的 `-L` 候选**：路由层给的 `first_pool` 不含 `-L`（`route_models` 只在 `hf_phase>8°` 时显式补 `V-K*-ZARC-L`），实际补 `-L` 发生在 `fit_pipeline.fit_spectrum` 的 `auto_L` 分支（`fit_pipeline.py:111-128`），对 `V-K*` 基座逐个追加 `-L`。
   - 140 条里发生追加的样本：P9 **14 条 / 40 个槽位**；基线 31 条 / 85 个槽位。
   - P9 的 14 条全部由判据 1（最高 3 点 Im>0 ≥2）触发，无 Lin-KK-only；这 14 条**选中的都不是 `-L`**（0/14），即追加的槽位没改变判决，只多花了算力。
2. **oracle 最优不在可达池的样本**：用 `oracle_fits_140.json`（UNION14 池）逐条找「可用且 rwp 最小」的模型，检查它是否在首轮池 ∪ 二档池里：
   - 不在可达池的 10 条，**全部是 `-L` 模型**（`V-K1-ZARC-L` 9 条 + `V-K2-ZARC-L` 1 条），且这些样本的 `hf_phase` 都在 −0.6° 到 0.2° 之间（rule1 未被触发、判据 2 也不触发 → 按「`-L` 只是候选、不是结论」的立场不补）。
   - 这 10 条里，`-L` 相对无 `-L` 的改善 **≤4%**（最大 S025 的 0.844→0.809），**没有一条超过 5%**；基线在这 10 条上同样没补 `-L`（0/10），故不是回归。
   - 其余 130 条的 oracle 最优都在可达池内。

> 结论：**二档池没有漏模型**；「oracle 最优是 `-L` 但没补」的 10 条由 `detect_L` 判据的取舍决定（Rwp 改善 ≤4%，不构成候选生成的正当理由），属已声明的边界，不是 P9 引入。

## 4. 是否存在重复计算？（逐层核对）

| 检查 | 结果 |
|---|---|
| 每条扩池样本 `batch1_n + batch2_n == esc_pool_n` | ✅ 72/72 |
| 早停样本 `batch2_ran == 0`；未早停样本 `batch2_ran > 0` | ✅ |
| 最终池规模 == 实际拟合 + 剪枝跳过（`pool_n == actual_fits + skipped`） | ✅ 140/140 |
| `actual_fits` 超过路由定义池的样本 | 3 条（S049_RW_v8、S096_p03_v5、S100_p03_v9），**全部**由 `auto_L` 追加 `-L` 解释（检查 C11 通过）；不是重复拟合 |
| 首轮已跑候选在批一/批二是否重算 | 不重算：`prefit` 深拷贝复用，`reuse_hits` 计数（140 条 500 次） |
| 同一 (谱,模型) 是否出现两次实际拟合 | 无：`fit_counts.pool_n` 是去重后的模型集合大小 |

**重复计算的语义澄清**：`actual_fits` 只统计「真正调用了 `fit_one` 的次数」，`prefit` 复用与缓存命中都不计。因此 `actual_fits + reuse_hits + skipped = Σ pool_n`，140 条为 1498 + 500 + 99 = 2097（含首轮单独计的 463，闭式见 `02_regression_data/delivery_metrics.json` 的 `first_actual=463`、`batch1_ran=894`、`batch2_ran=141`，463 + 894 + 141 = 1498 ✅）。

## 5. seed 一致性（分批会不会改变同一模型的解）

- `fit_pipeline.fit_spectrum(..., seed_basis=pool)`：seed 按**完整二档池**的位置算（`fit_pipeline.py:155-165`），V 模型按 V 子序列 `100+i`，其余按整池下标 `100+i`。批一与批二都用同一个 `seed_basis=pool`，故同一模型在「批一」与「整池」得到同一 seed → 同一解。
- 实测抽检 6 条（S066、S119、S131、S088、S049、S017）：批一与整池对共享模型的 `rwp_w` **逐位相同**（差 < 1e-6）。
- `auto_L` 追加的 `-L` 模型：`extra` 里不含 `-L`，其 seed 由 `seed_basis` 的整池下标决定，不受批次影响（抽检 S049/S131 的 `-L` 在批一与整池同值）。
