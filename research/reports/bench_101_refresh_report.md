# 101 条基准刷新报告（Stage C，2026-12-23）

- 代码版本：`e456eb78b0f91872009c3289fee3c5bab87eda52`（Stage B + P3 之后，`dirty=true` 表示工作区有未入库的报告/脚本，**生产代码 `app/` 与 `tests/` 相对 `e456eb7` 零改动**）
- 刷新脚本：`research/tools/bench_101_refresh.py`（仓库内自包含加载器，见 §6）
- 结果文件：`research/reports/bench_101_refresh.json`（全池 75）、`research/reports/bench_101_refresh_legacy30.json`（旧池 30）
- 旧基线：`bench_101_baseline.json`（commit `1a6fc0b`，2026-12-13 00:24:40，101 条，total_time 2828.9 s）；`bench_101_gatefix.json`（commit `f7893bb`，2026-12-14 10:22:25，101 条，total_time 2939.2 s）
- 旧报告留档：`research/reports/bench_101_baseline_report.md`（2026-12-12，已复制到交付 `04_supplementary/bench_101_baseline_report_2026-12-12.md`）

---

## 1. 一句话结论

旧 101 条基线的 **9 条文献谱不可恢复**（`load9` 源码与谱数组在 git 历史与任何快照中均不存在），因此不再伪造、不重放，当前可重放的权威基线为 **92 条（42 合成 + 26 RC/ZARC + 24 真实）**。用同一份 92 条数据、当前代码、两种模型池各跑一遍：

- **全池 75（生产 `FAMILY_MODELS['ALL']`，含 36 个 X 家族）**：92/92 成功；相对旧 `gatefix` chosen 一致 62/92，相对旧 `baseline` 一致 52/92；17 条选择了 X 家族模型 → 相对旧池 30 共 28 条 chosen 变化（17 条由 X 引起，11 条为非 X 的参数/判决改动）。
- **旧池 30（与 `1a6fc0b` 同池，用于隔离「代码/判决改动」与「扩池」）**：92/92 成功；相对旧 `baseline` chosen 一致 **74/92**、rwp 一致 75/92，相对旧 `gatefix` chosen 一致 **86/92**、rwp 差 6 条 → 全部差异来自 `a356c73` 起的 P3 模型层与判决层改动，**不是路由代码回归**。
- **耗时差异已解释**：全池 75 的 `sum_dt=15532.6 s`（均值 168.8 s/条）≈ 旧池 30 的 2.6 倍，原因是每谱候选数由 ~23 增至 ~53（`n_cand` 4861 vs 2109），并非算法退化；墙钟时间跨机时不可直接比。

---

## 2. 运行完整性

| 指标 | 全池 75（`bench_101_refresh.json`） | 旧池 30（`bench_101_refresh_legacy30.json`） |
|---|---|---|
| 成功 / 总数 | **92 / 92** | **92 / 92** |
| 异常 / 完成率 | 0 / 100.0% | 0 / 100.0% |
| 时间戳 | 2026-12-23 12:28:21 | 2026-12-23 12:57:47 |
| 模型池 | 75（VK_SCAN 18 + NA_NESTED 8 + P_POOL 13 + X 36） | 30（VK_SCAN 18 + NA_NESTED 8 + P_POOL 4） |
| 分类 | 42 合成 + 26 RC/ZARC + 24 真实 + 0 文献 | 同左 |
| workers | 6（每 worker 单线程 BLAS） | 6 |
| `sum_dt`（串行累计） | 15532.6 s | 6017.7 s |
| `wall_s`（墙钟） | 2609.8 s | 1018.1 s |
| 文献 9 条 | `status='unrecoverable'`（不伪造） | 同左 |

**文献 9 条清单**：`P-3branch`、`P-ads`、`P-4branch`、`N-nested2-Qb`、`N-nested2-R`、`N-nested1-W`、`N-nested1-Ws`、`N-nested1-Wo`、`T17_bmdrt_nested1`。原因见 `bench_101_refresh.py` 头部说明：旧 `bench_run.load9` 源码、谱数组与真值参数已随临时脚本删除，任何快照/git 历史均不存在。旧 101 条结果仍留档在 `bench_101_baseline.json` / `bench_101_gatefix.json` 供历史对照，但**不能再作为当前代码的可重放基线**。

**冒烟验证**（`_smoke_legacy.json`，16 条：`C1,C10..C19,C43,1,MoO3-OER-0.8V,2EMC1-1_0005mA`）：chosen 与 rwp 与 `bench_101_baseline.json` **16/16 逐条一致**，确认自包含加载器与旧数据加载口径等价。

---

## 3. 模型池说明：区分「代码改动」与「扩池」

- `--pool legacy`（30）= 旧 `1a6fc0b` 的 `FAMILY_MODELS['ALL']`：V-K1..K4 ZARC × W/Ws/Wo 共 16 + V-K1/V-K2-RC 2 + T16/T17/T18 + N-nested1-W/Ws/Wo + N-nested2-Qb/R + T15_bmdrt_adr + P-3branch/P-ads/P-4branch。
- `--pool all`（75）= 当前生产 `FAMILY_MODELS['ALL']`，比 legacy 多 **45 个模型**：**X 家族 36**（`X-PALL/QSER/RSER` × K1..K4 × W/Ws/Wo）+ **P 家族 9**（`P-arcRL`、`P-3arcRL`、`P-RW`、`P-arcRL1`、`P-2arc-LR`、`P-arcRL-mix`、`P-2arc-Win`、`P-par2-W`、`P-arcLpar`）。
- 两池均调用 `FE.fit_spectrum(f, zre, zim, models=POOL, n_starts=None, auto=True, auto_L=False)`，与旧 `bench_101_full.run_spectrum` 完全同参，避免路由层介入。

---

## 4. 统计对比（统一在 92 条公共子集上重算）

### 4.1 总览（均值 rwp 仅计非空值；分母标注为 `非空/92`）

| 口径 | chosen==base | chosen==gf | rwp 差 base | rwp 差 gf | early_stop | state {A,B,C} | `sum_dt` | mean dt | `n_cand` | `nan_bic` | `n_unc` | mean rwp | chosen=None |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `baseline`（92 子集） | — | — | — | — | 66 | 无 state 字段 | 2615.7 | 28.4 | 2431 | 1061 | 15 | 3.014 (89/92) | 3 |
| `gatefix`（92 子集） | — | — | — | — | 65 | 无 state 字段 | 2715.3 | 29.5 | 2431 | 1062 | 15 | 3.672 (91/92) | 1 |
| **`legacy30`**（同 30 池） | **74** | **86** | 17 | 6 | 66 | {10, 71, 11} | 6017.7 | 65.4 | 2109 | 652 | 15 | 3.674 (91/92) | 1 |
| **`all75`**（生产 75 池） | **52** | **62** | 39 | 29 | 71 | {12, 66, 14} | 15532.6 | 168.8 | 4861 | 2040 | 22 | 3.526 (92/92) | 0 |

中位 / 最大耗时：`legacy30` 62.0 s / 131.0 s（C46）；`all75` 172.6 s / 344.5 s（C46）；旧 `baseline` 92 子集 25.3 s / 61.6 s（C58）。

`adopt` 非空：`legacy30` 10 条、`all75` 14 条（全部 `ok=False`）；旧 `baseline` / `gatefix` 92 子集各 10 条。

### 4.2 分语料拆解

| 语料 | 口径 | chosen==base / ==gf | rwp 差 base / gf | early | state | mean dt | mean rwp |
|---|---|---|---|---|---|---|---|
| C1-42（42） | legacy30 | 38 / 38 | 4 / 4 | 32 | B36 A6 | 62.0 | 0.856 |
| | all75 | 27 / 27 | 15 / 14 | 35 | B39 A3 | 157.8 | 0.856 |
| C43-68（26） | legacy30 | 17 / 26 | 8 / 0 | 24 | B24 A2 | 87.6 | 0.663 |
| | all75 | 17 / 26 | 8 / 0 | 24 | B24 A2 | 213.2 | 0.663 |
| real24（24） | legacy30 | 19 / 22 | 5 / 2 | 10 | B11 C11 A2 | 47.4 | 12.225 (23/24) |
| | all75 | 8 / 9 | 16 / 15 | 12 | B3 C14 A7 | 140.1 | 11.299 |

两池在 C43-68 上逐条完全一致（chosen、rwp、early、state 全同），差异集中在 C1-42 与 real24；说明 RC/ZARC 专项谱的判决完全稳定。

### 4.3 差异明细

**`legacy30` vs `baseline` chosen 变化 18 条**（其中 12 条与 `gatefix` 一致，即旧 `1a6fc0b` → `f7893bb` 的门禁修复已覆盖；另 6 条相对 `gatefix` 仍不同）：

| tag | `baseline` | `gatefix` | `legacy30` | rwp（base → legacy） |
|---|---|---|---|---|
| C22 | N-nested2-R 1.448 | V-K2-ZARC-W 1.440 | V-K1-ZARC-Ws 1.483 | 1.448 → 1.483 |
| C23 | V-K1-ZARC 1.404 | V-K1-ZARC 1.404 | V-K1-ZARC-Ws **1.301** | 1.404 → 1.301 |
| C24 | N-nested2-R 1.484 | V-K2-ZARC 1.483 | V-K1-ZARC-Ws 1.517 | 1.484 → 1.517 |
| C33 | P-3branch 0.370 | P-3branch 0.370 | V-K2-ZARC-Ws **0.360** | 0.370 → 0.360 |
| MoO3-环氧化-0.8V | V-K1-ZARC-W 2.120 | V-K2-ZARC-W 1.718 | V-K1-ZARC-Ws **1.707** | 2.120 → 1.707 |
| MoO3-环氧化-1V | V-K1-ZARC 4.354 | P-3branch **2.981** | V-K1-ZARC-Ws 3.207 | 4.354 → 3.207 |

其余 12 条（均与 `gatefix` 一致，主要来自门禁修复与新增 `-Ws` 候选）：`C53, C54, C55, C56, C59, C60, C61, C62, C66`、`2EMC1-1_0350mA`、`2EMC1-1_0670mA`、`2EMC1-1_0750mA`（后两条旧 `baseline` 为 `chosen=None`，如今分别得到 V-K1-ZARC 30.568 C / N-nested1-W 33.257 C；`2EMC1-1_0005mA_clean` 仍为 None）。

**`all75` vs `legacy30` chosen 变化 28 条**：
- **17 条由 X 家族模型被选直接引起**：`C16, C17, C18, C19, C21, C22, C24, C25, C28, C30, C31, C32, C33, C36, MoO3-OER-1.2V, MoO3-环氧化-1.2V, MoO3-环氧化-1V`。X 模型被选分布：`X-RSER-K1-ZARC-Ws` 9、`X-RSER-K2-ZARC-W` 4、`X-QSER-K2-ZARC-Ws` 2、`X-PALL-K2-ZARC-W` 1、`X-PALL-K2-ZARC-Wo` 1。
- **11 条非 X 差异**（P 家族 9 个新模型加入 / 多起点相互作用）：`2EMC1-1_0005mA`、`2EMC1-1_0005mA_clean`（旧 None → `P-RW` 30.105 C）、`2EMC1-1_0050mA`、`2EMC1-1_0500mA`、`2EMC1-1_0670mA`、`2EMC1-1_0750mA`（后两条 → `P-4branch` 18.695 / 19.723 C）、`MoO3-OER-0.8V / 0.9V / 1.0V / 1.1V`、`MoO3-环氧化-0.7V`。

**Rwp 改善 / 退化 >5%**（相对旧 `baseline`，92 条公共子集）：
- `all75` 改善 16 条：`C23, C54, C55, C56, C60, C61, C62, MoO3-OER-0.8/0.9/1.0/1.2V, MoO3-环氧化-0.7/0.8/1.2V, 2EMC1-1_0050mA`；退化 2 条：**`2EMC1-1_0500mA` 19.968 → 29.248（1.465×，C 态）**、`2EMC1-1_0350mA` 23.042 → 27.719（1.203×，C 态）。
- `legacy30` 改善 9 条（`C23, C54, C55, C56, C60, C61, C62, MoO3-环氧化-0.8V, MoO3-环氧化-1V`）；退化 1 条（`2EMC1-1_0350mA` 1.203×，C 态）。
- `all75` vs `gatefix`：改善 10 条、退化 1 条（仅 `2EMC1-1_0500mA` 1.465×）。
- 两条退化谱均为真实谱 C 态（全部候选被硬门剔除后的最优可采纳外值，或无可采纳），池扩大后 BIC 更优候选通过了硬门/筛选，导致按当前判决口径的 rwp 数值上升；作为已知边界登记，未改 `fit_decide`。

---

## 5. RC/ZARC 专项复检（`all75`，26 条 C43–C68）

| n 真值 | 谱数 | chosen 分布 | 参数贴界 | 说明 |
|---|---|---|---|---|
| 0.94 | 2 | V-K1-ZARC 2 | 0 | 拟合 n 0.9396 / 0.9437，rwp 0.273 / 1.030 |
| 0.95 | 5 | V-K1-ZARC 3、V-K2-ZARC-RC 1、V-K2-ZARC-W 1 | 0 | n 误差 <0.002 |
| 0.96 | 2 | V-K1-ZARC 2 | 0 | n 0.9604 / 0.9590 |
| 0.97 | 3 | V-K1-ZARC 3 | 2 | C49/C50 n1≈0.971 |
| 0.98 | 7 | V-K1-ZARC 4、V-K2-ZARC 2、V-K1-ZARC-W 1 | 7 | 全部 n 贴 0.9788–0.9812，均未触发硬门 |
| **0.99** | 4 | **V-K1-ZARC 3、V-K2-ZARC 1** | 4 | **旧报告称「失败」，现由 ZARC 正确拟合**（n 0.9869–0.9914，rwp 0.307–0.887） |
| 1.00 | 3 | V-K1-RC 3 | 0 | `fitted_n=[]`（RC 无 n 参数），正确降维 |

- 参数贴界 `boundary_cases` **13 条**：C49–C56、C60–C63、C66（全部 n≥0.97；C60 另有 n2=1.0000）。
- 未收敛 `non_converged` **9 条**：C43, C50, C51, C55(n_unc=2), C57, C59, C61, C66, C67。
- `high_n_fitted`（n≥0.97）14 个参数值；`legacy30` 的 RC/ZARC 结论与 `all75` 完全一致（不同池均不改变这 26 条判决）。

---

## 6. 复现命令

```bash
cd "D:/bmdrt_fit/LS拟合绿色版"
# 全池 75（生产口径，约 43 分钟，6 workers）
python research/tools/bench_101_refresh.py --pool all --workers 6 --out research/reports/bench_101_refresh.json
# 旧池 30（隔离代码改动，约 17 分钟，6 workers）
python research/tools/bench_101_refresh.py --pool legacy --workers 6 --out research/reports/bench_101_refresh_legacy30.json
# 冒烟 16 条（约 3.5 分钟，5 workers；与旧 baseline 逐条对照）
python research/tools/bench_101_refresh.py --only C1,C10,C11,C12,C13,C14,C15,C16,C17,C18,C19,C43,1,MoO3-OER-0.8V,2EMC1-1_0005mA --pool legacy --workers 5 --out research/reports/_smoke_legacy.json
```

加载器数据源（均入库）：`research/reports/bench_cases_1_42.csv`、`bench_cases_43_66_rc_zarc.csv`、`bench_cases_real24.json`；后者由 `research/tools/extract_bench_real24.py` 从 2026-12-15 工作区快照提取，与旧基线逐条数值吻合。脚本支持 `.partial.json` 断点续跑，且强制每个 worker 单线程 BLAS（避免 OpenBLAS 超线程导致 `BrokenProcessPool`）。

**耗时口径声明**：`sum_dt` 是各条拟合耗时之和（串行累计，可用于同机同池版本对比），`wall_s` 是 6 进程墙钟；旧 `total_time` 是旧机器旧时段的墙钟/累计，**不可与新 `sum_dt` 或 `wall_s` 直接横向比较**。本报告中「全池 vs 旧池」的耗时比（15532.6 / 6017.7 ≈ 2.58×）来自同日同机两次运行，可由 `n_cand` 4861 / 2109 ≈ 2.30× 解释。

---

## 7. 文件清单

| 文件 | 说明 |
|---|---|
| `research/tools/bench_101_refresh.py` | 自包含刷新脚本（42/26/24 加载 + 双池 + 断点续跑 + RC/ZARC 分析） |
| `research/tools/extract_bench_real24.py` | 从历史快照抽取 24 条真实谱 |
| `research/reports/bench_cases_1_42.csv` / `bench_cases_43_66_rc_zarc.csv` / `bench_cases_real24.json` | 92 条可重放数据 |
| `research/reports/bench_101_refresh.json` / `bench_101_refresh_legacy30.json` | 两套刷新结果 |
| `research/reports/bench_101_baseline.json` / `bench_101_gatefix.json` | 旧 101 条基线留档（只读历史对照） |
| `research/reports/bench_101_baseline_report.md` | 旧报告（2026-12-12） |
| `research/reports/bench_101_refresh_report.md` | 本报告 |
