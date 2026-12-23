# P9 当前生产配置与阈值表（冻结版，p9_v1 + Stage B + P3）

- 日期：2026-12-23（Stage C 冻结）
- 适用代码：`app/panel/fit_route.py`（`POLICY='p9_v1'`，1242 行）、`app/panel/fit_cache.py`（280 行）、`app/panel/fit_pipeline.py`
- 生产冻结 commit：`e456eb78b0f91872009c3289fee3c5bab87eda52`（Stage C 对 `app/` 与 `tests/` 零改动）
- 用途：**确认当前实际冻结的规则**，避免依据旧版本（fingerprint_v3 / 任务书初稿的 0.60-2.2-0.30-0.25 或 1.25 / 旧批次 13+7）提出修改。
- 唯一真源：`fit_route.py` 顶部常量（下表逐行对应源码行号）。本表与源码不一致时，**以源码为准**。

---

## 1. 开关与版本标识

| 项 | 值 | 位置 / 说明 |
|---|---|---|
| 策略标识 | `POLICY = 'p9_v1'` | `fit_route.py:49`；写入 `route['policy']` |
| 回滚开关 | 环境变量 `BMDRT_ROUTE_P9=0` → 退回 `fingerprint_v3` | `_p9_enabled()`（`fit_route.py:99`）。回滚后：噪声用旧 `d2`、乘子 0.95、无残差否决、不分批（二档整池一次重拟）、不写 `soft`/`search_scope` 等 P9/Stage B/P3 字段 |
| 默认值 | 未设该变量 = 开启 P9 | `os.environ.get('BMDRT_ROUTE_P9','1') != '0'` |
| 缓存版本三元组 | `PREP_VERSION='p9_prep1'` / `MODEL_VERSION='p9_model1'` / `ALGO_VERSION='p9_algo2'` | `fit_cache.py:39-41`。Stage A 升 `p9_algo2`（键加入绝对尺度/模型签名/env 开关）；改口径必须升版本 |
| 缓存容量 | 进程内 LRU 512（`BMDRT_FIT_CACHE_N` 可调） | `fit_cache.py:49`；磁盘缓存默认**关**，设 `BMDRT_FIT_CACHE_DIR` 才启用 |

---

## 2. 调度阈值（全部冻结）

| 常量 | 值 | 源码 | 含义 | 校准依据（140 合成实测） |
|---|---|---|---|---|
| `K_MULT` | **1.40** | `:50` | 扩池乘子：`rwp_w > max(K_MULT·noise, 0.5)` 才扩 | 反事实网格：1.45 起丢 S117 的 1.174→0.846（regret 1.39）；1.25–1.40 保 S119/S121、vfail 0 |
| `VETO_ACF` | **0.65** | `:51` | 复残差实/虚部滞后 1–5 最大 \|自相关\| ≥ 0.65 → 否决 | 联合网格点 `veto_0.65_2.5_0.30_0.28` → esc 72、vfail 0 |
| `VETO_BMR` | **2.5** | `:52` | 三分位带最大相对 RMS / 噪声估计 ≥ 2.5 → 否决 | 同上 |
| `VETO_TREND` | **0.30** | `:53` | 相对残差与 log10 f 的 \|相关\| ≥ 0.30 → 否决 | 同上 |
| `VETO_RUN` | **0.28** | `:54` | 实部相对残差最长同号段占点数比 ≥ 0.28 → 否决 | 同上 |
| `VETO_BMR_FLOOR` | **1.0** | `:55-56` | 幅度地板：`bmr_loc < 1.0` 时残差在噪声底内，**形状指标不否决** | 校准数据里所有真否决命中样本 `bmr_loc` 最小 1.03 |
| `EARLY_STOP_RWP_MULT` | **1.50** | `:57` | 早停门槛：批一 chosen 的 `rwp ≤ max(1.50·noise, 0.5)` | 覆盖 35/72（1.25）→ **51/72（1.50）**；被停样本批二改善全为 0 |
| `EARLY_STOP_GAP` | **0.10** | `:58` | 早停第 4 条：chosen 的 rwp 与批内可采纳最优相对差 ≤10% | 不丢更优解释 |
| 最小阈值地板 | **0.5%** | 多处 `max(·, 0.5)` | 噪声再低也不让阈值低于 0.5% | 与基线一致，未改 |
| `STATE_EQUIV_DBIC` | **6.0** | `fit_decide.py:714` | A/B 分界：与 chosen \|ΔBIC\|<6 的可用候选存在 → B 态 | **未改**（A/B/C/D 定义冻结） |
| `PRUNE_CORR` | **0.995** | `fit_models.py:78` | C4 剪枝阈值（共线即跳过更大 K） | 未改 |
| `HF_PHASE_TRIGGER` | **8.0** | `fit_route.py:71` | P3 唯一候选触发阈值（`route_models` / `_detect_L` 判据 2） | 6/8/10/12° 扫描 140+22+80 条有效首轮池逐条 0 变化 |
| `HF_PHASE_STRONG` / `HF_PHASE_GREY` | **12.0 / 4.0** | `:72-73` | 软证据分级参考线，**不参与触发** | 见 `series_l_evidence` |
| `SENTINEL_MODELS` | 3 个 | `:94` | 必要竞争哨兵，未运行不得宣称已排除 | Stage B 实证选出 |
| `LOW_PRIORITY_MODELS` | 4 个 | `:95-96` | 低优先级，留 batch2 | 140/20/22 中无干净实质胜出 |

> 任务书初稿里的 **0.60 / 2.2 / 0.30 / 0.25** 与 **1.25** 是校准前的起点值，**已被上表替换**（任务书 §6 已写明）；本表是唯一现行值。

---

## 3. 决策表（`need_escalate(res, ft)` → `(esc, why, meta)`）

按顺序判定，命中即扩；`tag` 写入 `route['decide_why']`：

| 序 | 条件 | 结果 | `why` 标签 |
|---|---|---|---|
| 1 | 首轮 `state ∈ {C, D, None}` 或 `rwp` 缺失 / 无可采纳候选 | 扩池 | `hard` |
| 2 | `rwp > max(K_MULT·noise_loc, 0.5)`（K_MULT=1.40） | 扩池 | `rwp` |
| 3 | `state ∈ {A, B}` 且 残差否决命中（`veto_reason` 非空） | 扩池 | `veto` |
| 4 | 其余 | **不扩，停止** | `stop` |

- 注意：A 态与 B 态在否决条件上**同权**。
- `meta` 字段：`state / rwp / thr / k / noise / why / veto / resid`。
- 来源：`fit_route.py:696-782`。140 条分布：stop 68 / rwp 47 / hard 24 / veto 1。

---

## 4. 二档池与批次（Stage B 最终）

`escalation_batches(extra, ft)` → `(pool, batch1, batch2)`（`fit_route.py:640-693`）

| 批次 | 模型 | 个数 |
|---|---|---|
| batch1 核心（13） | `P-arcRL`、`P-3arcRL`、`P-arcRL1`、`P-arcLpar`、`P-3branch`、`P-ads`、`P-arcRL-mix`、`P-2arc-LR`、`V-K1-ZARC-W`、`N-nested1-W`、`N-nested1-Ws`、`T16_bmdrt_nested2`、`T17_bmdrt_nested1` | 13 |
| **batch1 必要竞争哨兵（3）** | `N-nested2-R`、`P-2arc-Win`、`P-par2-W` | 3 |
| batch2 低优先级（4） | `P-4branch`、`T15_bmdrt_adr`、`P-RW`、`N-nested1-Wo` | 4 |

- `batch1 = extra（首轮候选 ∪ 调用者附带）∪ batch1 核心 ∪ 哨兵`；`batch2 = 低优先级 4 个 \ batch1`。
- 正常 b1 16 / b2 4；`blocked` 时 W 类（`P-RW`、`P-2arc-Win`、`P-par2-W`）从 b1、b2 一并剔除 → 池 17、b1 14、b2 3（NA 哨兵 `N-nested2-R` 保留）。
- `pool = batch1 + batch2`（去重保序）→ **20 个核心，并入首轮后 22–26**。
- **与旧 20 核心完全一致**（新增 0 / 缺少 0）；P 族 13 个全部在池内；池内不含 X 族、不含 K4。
- `escalation_pool()` 保留为 `escalation_batches(...)[0]` 的兼容包装。

---

## 5. 早停六条件（`early_stop_check`，`fit_route.py:870-985`）

必须**同时**满足，否则跑 batch2：

| # | 条件 | 不满足时的 `reasons` / `stopped_by` |
|---|---|---|
| 1 | 批一 `state ∈ {A, B}` 且 chosen 的加权 `rwp` 有限 | `批一状态 X 不可采纳`（`stopped_by='state'`） |
| 2 | `rwp ≤ max(1.50·noise, 0.5)` | `Rwp x% > y%`（`stopped_by='conditions'`） |
| 3 | chosen 的残差结构干净（`veto_reason` 空） | `残差结构未清（acf/trend/run/bmr）` |
| 4 | chosen 的 rwp 与**批内可采纳候选**的最优 rwp 相对差 ≤10% | `chosen Rwp x% 劣于批内最优 y% 超过 10%` |
| 5 | 首轮已是 A 态且 chosen 仍在首轮池 → chosen 不变 且 rwp 漂移 <5% | `首轮 A 态 chosen 变化（a→b）` / `首轮 A 态 Rwp 漂移 x%` |
| 6 | **必要竞争哨兵都已运行且未 skipped**（池里没有的哨兵不要求） | `必要竞争哨兵未运行（...）→ 不能宣称已排除竞争拓扑`（`stopped_by='competition'`） |

- 全部通过 → `stopped_by='none'`、`early_stop=True`。
- `_competition_report`（`fit_route.py:809-867`）返回 `{best, best_model, gain, competitors, unrun_sentinels}`：`best` 是已跑、未 skipped、无 `gates.hard` 候选里 rwp 最小者；`gain` 是 chosen 相对 best 的劣化比例；`competitors` 是 `rwp < chosen·(1+EARLY_STOP_GAP)` 的可采纳候选。
- `batch2` 为空时强制 `early_stop=False`。

### 计算早停 vs 搜索完成

| 路径 | `search_scope` | `search_complete` | `unrun_models` |
|---|---|---|---|
| 不扩池 | `first_only` | `False` | 二档池里未跑的 |
| 批一后早停 | `batch1_only` | `False` | `list(b2)`（通常 4 个，blocked 3 个） |
| 批二跑完（整池） | `full_pool` | `(unrun_models == [])` | `[m for m in pool if m not in fits]` |

---

## 6. 残差结构指标（`resid_structure`，`fit_route.py:149-231`）

| 字段 | 定义 | 进否决的阈值 |
|---|---|---|
| `acf` | 复残差实/虚部滞后 1–5 的最大 \|自相关\| | ≥ 0.65 |
| `band{low,mid,high}` | log10 f 三分位带内相对 RMS（%） | — |
| `band_max_ratio` / `bmr_loc` | `max(band) / noise_est`（P9 用 local；`bmr_d2` 并行留诊断） | ≥ 2.5 |
| `trend` | 相对残差与 log10 f 的 \|相关\| | ≥ 0.30 |
| `run` | 实部相对残差最长同号段 / 点数 | ≥ 0.28 |
| `maxpt` | 最大单点相对残差（%） | 不否决（只诊断） |
| 地板 | `bmr_loc < 1.0` 时 `acf/trend/run` 不否决 | — |

---

## 7. 噪声估计

| 项 | P9 现行 | 旧（回滚 / 诊断） |
|---|---|---|
| 函数 | `noise_est_local(f, z, win=5)`（`fit_route.py:114`） | `noise_est_d2`（`:104`） |
| 方法 | log10 f 上 5 点窗口、实部二次拟合 + 杠杆校正 `r/sqrt(1−h)`、`median(|·|)/0.6745×100` | 二阶差分 `/sqrt(6)` |
| `route` 字段 | `noise_est`、`noise_est_est='local_quad_leverage'` | `noise_d2` 仍同时写入（诊断）；回滚时 `noise_est_est='d2_sqrt6'` |
| 回退 | `n < 5` 或异常 → 回退 `d2` | — |
| 偏差 | 0.3/0.6/1.0% 三层中位 1.03/0.99/1.02 | 中位高估 1.87×/1.44×/1.36×（最大 6.69×） |

---

## 8. `detect_L` 与 P3 软证据

`fit_pipeline.py::_detect_L`（`:569-630`），阈值单一来源 `_hf_trigger()`（`:526`）→ `fit_route.HF_PHASE_TRIGGER = 8.0`：

| # | 判据 | 阈值 |
|---|---|---|
| 1 | 最高 3 个频点 `Im Z > 0` 过半（`≥2`） | 2/3 |
| 2 | 高频 20% 点相位中位 `hf_phase` | **> 8°** |
| — | Lin-KK `L_fit` 回退 | **已删除**（只读诊断写 `dec['kk_diag']`） |
| — | `import bm_real` 分支 | **已删除**（独立版不含） |

**P3 软证据（`series_l_evidence`，`fit_route.py:367-399`）**：零行为变更，只分级 + 审计 + 文案。

| `level` | 判据 | 效果 |
|---|---|---|
| `strong` | `hf_phase > 8°` 且 `top3 ≥ 2` | `flags['soft']['series_L']`、`confidence.dims.series_L='high'` |
| `mid` | 仅其一（3E 典型：符号命中、相位 <8°） | `confidence.dims.series_L='mid'`；`auto_L` 兜底补 `-L` |
| `weak` | 无符号且 4° < `hf_phase` ≤ 8° 灰区 | 仅提示，不补 `-L`，`confidence['soft']` 记录 |
| `none` | 无感抗证据 | 无 |

> 8° 不是物理结论，只是候选生成阈值；实测在 140 合成 + 22 真实 + 80 扩充真实谱（2E/3E/AZ31）上 6/8/10/12° 有效首轮池逐条 0 变化，255 条全量真实谱上相位判据从未单独命中（见 `04_supplementary/8deg_sensitivity_scan.md` 与 P3 报告）。

---

## 9. 缓存键（`fit_cache.py`）

`fit_cache_key(f, z, model, n_starts, seed, cfg, p0_extra)` → sha1 of：

1. `f`、`z` **绝对尺度**与相对量化 1e-12 的字节 + 点数（Stage A 修复：绝对尺度必须进键）；
2. 模型名 + `MODEL_VERSION` + **运行时模型签名**（Stage A，自动反映模型定义改动）；
3. `_cfg_sig`：`prep / model / algo` 三版本 + `n_starts`（`'drt'` 也可）+ `seed` + 其他 cfg（按 key 排序字符串化，含环境开关）；
4. `p0_extra`（DRT 峰 / 热启动拆出的初值数组）。

`fit_one_cached(w, z, model, ...)`：命中 → 深拷贝 + `cache_hit=True`（不重算）；未命中 → `fit_core.fit_one` + `put`。

---

## 10. `route` 元数据字段表（`fit_spectrum_auto` 写出，`fit_route.py:1059-1242`）

| 字段 | 含义 |
|---|---|
| `policy` / `token` | `p9_v1` / `AUTO` |
| `flags` / `confidence` | 指纹标志 + 三层置信度 + P3 `soft.series_L`（纯元数据） |
| `first_pool` / `first_n` / `why` | 首轮候选列表 / 个数 / 规则理由（含软证据等级与「8° 非物理判据」说明） |
| `noise_est` / `noise_d2` / `noise_est_est` | 噪声估计（local）/ 旧 d2 / 估计器名 |
| `threshold` / `k_mult` | 扩池阈值 / 乘子 |
| `decide_why` / `veto` / `resid_struct` | 决策表标签（stop/rwp/hard/veto）/ 否决项 / 残差结构 |
| `first_state` / `first_rwp` | 首轮四态 / chosen 的 rwp |
| `escalated` / `esc_reason` | 是否扩池 / 理由列表 |
| `esc_pool_n` / `esc_policy` | 二档池规模 / `'screened'`（仅扩池路径） |
| `batch1_n` / `batch2_n` | 两批模型数（不含 auto_L 追加；`batch1_n` 含 extra） |
| `batch1_ran` / `batch2_ran` | 两批**实际执行**的拟合次数（不含 prefit 复用） |
| `batch1_cache` / `batch2_cache` | 两批缓存命中（真实谱 0） |
| `early_stop` / `early_stop_reasons` / `early_stop_detail` | 是否早停 / 人话原因 / 结构化（含 `competition*`、`unrun_sentinels`、`stopped_by`） |
| `competition` / `stopped_by` | 顶层别名（等价 `early_stop_detail` 内同名字段） |
| `search_scope` / `search_complete` / `unrun_models` | 三路径搜索边界声明（恒写其一） |
| `selected_from` / `final_selected` | `first` / `batch1` / `batch2` / 最终 chosen |
| `actual_fits` / `cache_hits` / `reuse_hits` | 实际拟合次数 / 进程内缓存命中 / prefit 复用槽位 |
| `esc_chosen` / `esc_state` | 扩池后最终 chosen / 状态 |

> **口径注意（易混）**：`first_n` / `esc_pool_n` / `batch1_n` / `batch2_n` 是**路由定义**的模型集合大小，**不含** `auto_L` 在拟合层追加的 `-L` 候选；`fit_counts.pool_n` 与 `actual_fits` 才是含 `-L` 的实际口径。140 条中有 14 条发生追加（共 40 个槽位），详见 `01_report/P9_FINAL_REVIEW_2026-12-23.md` §4.1。

---

## 11. 对照表：旧口径 vs 冻结口径

| 项 | fingerprint_v3（回滚） | **p9_v1（冻结，Stage B + P3）** |
|---|---|---|
| 噪声 | `d2` | `local_quad_leverage` |
| 乘子 | 0.95 | **1.40** |
| 残差否决 | 无 | 0.65 / 2.5 / 0.30 / 0.28（地板 1.0） |
| 二档池 | 20 核心（整池重拟） | 20 核心**拆 16（13+3 哨兵）+ 4** |
| 早停 | 无 | 1.50 门槛 + **六条件**（含哨兵必跑）+ `stopped_by` |
| 搜索边界 | 无 | `search_scope` / `search_complete` / `unrun_models` |
| 首轮 seed | 无 | `seed_basis=pool`（与批一/整池统一） |
| 缓存/复用 | 无（整池重拟含首轮） | `prefit` 复用（+ 统一缓存 `p9_algo2`） |
| `detect_L` | `bm_real` → Lin-KK 回退 | 两判据（8° 冻结）+ P3 软证据分级 |
| `route['policy']` | `fingerprint_v3` | `p9_v1` |
