# P9 / Stage B 模型池定义与批次划分（供检查「遗漏模型 / 重复计算」）

本目录对应交付清单第三组：

| 文件 | 内容 |
|---|---|
| `fit_route_p9_blocks.py.txt` | 按块导出的源码：常量 + `series_l_evidence` + `escalation_pool` + `escalation_batches` + `need_escalate` + `_first_rwp/_competition_report` + `early_stop_check` + `fit_spectrum_auto`（带 `fit_route.py` 原始行号） |
| `fit_route.py` | 完整文件快照（1242 行） |
| `fit_cache.py` | 统一缓存（`fit_cache_key` / `fit_one_cached`，280 行） |
| `test_route.py` | 32 项路由测试（含 S066/S097/G04 真实端到端、P3 软证据） |
| `pool_and_batches.json` | 池与批次的程序化清单 |

---

## 1. 三个池的层级（`fit_route.py`）

```
首轮池 first_pool        指纹规则给出（3–7 个；route_models，P3 软证据只审计不改池）
   │  证据不足（need_escalate → hard / rwp / veto）
   ▼
二档筛选池 pool          20 核心 ∪ first_pool ∪ extra（实测 22–26）
   ├─ batch1             first_pool ∪ extra ∪ 13 核心 + 3 哨兵 = 16（实测 18–22）
   └─ batch2             4 个低优先级（pool \ batch1；blocked 时 3）
```

- `escalation_batches(extra, ft)` 返回 `(pool, batch1, batch2)`；`escalation_pool()` 只是 `[0]` 的兼容包装。
- `pool = batch1 + [m for m in batch2 if m not in batch1]`，三者均已去重、只含 `MODELS` 中存在的模型。
- **`blocked`** 时 W 类（`P-RW`、`P-2arc-Win`、`P-par2-W`）从 b1、b2 一并剔除（证据矛盾，属已验证排除，不算未跑哨兵）；`N-nested2-R` 是 NA 不受影响 → 池 17（b1 14 / b2 3）。

## 2. 二档池 20 个模型（= 旧 fingerprint_v3 的 20 核心，逐个核对一致）

| 批次 | 模型清单 | 数 |
|---|---|---|
| **batch1 核心（13）** | `P-arcRL`, `P-3arcRL`, `P-arcRL1`, `P-arcLpar`, `P-3branch`, `P-ads`, `P-arcRL-mix`, `P-2arc-LR`, `V-K1-ZARC-W`, `N-nested1-W`, `N-nested1-Ws`, `T16_bmdrt_nested2`, `T17_bmdrt_nested1` | 13 |
| **batch1 必要竞争哨兵（3）** | `N-nested2-R`, `P-2arc-Win`, **`P-par2-W`** | 3 |
| **batch2 低优先级（4）** | `P-4branch`, `T15_bmdrt_adr`, `P-RW`, `N-nested1-Wo` | 4 |

- Stage B 把 3 个哨兵由 batch2 移到 batch1：**未运行不得宣称已排除竞争拓扑**（早停第 6 条）。`P-par2-W` 是复审时由缺口 G04 实证补入的（初版漏它 → G04 早停在 0.4516 丢掉 0.4319）。
- 实测批次规模：正常 b1 16 / b2 4（并入首轮 3–7 个后，140 合成 b1n 分布 `19:61, 18:5, 22:4, 20:2`；b2n `4:65, 3:7`）；真实 22 b1n 17–23、b2n 3–4。

核对结果（`p9_delivery_audit.py` 检查项 C1–C6）：

| 检查 | 结果 |
|---|---|
| `batch1 ∪ batch2 == pool` 且互斥 | ✅ 20 = 16 + 4 |
| 与旧 20 核心一致（新增 0 / 缺少 0） | ✅ |
| P 族 13 个全部在池内 | ✅ |
| 池内不含 X 族、不含 K4 | ✅ |
| blocked 时恰少 3 个 W 类 P | ✅ 17（b1 14 / b2 3） |
| `extra` 去重 + 过滤库外名 | ✅ |

## 3. 是否遗漏模型？

**二档池不变（20 个核心与旧版完全相同）**，所以「漏模型」只可能来自两处，都已核对：

1. **`auto_L` 追加的 `-L` 候选**：路由层给的 `first_pool` 不含 `-L`，实际补 `-L` 发生在 `fit_pipeline.fit_spectrum` 的 `auto_L` 分支（判据 1：最高 3 点 Im>0 ≥2；判据 2：`hf_phase > 8°`；P3 起 `HF_PHASE_TRIGGER=8.0` 为单一阈值源）。
   - 140 条里发生追加的样本：P9 **14 条 / 40 个槽位**；基线 31 条 / 85 个槽位。
   - P9 的 14 条全部由判据 1 触发，无 Lin-KK-only；这 14 条选中的都不是 `-L`（0/14）——追加槽位没改变判决，只多花算力。
2. **oracle 最优不在可达池的样本**：用 `oracle_fits_140.json`（UNION14 池）逐条找「可用且 rwp 最小」的模型，不在首轮池 ∪ 二档池的 10 条**全部是 `-L` 模型**（`V-K1-ZARC-L` 9 + `V-K2-ZARC-L` 1），`hf_phase` 在 −0.6°…0.2°（两判据均不触发）。这 10 条里 `-L` 相对无 `-L` 改善 **≤4%**，基线同样没补（0/10），属已声明的边界，不是回归。

> 结论：**二档池没有漏模型**；哨兵进批一后，早停样本能看到所有已知有竞争力的拓扑。

## 4. 是否存在重复计算？（逐层核对）

| 检查 | 结果 |
|---|---|
| 每条扩池样本 `batch1_n + batch2_n == esc_pool_n` | ✅ 72/72（140） |
| 早停样本 `batch2_ran == 0`；未早停样本 `batch2_ran > 0` | ✅ |
| 最终池规模 == 实际拟合 + 剪枝跳过（`pool_n == actual_fits + skipped`） | ✅ 140/140（1651 + 99 = 1750） |
| `actual_fits` 超过路由定义池的样本 | 3 条（`S049_RW_v8`、`S096_p03_v5`、`S100_p03_v9`），**全部**由 `auto_L` 追加 `-L` 解释（C11 通过）；不是重复拟合 |
| 首轮已跑候选在批一/批二是否重算 | 不重算：`prefit` 深拷贝复用，`reuse_hits` 计数（140 条 563 次） |
| 同一 (谱,模型) 是否出现两次实际拟合 | 无：`fit_counts.pool_n` 是去重后的模型集合大小 |

**重复计算的语义澄清**：`actual_fits` 只统计「真正调用了 `fit_one` 的次数」，`prefit` 复用与缓存命中都不计。140 条闭式：**首轮 463 + 批一 1110 + 批二 78 = 1651**（`reuse_hits=563`、`skipped=99`、`pool_n=1750`）。

## 5. seed 一致性（分批会不会改变同一模型的解）

- `fit_pipeline.fit_spectrum(..., seed_basis=pool)`：seed 按**完整二档池**的位置算（`fit_pipeline._seed_of`：V 模型按 V 子序列 `100+i`，其余按整池下标 `100+i`）。Stage B 起**首轮也传 `seed_basis=_sb0`**（= `escalation_batches(sel+extra)[0]`），修掉了 Stage A 发现的首轮 seed 错位；首轮、批一与整池共用同一基准。
- 副作用如实登记：缺口 20 有 4 条首轮数值变（`G08/G09/G14/G17`），最终 chosen 仅 `G08_p25` 换名（rwp 仍 0.3999 A）；140 首轮与真实 22 首轮 0 差异。
- `auto_L` 追加的 `-L` 模型：seed 由 `seed_basis` 的整池下标决定，不受批次影响。
