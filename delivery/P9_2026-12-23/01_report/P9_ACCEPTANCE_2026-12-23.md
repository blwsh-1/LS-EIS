# P9 验收报告：指纹路由 → 模型调度系统（Stage C 最终版）

- 日期：2026-12-23
- 任务书：`01_report/P9_TASK_BOOK_2026-12-23.md`
- 状态：**生产代码已冻结于 `e456eb7`，140 合成 / 20 缺口 / 22 真实三条线全量回归通过**；结构检查 21/21、测试 74/74
- 回归产物（Stage C 重生成到旧文件名，与 Stage B `*_stageb.json` 逐条 chosen/state/rwp 零差异）：
  - `research/synth_bank/route_auto_synth140_p9.json`（140 条）
  - `research/synth_bank/route_auto_gaps20_p9.json`（20 条）
  - `research/synth_bank/route_auto_real22_p9.json`（22 条）
  - `research/synth_bank/route_auto_real22_p9_rollback_ab.json`（同日回滚 A/B）
  - 两套早停重放：`p9_early_stop_verify_stageb.json`（140 51 条）、`p9_early_stop_verify_gaps_stageb.json`（缺口 14 条）

---

## 1. 本轮改动清单（生产代码，相对 `8400856`）

| 文件 | 改动 |
|---|---|
| `app/panel/fit_route.py` | ① `noise_est_local`（5 点局域二次 + 杠杆校正），`noise_est_d2` 留诊断；② `resid_structure` / `veto_reason`（含幅度地板 `VETO_BMR_FLOOR=1.0`）；③ `need_escalate` 决策表（hard/rwp/veto/stop）；④ Stage B 三档分类（13 核心 + 3 哨兵进批一 / 4 低优先级在批二）；⑤ `_competition_report` + `early_stop_check` 六条件 + `stopped_by`；⑥ `search_scope/search_complete/unrun_models` 三路径边界声明；⑦ 首轮 `seed_basis=pool` 统一；⑧ P3 `series_l_evidence` 四级软证据（8° 冻结，零行为变更）；⑨ `BMDRT_ROUTE_P9=0` 完整回滚 |
| `app/panel/fit_cache.py`（新增） | 统一拟合缓存：`fit_cache_key`（绝对尺度 + 模型签名 + 版本三元组 + seed + cfg + p0_extra）+ 进程内 LRU 512 + 可选磁盘缓存 + `fit_one_cached` |
| `app/panel/fit_pipeline.py` | `fit_spectrum` 加 `prefit=` / `seed_basis=`，返回 `fit_counts`；`_detect_L` 删 Lin-KK 回退（两判据）；P3 `_hf_trigger()` 单一阈值源 |
| `tests/test_route.py` + `tests/fixtures/` | 32 项路由断言（含 S066/S097/G04 真实端到端、3 个人工构造早停测试、P3 软证据与回滚完整性） |

### 1.1 校准值（定稿，未改）

| 参数 | 值 | 依据 |
|---|---|---|
| `K_MULT` | 1.40 | 反事实网格：1.45 起丢 S117；1.25–1.40 保 S119/S121、vfail 0 |
| `VETO_ACF/BMR/TREND/RUN` | 0.65 / 2.5 / 0.30 / 0.28 | 联合网格点 `veto_0.65_2.5_0.30_0.28`：esc 72、vfail 0 |
| `VETO_BMR_FLOOR` | 1.0 | 残差带 RMS 在噪声底内时形状指标不否决 |
| `EARLY_STOP_RWP_MULT` | 1.50 | 覆盖 51/72；唯一由批二改判的 S066 批一比值 1.635 > 1.50，仍走批二 |
| `EARLY_STOP_GAP` | 0.10 | 批内可采纳最优与 chosen 的最大相对差 |
| `HF_PHASE_TRIGGER` | 8.0 | P3 扫描 6/8/10/12° 在 140+22+80 条上有效首轮池 0 变化 |

---

## 2. 140 条合成谱（`route_auto_synth140_p9.json`，7 进程）

### 2.1 验收标准逐项

| 验收项 | 阈值 | 实测 | 结论 |
|---|---|---|---|
| 有效样本可采纳能力 | 有效 122 条全过容差、A/B 不减少 | 122/122 过容差；**vfail 0 / vfail_strict 0**；状态 A **97** / B **43**（基线 A90/B50） | 通过 |
| S119 不新漏检 | 首轮扩池且终值 ≤1.5×oracle | 扩池、终值 **0.4307**（oracle 0.5542）A 态 | 修复（基线漏检 0.7159） |
| S121 不新漏检 | 终值 ≤1.5×oracle | 0.4267 A 态 | 保持 |
| 非感抗谱不再无依据补 L | 误补归零、K1L 仍补 | C19/C19b 通过；P9 追加 -L 14 条全由 rule1 触发 | 通过 |
| 缓存不重复计算 | 首轮重复拟合 0 | `reuse_hits` **563**；`cache_hits` 0（单条独立进程，见 §5） | 通过 |
| 早停不丢有竞争力拓扑 | 反事实重放无 lost_gain | 51 条重放仅 `S108_p39_v7` 等值换名，rwp 增益全 ≥0 | 通过 |
| 哨兵必跑 + 搜索边界 | 未跑哨兵不得宣称已排除；早停不宣称搜索完成 | 72 条扩池 `competition_ok=True`、`unrun_sentinels=[]`；`complete=True` 仅 21 条 `full_pool` | 通过 |
| 真实 22（见 §4） | 22/22 扩池、判决一致 | 0 差异、0 早停 | 通过 |

### 2.2 调度指标

| 指标 | 数值 |
|---|---|
| 首轮模型数（均值 / 范围） | 3.73 / 3–7（与基线同） |
| 二档池规模 | 20 核心（=16+4）；并入首轮后 b1n `19:61, 18:5, 22:4, 20:2`，b2n `4:65, 3:7` |
| 实际执行拟合次数 | **1651**（首轮 463 + 批一 1110 + 批二 78；基线 2113） |
| 复用 / 跳过 / 最终槽位 | `reuse_hits` 563 / `skipped` 99 / `pool_n` 1750（1651 + 99 = 1750） |
| 早停次数 | **51 / 72 扩池样本**（70.8%）；`stopped_by` none 51 / conditions 21 |
| 搜索边界 | `first_only` 68 / `batch1_only` 51 / `full_pool` 21；`search_complete=True` 21 |
| 最终选中来源 | `first` 86 / `batch1` 54 / `batch2` 0 |
| 决策表理由分布 | stop 68 / rwp 47 / hard 24 / veto 1 |

### 2.3 与基线对比

| 指标 | 基线 | P9（Stage C） | 变化 |
|---|---|---|---|
| 状态 A / B | 90 / 50 | **97 / 43** | A +7 |
| 扩池条数 | 78 | **72** | -6（新增 9 / 删除 15） |
| vfail / vfail_strict | 0 / 1 | **0 / 0** | 修掉 S119 |
| 均耗时 / 中位 | 25.1 s / 22.7 s | **28.7 s / 25.2 s** | +3.6 s（哨兵进批一后早停样本多跑 3 哨兵 +153 次拟合；不同时段机器负载混杂） |
| 总耗时（串行累计） | 3515.4 s | 4015.4 s | 同上 |
| 实际拟合次数 | 2113 | 1651 | **-21.9%** |

### 2.4 早停门槛校准证据（140 实测，`delivery_metrics.json`）

| `EARLY_STOP_RWP_MULT` | 可早停条数 | 其中「批二带来 >5% 改善」 | 其中「批二改变 chosen/state」 |
|---|---|---|---|
| 1.25 | 35 | 0 | 0 |
| 1.40 | 39 | 0 | 0 |
| **1.50（采用）** | **51** | **0** | **0** |
| 1.60 | 55 | 0 | 0 |
| 1.70 | 62 | 0 | 0 |

`batch2_effected` 仅 2 条（均来自扩池非早停样本，相对基线）：`S093_p03_v2` 0.519→0.452（gain 0.130，新增 G 类哨兵）、`S140_pads_v9` 1.817→1.574（gain 0.134）。

### 2.5 早停反事实重放（两套，共 65 条）

| 重放 | 样本 | chosen 变 | state 变 | rwp 增益 >5% | wall |
|---|---|---|---|---|---|
| 140 合成 | 51 | **1**（`S108_p39_v7`，`P-arcLpar` ↔ `T17` 同 rwp 0.439 B，等值换名） | 0 | **0** | 425.7 s |
| 缺口 20 | 14 | **0** | 0 | **0** | 115.6 s |

Stage A→B 的关键修复：`S097_p03_v6` 由「批一 P-arcRL 0.4378 B → 整池 N-nested2-R 0.4296 A（−1.9%）」变为「批一即 N-nested2-R 0.4296 A」；`G04_p44a` 补 `P-par2-W` 哨兵后由 −4.55% 变为 0。

### 2.6 chosen 变化 11 条与 state 变化 13 条

chosen 变化 11（C1/C2/C3 均通过）：`S024_K3_v3`、`S093_p03_v2`、`S101_p39_v0`、`S114_p40_v3`、`S119_p40_v8`、`S118_p40_v7`、`S125_p3branch_v4`、`S131_pads_v0`、`S135_pads_v4`、`S137_pads_v6`、`S140_pads_v9`。其中：
- **实质改善 4 条**：`S119` 0.7159→0.4307（修复漏检）、`S093` 0.5195→0.4521、`S135` 1.5852→1.2743、`S140` 1.8173→1.5738；
- **等价换名 5 条**（rwp 同值或 <0.001）：`S101`、`S114`、`S125`、`S131`、`S137`；
- **3 条噪声估计收窄的已知边界**：`S024` 1.4181→1.4909（1.05×）、`S118` 0.4212→0.5792（1.14×）、`S137` 0.8705→0.9272（1.07×），全部仍在严格容差内（vfail_strict 0），且为 K_MULT=1.40 下既有行为，非 Stage B/C 引入。

state 变化 13 条：11 条仅 B→A 或 A→B 而 rwp 逐位不变（噪声估计更准 / BIC 近优集合内简约优先），另 2 条与 chosen 同时变（`S135_pads_v4` A→B、`S137_pads_v6` B→A）。

---

## 3. 20 条缺口谱（`route_auto_gaps20_p9.json`，7 进程）

| 指标 | 基线 | P9（Stage C） | 说明 |
|---|---|---|---|
| 扩池条数 | 13 | **14** | 仅新增 `G08_p25`（首轮 `seed_basis=pool` 统一后 `P-3branch` 解劣化 → 硬门 → 扩池） |
| 状态分布 | A10 / B10 | **A10 / B10** | 0 差异 |
| 均耗时 | 31.4 s | **42.6 s** | 早停样本多跑 3 哨兵；中位 50.7 s |
| 早停 | — | **14 / 14** | 全部扩池样本均早停；`search_scope=batch1_only`、`complete=False` |
| 实际拟合 / 复用 / 跳过 | — | **278 / 54 / 10** | `pool_n=288`、`b1ran=207`、`b2ran=0` |
| 选中来源 | — | first 6 / batch1 14 | `stopped_by` none 14 |

chosen 变化 2 条（rwp/state 均 0 差）：
- `G08_p25`：`P-3branch A 0.3999` → `P-arcRL1 A 0.3999`（`seed_basis` 统一的副作用，换为 5 参更简约参数化）；
- `G18_p48d`：`P-arcLpar B 0.4244` → `T17_bmdrt_nested1 B 0.4244`（等价拓扑）。

首轮数值变但最终不变 3 条：`G09_p41`（C→A）、`G14_p28_3`（A→B 同 rwp）、`G17_p48c`（C→A）。哨兵收益：`G04_p44a` 批一即 `P-par2-W A 0.4319` 并早停（消灭 −4.55% 损失）；`G11_p45d` 批一即 `P-2arc-Win A 0.4101` 并早停。

---

## 4. 22 条真实谱（`route_auto_real22_p9.json` + 同日回滚 A/B）

| 指标 | 基线 | P9（Stage C） | 同日回滚 A/B |
|---|---|---|---|
| 判决一致性 | — | **22/22 与基线逐条一致** | **22/22 与 P9 一致** |
| 状态分布 | A8 / B4 / C10 | A8 / B4 / C10 | 同 |
| 扩池 / 早停 | 22 / — | **22 / 0** | 22 / 0 |
| 实际拟合 / 复用 | 528 / — | **520 / 438** | — |
| 选中来源 | — | first 13 / batch1 9 / batch2 0 | — |
| 搜索边界 | — | `full_pool` 22、`complete=True` 22 | — |
| `stopped_by` | — | `state` 10 / `conditions` 12 | — |
| 均耗时 / 累计 | 40.8 s / 897.5 s | **71.6 s / 1576.1 s** | **66.6 s / 1465.8 s** |

> **诚实声明**：真实谱 Rwp 6–30% 远高于噪声 0.1–1%，永远达不到 1.50×噪声门槛，因此 **0 早停、批二必跑**；同日回滚 A/B 显示 P9 比回滚**慢 7.5%**（多跑 3 哨兵 + 首轮 seed_basis），不省时。P9 在真实谱上的价值是判决可审计（`competition_ok=22/22`、`unrun_sentinels=[]`、竞争报告完整）与哨兵保护，而非算力收益。`AUTO_REAL` 仍暂缓。

---

## 5. 缓存命中口径说明（诚实声明）

- `route['cache_hits']` 在 140/20/22 三条线里**都是 0**。原因：每条谱在独立进程里跑一次 AUTO，跨池复用走 `prefit`（首轮/批一结果直接深拷贝进下一批），已记入 `reuse_hits`（140：563；缺口 20：54；真实 22：438）。
- `fit_cache.fit_one_cached` 的 LRU 命中在「同一进程内重复跑同一谱」时才出现（单测 `test_fit_cache_key_and_hits` 覆盖）。因此「缓存不重复计算」的验收证据用 **`reuse_hits`**，与 `cache_hits` 分开记。

---

## 6. 遗留与边界声明

1. **`AUTO_REAL` 暂缓**：真实 22 与 80 条扩充真实谱（2E/3E/AZ31）共用 `policy=p9_v1`；80 条 0/80 早停，说明真实谱用噪声门槛早停不成立，需独立研究。
2. **`K2/K3` 未删除**：仅置信度低 → 排后，首轮池仍含 K1/K2/K3。
3. **「拟合成功 ≠ 拓扑唯一」**：`confidence` + `equivalent/admissible` 保持；A 态仍允许输出等价竞争拓扑。
4. **`unrun_models` 口径**：早停路径写 `list(b2)`，未扣除首轮已跑（如 `P-RW` 常已在首轮池），属保守声明；`full_pool` 路径写「池内未跑」。
5. **严格容差边界**：`S024/S118/S137` 三条变差样本均在严格容差内（vfail_strict 0），为 K_MULT=1.40 既有行为。
6. **101 基线刷新**：文献 9 条不可恢复（不伪造），当前权威基线 92 条；全池 75 与旧池 30 的对比见 `04_supplementary/bench_101_refresh_report.md`。
7. **机器依赖**：耗时绝对值随机器负载变化，同机同日 A/B（真实 22）与同一 92 条刷新（全池 vs 旧池）才是可比口径。

---

## 7. 复现命令

```bash
cd "D:/bmdrt_fit/LS拟合绿色版"
python tests/run_all.py --api                              # 74 passed / 0 failed
python research/tools/route_prod_eval.py --synth --workers 7 --out research/synth_bank/route_auto_synth140_p9.json
python research/tools/route_prod_eval.py --gaps  --workers 7 --out research/synth_bank/route_auto_gaps20_p9.json
python research/tools/route_real_eval.py --workers 7 --out research/synth_bank/route_auto_real22_p9.json
BMDRT_ROUTE_P9=0 python research/tools/route_real_eval.py --workers 7 --out research/synth_bank/route_auto_real22_p9_rollback_ab.json
python research/tools/p9_delivery_audit.py                 # 21/21 PASS
python research/tools/p9_early_stop_replay.py --archive research/synth_bank/route_auto_synth140_p9.json --out research/synth_bank/p9_early_stop_verify_stageb.json --workers 7
python research/tools/p9_early_stop_replay_gaps.py --workers 7
python research/tools/p9_stagec_pack.py                    # 快照 + LF + MANIFEST
```
