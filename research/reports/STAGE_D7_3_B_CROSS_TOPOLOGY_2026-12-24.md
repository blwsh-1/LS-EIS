# 阶段 B 报告：D7.3 跨拓扑验证方法完善（A/B/C 分组、重拟合 bootstrap B=300）

日期：2026-12-24  
分支：`d7-v2-shadow`（仅本地提交，不推送、不启用生产、不改 1.8 数值、不改 `adopt_gate`、不动 `chosen`）  
前置提交：D7.3 首批 `514034f`、阶段 A `35f3943` 与 `0f07efc`  
前置结论边界：阶段 A 已保证 `chosen` 恒为原始 AUTO chosen，D7.3 即使给出 verdict 也只影响 `preferred_simpler_model`，且不能提升 `reported_state` 到 A。**阶段 C（独立合成集验收）按拍板要求本轮未做**，须等本报告结果与算法细节冻结后再做。

---

## 1. 本阶段实现口径（与 reviewer 拍板逐条对应）

脚本：`research/tools/staged_d7_3_b_crosstopo.py`  
数据：`research/synth_bank/staged_d7_3_b.json`、`staged_d7_3_b_summary.json`、折点估计缓存 `staged_d7_3_b_foldcache.json`（汇总脚本 `staged_d7_3_b_report.py`；C 组补算脚本 `staged_d7_3_b_supplement_c.py`）。

### 1.1 验证几何与拟合

- 频率划分：对数频率两端各留 **guard band 0.3 dec**（永久留在训练集），内部区间切 **K=4 连续块折**（4 折全部为内部插值折，不混端折外推）。
- embargo：主配置 **4 点/侧**；敏感性 **8 点/侧**（`sens_emb8`）与 **0 点/侧**（`sens_emb0`）。embargo 只在内部验证区索引范围内生效，绝不向两端删掉 guard 锚点（修过早期版本向端点延伸误删锚点的问题）。
- 权重：训练权重 `wt = 1/max(|Z_train|, floor_train)`（冻结原训练 |Z| 权重，不用 bootstrap 数据重算权重）；测试点误差用测试点自身 |Z| 归一化。
- 折拟合（纯训练集两阶段，`fit_core.fit_one` 关闭早停 `EARLY_MIN_STARTS=9999`）：
  1. 粗搜索 16 起点；
  2. 按粗搜索 cost 排序、变换参数空间 RMS 距离 >0.5 选最多 5 个盆地代表，外加 3 个随机起点精修（严收敛）；
  3. 盆地计数（cost ≤ 最优×1.02 且距离 >0.5）>3 时，追加 15 随机 + 最优起点共 16 起点再精修；
  4. `optimization_unstable = True` 当最终近优盆地数 >3 或追加起点后无重复盆地复现（近优起点 <2）。
  每折记录 `n_starts_coarse/refined/total/extra`、盆地数、最优/次优盆地目标值、训练最大相邻频点间隔 `max_train_gap_dec`、测试 wrms 等完整审计字段。
- `fold_non_discriminative` 操作定义：两模型在该折训练集加权 RSS 相对差 `<0.5%`（`|rssL-rssN|/max(rssL,rssN) < 0.005`）。

### 1.2 三组对手（分别报告）

- **A 组**：严格去 L 对应模型（`paired_nonL_counterpart`：仅 `model` 以 `-L` 结尾且去尾后仍在模型库时非空）。**首批 6 条谱的 L 模型全部是 P 族**（P 族插 L 不是单纯尾部 `-L`），因此 6 条的 A 组全部为空，统一记 `a_group_note='no_strict_paired_nonL_model'`。
- **B 组**：**单个最强可采纳非 L**（`admissible` 中按全谱 `rwp_w` 最小者）。主裁决与 bootstrap 只针对 B 组这 1 个对手。
- **C 组**：被硬门排除的强竞争模型（最多 1 个），**只做诊断 CV，不进 verdict、不做重拟合 bootstrap**。若 C 在 CV 赢 L，不取消其硬门、不作为反对 L 的依据。

### 1.3 Bootstrap（主分析 `training_perturbation_ci`）

按 reviewer 拍板的“共同数据生成机制、同一份 bootstrap 数据配对拟合两模型”：

1. 固定每折测试块 `te` 不变。每折预设共同参考模型 `ref_m` = **两模型中原始训练加权 RSS 更小者**。
2. 参考训练残差 `r_resid = z_tr − zref_tr`（**观测−模型**），去复均值后按块长 `b` 做循环块重采样（wrap `% ntr`），加到参考预测上：`z_boot = zref_tr + r_boot`（数学期望 `E[z_boot] = zref_tr`，无系统偏移）。**同一份 `z_boot`** 分别拟合 L 与非 L 两模型。
3. Bootstrap 重拟合用局部最小二乘（变换参数空间、`x_scale='jac'`），**3 个起点**：起点 1 = 该折原训练点估计 `p0`；起点 2/3 = 变换坐标加减固定步长（log 参数 ±0.15，线性参数 ±5% 参数域宽），取收敛解中 cost 最小者。`max_nfev = min(200, max(80, 25*nparam))`，收敛容差 1e-6。
4. 区间与稳健性：两模型都必须收敛（`least_squares` status ≠ 0），否则该 replicate 计入失败并整对剔除（保持配对完整性）。对每个 replicate 先在各可靠折求 `mean_se_L − mean_se_N` 的跨折平均，再在 `B` 个 replicate 上求区间。
   - `reliable_pooled_ci`：均值分位 95% 区间（2.5%–97.5%）。
   - `median_ci`：跨 replicate **中位数**的 95% bootstrap 区间（对 pooled 再重抽样 2000 次，非同一组 2.5/97.5 分位数）。
   - 重尾判定：`heavy_tail = max(q99−q50, q50−q01) > 8×IQR`（双侧）。若 `heavy_tail=True`，要求均值区间与中位数区间**同号且排除 0** 才认定 bootstrap 方向，否则 `boot_dir='uncertain'`。
   - 参考模型训练 wrms >5% 记 `bootstrap_reference_unreliable=True`，该折不进 pooled；可靠折为 0 或 pooled 有效 replicate <20 则区间置 `None`、`boot_dir='inconclusive'`。
5. 预算与块长：首轮 **B=300**；主块长 **b=4**，并列报告 **b=2、8** 块长敏感性（不改主 b=4 verdict）。
6. 辅助区间 `oof_paired_block_bootstrap_ci`：不重新拟合，直接对固定折模型的 OOF `mean_se` 差做块 bootstrap（b=2/4/8，B=2000），只作辅助参考。

> **过程透明说明（残差符号修正）**：第一次正式跑在核对结果时发现残差符号写反（用了 `zref_tr − z_tr` 又做加法，等价于生成均值变成 `2*zref_tr − z_tr`，把模型失配往反方向叠了两次），导致 bootstrap 中位数被系统性推向非 L。修正为 `z_tr − zref_tr` 去均值后完整重跑（B=300），并验证：两次独立运行的全部 CV 折拟合与汇总**0 差异**（折缓存文件已保留），`E[z_boot]` 数值期望验证为参考模型预测值。本报告所有最终数字均来自修正后的正式运行（wall 1806.0 s，含 6 谱 AUTO_REAL 准备、204 个折拟合任务、72 个 bootstrap 分块任务，全部完成无异常）。

### 1.4 Verdict 到 `preferred_simpler_model` 的映射

| 主判定 `result` | `preferred_category`（传给 `preferred_simpler_decision`） | `preferred_simpler_model` 规则 |
|---|---|---|
| `cv_dir=L` 且 `boot_dir=L` | `L_consistent` | `None`（阻止简约推荐） |
| `cv_dir=nonL` 且 `boot_dir=nonL` | `nonL_consistent` | 最佳可采纳非 L |
| `cv_dir=L` 且 `boot_dir∈{uncertain, inconclusive}` | `L_cv_only` | 按拍板表填最佳非 L（**注：此映射在 2026-12-24 reviewer 复审后已改为 `None`，见 §5.2 末尾更新；本表保留当时原始运行记录**） |
| 失败/不稳定折过半 | `optimization_unstable` | `None` |
| 其余（CV 分歧、CV 与 bootstrap 冲突、bootstrap 不定且 CV 非纯 L 等） | `inconclusive` | `None` |

同时要求 `structure_unverified_L=True`（chosen 含 L 且无感抗证据）才允许 `preferred_simpler_model` 非空；否则恒 `None`。

---

## 2. 目标谱与对手分组（AUTO_REAL 全谱无早停参考）

| 语料/标签 | 原始 chosen（状态） | 参与比较的 L 模型 | 全谱 rwp_w L（%） | A 组 | B 组（最强可采纳非 L） | B 全谱 rwp_w（%） | ratio_raw | cons_pref |
|---|---|---|---:|---|---|---:|---:|---|
| synth / S069_arcRL_v8 | P-arcRL（A） | P-arcRL | 1.2157 | 空 | P-2arc-Win | 2.0853 | 1.715 | True |
| synth / S073_arc3RL_v2 | P-3arcRL（A） | P-3arcRL | 0.4280 | 空 | V-K3-ZARC | 0.6488 | 1.516 | True |
| synth / S076_arc3RL_v5 | P-3arcRL（A） | P-3arcRL | 0.4655 | 空 | V-K3-ZARC | 0.6263 | 1.345 | True |
| real / MoO3-OER-0.8V | P-arcRL-mix（A） | P-arcRL-mix | 1.0180 | 空 | N-nested2-R | 1.6402 | 1.611 | True |
| real / MoO3-OER-0.9V | P-2arc-LR（C） | P-2arc-LR | 1.2007 | 空 | N-nested2-R | 1.9806 | 1.649 | True |
| real / MoO3-环氧化-0.7V | **T15_bmdrt_adr（C，非 L）** | P-3arcRL（被排除最优 L） | 2.1435 | 空 | N-nested1-Ws | 5.0996 | 无（chosen 非 L） | False |

注意三点上下文：
- S069 的 B 组是 `P-2arc-Win`（全谱 2.085%，可采纳非 L 第 1），不是首批手动对比的 `N-nested2-R`（全谱 2.116%，可采纳非 L 第 3）；两者很接近但模型不同，解释跨批次差异时不能混同。
- OER-0.9 上全谱拟合更好的非 L `V-K3-ZARC`（1.0078%）、`P-2arc-Win`（1.0678%）、`V-K2-ZARC`（1.3122%）**都被硬门排除**，所以 B 组落到 `N-nested2-R`（1.9806%）。
- 环氧化-0.7 的原始 chosen 本来就是非 L 的 `T15_bmdrt_adr`，因此 B 组比较的是“被排除 L `P-3arcRL` vs 最强可采纳非 L `N-nested1-Ws`”，且对 `preferred_simpler_model` 无作用（`not_structure_unverified_L`）。

---

## 3. 主结果（main：guard 0.3 dec、K=4、embargo 4 点/侧、bootstrap b=4、B=300）

所有 6 对的 bootstrap 参考模型训练 wrms 在 **0.389%–2.340%** 之间（全部 ≤5%），故 `n_reliable_folds=4/4`，无参考退化导致的不可靠剔除。

| 目标谱 | L vs B 对手 | 主 CV 逐折 wrms L / 非L（%）与胜者 | 有效 CV 胜方分布（剔除折原因） | 汇总 OOF wrms L / 非L（%） | bootstrap 均值 95% CI（`mean_se` 差） | 中位数 95% CI `median_ci` | heavy_tail / `prob_L_better` | 主 verdict / `preferred_category` |
|---|---|---|---|---|---|---|---|---|
| S069_arcRL_v8 | P-arcRL vs P-2arc-Win | 1.24/1.20(N)、2.44/6.73(L)、10.63/16.88(L)、4.96/6.37(L) | mixed：L 3、非L 1（无剔除折） | 6.10 / 9.72 | [−0.00513, **+1.11706**] | [+0.00723, +0.02483] | True / 0.253 | `conflict_cv_mixed_boot_uncertain` → **inconclusive** |
| S073_arc3RL_v2 | P-3arcRL vs V-K3-ZARC | 1.28/1.59(L)、3.32/2.11(N)、3.70/3.43(折2双方 unstable 剔除)、2.03/2.19(L) | mixed：L 2、非L 1（剔 1 个 unstable 折） | 2.74 / 2.40 | [−0.00079, **+0.01262**] | [+0.000068, +0.000143] | True / 0.380 | `conflict_cv_mixed_boot_uncertain` → **inconclusive** |
| S076_arc3RL_v5 | P-3arcRL vs V-K3-ZARC | 0.55/0.72(L)、1.02/1.71(L)、1.48/1.87(L)、1.69/2.60(L) | **L 4/4 全胜**（无剔除折） | 1.26 / 1.85 | [−0.00039, **+0.00744**] | [+0.000169, +0.000334] | True / 0.217 | **L_cv_only** → `L_cv_only` |
| MoO3-OER-0.8V | P-arcRL-mix vs N-nested2-R | 2.22/2.07(N)、2.78/2.59(N)、2.73/3.31(L)、3.99/5.47(L) | mixed：L 2、非L 2（无剔除折） | 3.01 / 3.62 | [−0.16257, **+0.18583**] | [−0.00127, +0.00504] | True / 0.480 | `conflict_cv_mixed_boot_uncertain` → **inconclusive** |
| MoO3-OER-0.9V | P-2arc-LR vs N-nested2-R | 2.46/2.87(L)、**8.47/4.81(N)**、5.19/6.32(L)、3.46/6.00(L) | mixed：L 3、非L 1（无剔除折） | 5.33 / 5.16 | [−0.02336, **+0.03541**] | [+0.00231, +0.00479] | False / 0.350 | `conflict_cv_mixed_boot_uncertain` → **inconclusive** |
| MoO3-环氧化-0.7V | P-3arcRL vs N-nested1-Ws | 5.16/4.70(N，折0 unstable 剔除)、4.13/10.27(L)、2.12/7.47(L)、4.07/7.04(L) | `optimization_unstable`（非 L 3/4 折 unstable，仅 1 个有效折；CV 有效折胜方 L） | 4.05 / 7.58 | [−0.16128, **+158.263**] | [+0.00798, +0.01731] | True / 0.300 | **optimization_unstable** → `optimization_unstable` |

**一句话总览**：主配置下 **0/6 `L_consistent`、0/6 `nonL_consistent`**；4 条映射为 `inconclusive`（`preferred_simpler_model=None`），1 条（S076）为 `L_cv_only`（映射出 `preferred_simpler_model='V-K3-ZARC'`），1 条（环氧化-0.7）为 `optimization_unstable`（且因 chosen 本身非 L 本就不作用）。

---

## 4. 验证几何敏感性：embargo 0 / 4 / 8 改变了 CV 结论

训练最大相邻频点间隔（`max_train_gap_dec`，即留出折两侧的**训练空洞宽度**）与 CV 结果强烈耦合。在 61 点等间隔网格上，点间隔约 0.13–0.2 dec；测试块本身宽 1–1.5 dec，再叠加两侧 embargo 后形成很大的训练空洞：

| 目标谱 / 对手 | emb=0：训练最大空洞 dec（范围）/ 汇总 wrms L / N（%）/ 有效 CV 胜者 | emb=4（主）：空洞 dec / wrms L / N（%）/ 胜者 | emb=8：空洞 dec / wrms L / N（%）/ 胜者 |
|---|---|---|---|
| S069 vs P-2arc-Win | 1.125–1.25 / **1.74 vs 4.73** / **L（4/4 全胜）** | 1.75–2.25 / 6.10 vs 9.72 / mixed（3L1N） | 2.25–3.25 / **14.97 vs 9.93** / mixed（剔 1 个 nd 折后 2L1N，L 折2 误差飙到 28.9%） |
| S073 vs V-K3-ZARC | 1.63–1.75 / **0.99 vs 1.77** / mixed（3L1N，fold0 1.37 vs 1.35 近打平） | 2.22–2.68 / 2.74 vs 2.40 / mixed（2L1N，剔折2 unstable） | 2.68–3.62 / 4.89 vs 4.63 / L（有效 2 折均 L；折2、折3 因 unstable 剔除） |
| S076 vs V-K3-ZARC | 1.40–1.50 / **0.95 vs 1.29** / mixed（3L1N，fold3 1.64 vs 1.49 输 N） | 1.90–2.30 / **1.26 vs 1.85** / **L（4/4 全胜）** | 2.30–3.10 / 3.04 vs 4.27 / mixed（2L2N） |
| OER-0.8 vs N-nested2-R | 1.40–1.50 / **2.01 vs 2.58** / mixed（3L1N） | 1.90–2.20 / 3.01 vs 3.62 / mixed（2L2N） | 2.30–3.00 / **2.92 vs 4.70** / **L（4/4 全胜）** |
| OER-0.9 vs N-nested2-R | 1.40–1.50 / **2.37 vs 3.83** / mixed（3L1N，fold1 仍输 3.51 vs 3.23） | 1.90–2.20 / 5.33 vs 5.16 / mixed（3L1N） | 2.30–3.00 / 9.65 vs 7.46 / mixed（2L2N） |
| 环氧化-0.7 vs N-nested1-Ws | 1.40–1.50 / 2.93 vs 6.11 / N 在 3/4 折 unstable（剔除后有效折 L） | 1.90–2.20 / 4.05 vs 7.58 / `optimization_unstable` | 2.30–3.00 / 4.34 vs 10.81 / `optimization_unstable` |

核心结论：**“embargo 4 点/侧”在稀疏频点谱上切出的训练空洞达 1.75–2.7 dec（embargo 8 达 2.25–3.62 dec）**，此时内部折不再是“插值预测相邻频段”的温和测试，而是要求电路跨 2–3 个数量级无锚点空洞做形状外推。这带来两个后果：
1. CV 误差大幅膨胀（S069 汇总从 emb0 的 1.74% 涨到 emb4 的 6.10%、emb8 的 14.97%），且折胜负随空洞位置翻转；
2. Bootstrap 训练扰动下，模型跨过空洞的预测极不稳定，产生**极重的右尾**（下节），使均值分位区间全部跨 0。

因此当前 `embargo=4` 主配置下的 `inconclusive` **不能解读为“L 与强非 L 同等预测”**，其中相当一部分是“跨 2 dec 空洞外推 + 局部重拟合预算”的几何产物。这个几何敏感性必须在阶段 C 冻结前解决。

---

## 5. 关键谱分析与 bootstrap 诊断

### 5.1 OER-0.9：首批 `L_consistent` 在更强优化器与主几何下不再成立

- 首批 D7.3（冷启动 8 起点 `fit_one`、K=5 含端折、OOF block bootstrap）对 `N-nested2-R` 给出 `L_consistent`（五折全胜、bootstrap CI 不跨 0）。
- 阶段 B 主配置：L 只赢 3/4 有效折（fold1 L 8.47% 输给 N 4.81%，fold1 训练空洞 2.2 dec）；embargo 0 时 L 仍只在 fold1 输给 N（3.51% vs 3.23%，3/4 胜）；bootstrap b=2/4/8 的均值区间全部跨 0，`prob_L_better` 0.307–0.35，中位数区间稳定偏非 L（b=4 `median_ci` [0.00231, 0.00479]，量级很小但符号一致）。
- 优化审计显示阶段 B 的 `N-nested2-R` 在 4 个主折里 `basin_count` 全为 1、全部收敛稳定；L（`P-2arc-LR`）盆地数 1–3。也就是说，**当非 L 对手被充分优化后，OER-0.9 的 L 对 `N-nested2-R` 的预测优势并不稳健地覆盖所有频段**。首批的“5/5 全胜”部分来自对 N 的冷启动优化不充分或划分差异。这从实证上再次支持阶段 A 的“不能凭 1.8 自动回退 chosen”——但也不能反过来宣称 OER-0.9 的 L 已被跨拓扑证实。

### 5.2 S076：暴露了 `L_cv_only → best_nonL` 映射的政策张力（需 reviewer 拍板）

- 主 CV 中 `P-3arcRL` **4/4 全胜** `V-K3-ZARC`（每折领先约 20–45%），辅助 OOF block bootstrap 三种块长区间全为负（如 b=4 `[-0.00026, -0.000126]`，`prob_L_better=1.0`），明确指向 L 的 OOF 误差更小。
- 但重拟合 bootstrap 的均值区间跨 0（`[−0.00039, +0.00744]`），且是 `heavy_tail=True`，所以 `boot_dir='uncertain'`，按表判为 `L_cv_only`。
- 严格按 reviewer 规则表执行 `L_cv_only → 填最佳非 L` 后，得到：
  - `chosen` 不变（仍为 `P-3arcRL`）、`reported_state` 不变（仍为 A→B 封顶后的 B）；
  - **`preferred_simpler_model` 变为 `V-K3-ZARC`**（一个主 CV 4 折全输给 L 的非 L 模型）；
  - 接入前（未给 verdict）`preferred_simpler_model=None`（`policy_fallback=True`）。
- 这是唯一一条因 D7.3 verdict 而令 `preferred_simpler_model` 非空的谱，但它恰恰是在 L 的 CV 表现最强、仅因 bootstrap 重尾未确认的情况下出现的。**把“CV 全赢 L 但 bootstrap 不确定”的 `L_cv_only` 直接翻译成“推荐展示非 L”，逻辑上容易误导读者。** 建议 reviewer 在阶段 C 冻结前确认是否改为：`L_cv_only` 时 `preferred_simpler_model=None`、只保留 `available_simpler_alternative` 作纯政策展示；或者重新定义 `L_cv_only` 的含义。

### 5.3 为什么训练扰动 bootstrap 普遍重尾且中位数略偏非 L？

数据事实（b=4，B=300，有效 replicate 每折 280–300）：
- 所有 18 个 pair×块长组合（6 对 × b∈{2,4,8}）的均值分位区间 `boot_dir` **全部为 `uncertain`**。
- 各折 pooled 重尾极明显：例如环氧化 fold 2 的 `ci_hi` 达 **497.3**（`mean_se` 差，换算成 RMS 量级是上千% 测试误差），q99 达 259.1；S069 fold 2 `ci_hi` 4.47；OER-0.8 fold 3 `ci=[-0.43, +0.73]`。而这些折的原始点估计测试 wrms 只有 1–8%。
- 失败 replicate 很少：除环氧化 fold 3 有 20 次 L 局部 LS 不收敛（`n_boot_fail_L=20, ok=280`）、OER-0.8 fold 2 有 2 次 L 不收敛外，其余 4 对×折的失败数均为 0。说明绝大多数 replicate **“数值收敛了”但测试误差巨大**。

机制解释（基于代码参数与数据的推断，非额外实测）：
1. 训练集存在 1.75–2.7 dec 的空洞，测试块就在空洞里。局部 LS 从点估计附近出发，在扰动数据上沿平缓方向（例如 CPE/R 耦合或 R1/R2 弧分配）漂移到另一个窄区域，训练 RSS 差不多（所以 `status≠0` 判收敛），但空洞内的曲线形状完全失控，产生罕见但幅值极大的测试误差（重尾）。
2. `median_ci` 偏正（略偏非 L）且 `prob_L_better` 在 0.2–0.48：典型 replicate 中两模型中位数差很小（`mean_se` 差多在 0.0001–0.02 量级），方向略偏非 L，与 CV 折胜者并不总是一致。
3. **重拟合预算偏差风险（需向 reviewer 坦白的局限）**：bootstrap 重拟合只用了 3 个起点的局部 LS（`max_nfev ≤ 200`/起点），而折点估计本身用的是 16→最多 32+ 起点的全局盆地搜索。如果局部 LS 在扰动数据上没有回到全局最优盆地，那么“bootstrap 里的模型表现”混入了**重拟合不充分误差**，而不纯是拓扑泛化能力差异。本轮输出只记录了测试误差与是否收敛，**没有记录每次 bootstrap 重拟合的训练 RSS 相对原始点估计训练 RSS 的比值**，因此目前无法把“局部没拟合到位”与“模型真不稳”定量分开。建议下一轮（冻结前 B=1000）必加 `rss_boot_refit / rss_point_est_on_boot` 审计，并据此判断局部 LS 预算是否足够。

### 5.4 辅助 OOF block bootstrap（不重拟合，只重采样 OOF 误差）与主分析的差异

| 目标谱（对手） | OOF b=4 区间（`mean_se` 差） | `prob_L_better` | 与主重拟合 bootstrap 对比 |
|---|---|---|---|
| S069 | [−0.01055, −0.00206] | 1.000 | OOF 明确偏 L；主重拟合重尾跨 0 |
| S073 | [+0.000031, +0.000335] | 0.005 | OOF 轻微偏非 L（fold1 N 优势抵消小折 L 胜）；主跨 0 |
| S076 | [−0.00026, −0.000126] | 1.000 | OOF 明确偏 L；主重拟合重尾跨 0 |
| OER-0.8 | [−0.000754, −0.000123] | 0.998 | OOF 偏 L；主跨 0 |
| OER-0.9 | [−0.001195, +0.001633] | 0.396 | 两者均不支持 L 显著占优 |
| 环氧化-0.7 | [−0.005856, −0.002548] | 1.000 | OOF 偏 L（未剔除 N 的 unstable 折的 OOF 拼接）；主裁决因 N 多盆地不稳定而 `optimization_unstable` |

OOF 区间很窄，是因为它固定了已拟合曲线、只重采样误差序列块，**不包含重新优化参数的不确定性**。两者回答的问题不同，报告与 UI 不能把 OOF 区间当作“跨拓扑训练扰动显著性”的证据。

---

> **2026-12-24 reviewer 复审后更新**：reviewer 同意上述政策张力质疑，已拍板将 `L_cv_only` 的 `preferred_simpler_model` 冻结为 **`None`**，最佳非 L 候选只放在 `available_simpler_alternative`，语义改为“CV 结果倾向 L，但尚未获得足够稳健的跨训练扰动证据，因此不推荐替代模型”。代码（`fit_d7_v2.preferred_simpler_decision`）、单测和 `staged_d7_3_b_summary.json` 已按新口径更新；现在 6 条谱接入阶段 B 主 verdict 后 **`preferred_simpler_model` 全部保持 `None`**，`chosen` 与 `available_simpler_alternative` 不变。

## 6. C 组诊断（被硬门排除模型；仅诊断 CV，不进 verdict）

| 目标谱 | C 模型 | 硬门排除原因（全谱） | 全谱 rwp_w C / L（%） | 主 CV 汇总 wrms L / C（%） | C 组诊断 CV 结果（剔折） |
|---|---|---|---|---|---|
| S069 | P-3arcRL | R1 ±258%、R3 ±151%（电阻不可辨识） | 1.177 / 1.216（全谱略好） | 6.095 / 6.911 | mixed（有效 4 折 C 赢 2、L 赢 2：折 0/1 C 小胜 1.21/1.24 与 2.18/2.44，折 2/3 L 胜） |
| S073 | T16_bmdrt_nested2 | CPE 指数贴界 | 0.933 / 0.428 | 2.738 / 3.353 | L（剔 1 unstable 折） |
| S076 | P-arcRL-mix | R2 贴下界（弧退化成短路） | 1.101 / 0.466 | 1.257 / 3.165 | L（无剔除折） |
| OER-0.8 | P-arcRL | CPE n 贴界、Rs ±152%、R1 ±122% | 1.140 / 1.018（全谱略差） | **3.009 / 2.215** | **非 L（C）全胜方向 `nonL`**（0 剔除折） |
| OER-0.9 | P-3arcRL | **Rs 贴下界**（电阻短路抢走 Rs） | **0.356 / 1.201** | **5.333 / 1.440** | **C 4 折全胜**（逐折 0.98/1.92/1.76/0.85 vs L 2.46/8.47/5.19/3.46，0 剔除折） |
| 环氧化-0.7 | P-2arc-Win（补算）* | CPE 指数贴界、R1 ±168%、R2 ±119% | 2.411 / 2.144（L 此处为被排 P-3arcRL） | 4.048 / 4.348 | mixed（折 0/1 因 unstable 剔除；有效折 2 L 胜 2.12/3.07、折 3 C 微胜 4.048/4.068） |

\* 环氧化-0.7 的 C 补算说明：主脚本把 `c_model` 选为被排除总体最优，恰好就是 L 候选 `P-3arcRL` 本身，过滤 `m != m_L` 后 C 为空；为覆盖所有 6 条，用 `staged_d7_3_b_supplement_c.py` 单独补算了最强**被排除非 L** `P-2arc-Win` 的诊断 CV，并合并进 `staged_d7_3_b.json`（已写明 `c_supplement_note` 来源）。

C 组最重要的教训来自 **OER-0.9** 与 **OER-0.8**：被硬门判定为退化/不可辨识的模型（一个 Rs 被短路到贴下界、一个 R1/Rs 标准误超 ±120% 且 CPE 指数贴界）在 CV 里能大幅赢过当前 L chosen。**这说明 CV 预测优势本身识别不了“靠参数退化抢拟合”的模型**；硬门拦截与 CV 跨拓扑比较是互补的两层，不能互相替代。C 组也反向说明：不能因为某条谱上 C 的 CV 好就去推翻 `adopt_gate` 或硬门。

---

## 7. `preferred_simpler_model` 映射与阶段 A 联合展示（不启用生产）

将阶段 B 主 verdict 映射进 `fit_d7_v2.preferred_simpler_decision`（6 条均通过只读脚本演示，未改任何生产输出）：

| 标签 | 接入 D7.3 前（默认 inconclusive） | 接入阶段 B 主 verdict 后 | `chosen`（始终不变） | 说明 |
|---|---|---|---|---|
| S069_arcRL_v8 | None（policy_fallback=True） | **None**（policy_fallback=True，inconclusive） | P-arcRL | cons_pref=True，政策提示仍在 |
| S073_arc3RL_v2 | None（policy_fallback=True） | **None**（policy_fallback=True，inconclusive） | P-3arcRL | 同上 |
| S076_arc3RL_v5 | None（policy_fallback=True） | **`V-K3-ZARC`**（`L_cv_only`，policy_fallback=False） | P-3arcRL | 唯一非空例，政策张力见 §5.2 |
| MoO3-OER-0.8V | None（policy_fallback=True） | **None**（inconclusive） | P-arcRL-mix | chosen 不变 |
| MoO3-OER-0.9V | None（policy_fallback=True） | **None**（inconclusive） | P-2arc-LR | 不再回退到 CV 里预测更好的 N，也不把“非 L 胜”说成确定 |
| MoO3-环氧化-0.7V | None（not_structure_unverified_L） | **None**（not_structure_unverified_L） | T15_bmdrt_adr | chosen 非 L，D7.3 不适用 |

与 D7.3 首批结论对照的意义：首批出现 3 条 `L_consistent`（S073、S076、OER-0.9），若在旧阶段 A 之前的“回退 chosen”框架里用它们去支持或反驳回退都会出问题；现在阶段 A 框架下，`L_consistent` 只负责**阻止简约推荐**（且 6 条里本轮 0 个），不再能误伤 `chosen`。

---

## 8. 复现性、测试与未授权事项

- **CV 确定性复现**：修正 bootstrap 残差前后两次完整独立运行（含独立进程池重新做 204 个两阶段折拟合）的 `wrms_pct` 与 `unstable_folds` 模型汇总差异为 **0**。折缓存 `staged_d7_3_b_foldcache.json` 记录了每个折点估计 `p`、`rss_w`、审计与测试指标。
- **单元测试**：`fit_d7_v2.py` 自阶段 A 最后一次提交 `0f07efc` 后未再改动（阶段 B 只新增 `research/tools/` 下研究脚本与数据），此前 `python tests/run_all.py --api` 为 **112 通过 / 0 失败**。提交前再跑一次 `tests/test_d7_v2.py` 确认。
- **本地提交**：仅本地 commit，不推送远端；`BMDRT_D7_V2` 默认关闭；不改 1.8 数值；不改 `convert.py`（49 条重导未授权）、不刷新 Stage C 快照、不将 `zenodo_16736781` 入标准集。

---

## 9. 冻结阶段 C 前建议提请 reviewer 拍板的 4 个问题

1. **`L_cv_only` 是否还要填非 L？** S076 的 L 在 CV 4/4 全胜、OOF bootstrap 支持 L，仅因训练扰动 bootstrap 重尾被判 `L_cv_only`；按现表会把输掉的 `V-K3-ZARC` 填进 `preferred_simpler_model`。建议改为 `L_cv_only → None`（非 L 替代只放 `available_simpler_alternative`），或明确区分“L CV 赢但 CI 不确定”与“L 无 CV 优势”。
2. **主 embargo 几何是否需要修正？** 对 41/61 点稀疏网格，embargo 4 点/侧造成 1.75–2.7 dec 的训练空洞（embargo 8 达 2.25–3.62 dec），内部折变成跨空洞外推，CV 结论随 emb=0/4/8 反复翻转（如 OER-0.8 在 emb8 下 L 4/4 全胜、emb4 下 2:2、emb0 下 3:1）。建议冻结前评估：以**频率跨度约束**（例如限制每折训练最大空洞 ≤1.2–1.5 dec 或按 dec 而非按点数设 embargo）为主，或把 embargo 0–2 点作为内部插值主配置。不能挑“结果好看”的 embargo，只能按几何先验定。
3. **bootstrap 重拟合质量审计与预算**：先给 `_fit_strict` 增加重拟合后训练 RSS 相对点估计解的比值记录，确认 3 起点局部 LS 没有把参考模型拟合在明显更差的盆地上；再按拍板路线升到 B=1000（冻结前）与 2000+（验收），否则大量 replicate 可能只是优化器噪声。
4. **A 组与对抗非 L 层的覆盖**：首批 6 条的 L 全是 P 族，A 组 0 次实际运行；`N-nested1-Ws` 在环氧化上暴露 19–22 个近优盆地（`optimization_unstable` 频繁触发）。阶段 C 设计独立 family 集时需显式纳入 V-K*-L（有严格 `-L` 去尾对应）与非 L 多层对手，并把 `optimization_unstable` 的触发率作为模型层面属性单独统计。
