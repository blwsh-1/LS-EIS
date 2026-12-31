# P28：进度 1/2/3 落地 + adopt 参考口径诊断（2026-12-31）

## 1. L0/L1 进度回调（进度 2）

| 文件 | 改动 |
|---|---|
| `app/panel/fit_sched.py` | 新增 `SCHED_L0_PROGRESS_SPAN=0.45` 与 `_progress_scaled(progress, lo, hi)`；`l0_screen` 的 `progress` 回调扩成 `progress(frac, model, k, kt)`（仍兼容旧式单参 `progress(frac)`）；`fit_spectrum_sched` 把进度分两段：L0 0–45%、L1 45–100%。 |
| `app/panel/fit_route.py` | `_sched_call_kwargs(kw, with_progress=False)`：`on` 透传 `progress`（用户进度条能看到整段 L0）；`shadow` 不传（影子是生产完成后的附加计算，不能改已完成的进度条）。 |
| `tests/test_fit_sched.py` | `test_sched_progress_split_l0_l1`（桩测 0.225 / 0.45 / 0.725 与字段）。 |
| `tests/test_sched_route.py` | `test_sched_call_kwargs_progress_split`（on 带 progress、shadow 不带）。 |

## 2. L0 结果进 disk cache（进度 1）

| 文件 | 改动 |
|---|---|
| `app/panel/fit_cache.py` | `fit_one_cached(..., tol=None, max_nfev=None)`：提供时把 `tol/max_nfev` 加进缓存键 cfg 并透传 `fit_one`；都为 None 时键与旧口径逐位相同（L1 缓存兼容，不失效）。 |
| `app/panel/fit_sched.py` | `l0_one` 改走 `fit_one_cached`（L0 的 tol/max_nfev 进键，与 L1 同模型结果不混用）；返回记录加 `cache_hit` / `cache_src`；`sched` 记录加 `n_l0_cache_hits`，`fit_route.sched_summary` 带同名字段。 |
| `tests/test_fit_sched.py` | `test_l0_cache_reuse_and_key_isolation`：同参第二次命中、改 `l0_tol`/`l0_max_nfev` 换键不复用。 |

实测（`MoO3-环氧化-0.7V`，临时缓存目录，`AUTO_SCHED` 入口）：

| | wall | L0 | L1 | l0 cache hits | chosen |
|---|---:|---:|---:|---:|---|
| 首次（冷） | 48.2 s | 12.38 s | 35.85 s | 0 | X-QSER-K1-ZARC-W |
| 清内存缓存后再跑（磁盘命中） | **2.31 s** | 1.10 s | 1.21 s | **76/76** | 同上，BIC 逐位一致 |

注：正式门槛/耗时仍以无缓存公平表（`BMDRT_FIT_CACHE_DIR=''`）为准；缓存只省重复请求，不改结果。`sched_eval` 每任务前 `fit_cache.reset()` 会清内存、不清磁盘，跑评估/复现表时仍按惯例 `BMDRT_FIT_CACHE_DIR=''`。

## 3. shadow 记分板 + Q14 口径（进度 3）

### 3.1 `research/tools/shadow_scoreboard.py`

扫描 `<workspace>/results/*.json`（schema 4 载荷）与 `state.json` 内联旧结果，提取 `route.shadow_sched`（也兼容 `dec.route`）：

- 汇总：`same_chosen`、`bic_better/worse/tie`、最大改善/最大变差、`|ΔBIC|>6` 条数、state 降级/升级、截断、影子系统错误、L0/L1 耗时均值；
- `need_review`：挑出换模、state 降级、`|ΔBIC|>6`、截断、错误的条目并逐条打印（`--limit` 控制条数）；
- 默认工作区同面板：`BMDRT_FIT_HOME/workspace` 或 `app/panel/workspace`，可用 `--workspace` / `--files` / `--json` 指定。
- 测试：`tests/test_shadow_scoreboard.py`（2 项）——行口径与降级/大变化/错误点名、blob+state（跳过索引条目）读取与 `--files` 模式。

### 3.2 Q14：`l0_false_kill` 改为带内口径

`sched_eval.metrics_for` 新增 `l0_false_kill_band`：oracle 可采纳且 `bic ≤ best_adm_bic+6`（与参考最优难分）却没进 L1 的模型；`summarize` 加 `l0_false_kill_band_total` / `l0_false_kill_band_tags`。旧字段保留（诊断用）。

按三张主表重算（`--summarize`）：

| | 原口径（passed 未进 L1） | **带内口径（ΔBIC≤6 未进 L1）** |
|---|---:|---:|
| A moo3（14×76=1064） | 64（6.0%） | **0（0.0%）** |
| B real22（22×76=1672） | 45（2.7%） | **1（0.06%）** — `z15422339:ID30` 的 `P-2arc-LR`（ΔBIC 0.73；该条 chosen 仍为 oracle 最优 `V-K1-ZARC-L`） |
| D stress（6×76=456） | 10（2.2%） | **0（0.0%）** |

结论：按带内口径三组都 ≤0.06%，满足 ≤2% 门槛；建议 §10.2 的 `l0_false_kill` 门槛改用带内口径，原口径只作诊断字段保留。

## 4. 诊断：adopt 门的「全池最优」参考

### 4.1 现状定义（设计意图明确）

`fit_decide.adopt_gate` 的 `rwp_by_model` = `adopt_pool` = **本次 order 里所有非 unconverged（params 未标 unconverged）的已拟合候选，包含被硬门剔除的**。docstring 明确说：正是这些被硬门剔除但更贴合的候选，才说明谱缺的是结构、不是参数。判据：`chosen.rwp ≤ max(1.5×best, best+0.8)` 且中段侧翼不触发。

### 4.2 三表实测：参考模型几乎总是硬门未过者

对 40 条有 chosen 的 sched 结果（`sched_eval_*.json` 的 `sched.models`：rwp_w / passed / skipped）：

| | tags | best_all 是硬门未过者 | 若参考改「可用候选最优」adopt 结果变化的条数 |
|---|---:|---:|---:|
| A moo3 | 14 | 14 | 3 |
| B real22 | 20 | 19 | 7 |
| D stress | 6 | 6 | 5 |
| 合计 | 40 | **39** | **15**（全部是当前 state C 的条目） |

- 参考改成「可用候选最优」时，15/40 条从 adopt fail 变 pass——因为 chosen 通常就是可用候选里 rwp 最低的那个，这样改会让 adopt 门几乎恒过（失去「结构缺失」判据），**不建议直接改**。
- 这 15 条里包含 `MoO3-OER-0.8V`（route pilot 中唯一 state 降级 A→C）。

### 4.3 真正可疑之处：参考可能是数值无效的坏拟合

`MoO3-OER-0.8V` 的参考 `T18_bmdrt_nested3`：rwp 0.73（chosen `V-K2-ZARC-Wo` 1.58），但它的硬门理由是 **Rs 偏差 −100.0% > 25% + 多起点不稳（最优起点占比 0.25）**——属于参数贴界/坏盆地的数值无效解，不是「可辨识性不足但拟合真实」的结构证据。它把原本可采纳的候选压成 C，也是 route pilot 中唯一状态降级（A→C，+0.64 BIC）的直接原因。prod 的指纹池 23 个模型里没有 T18，sched 的 L1 池 20 个里有它；两边对 `N-nested2-R` 的拟合逐位相同（−1053.87），所以差异纯由池组成 + adopt 参考口径造成。

### 4.4 三条可选路线

| 路线 | 做法 | 代价 / 风险 |
|---|---|---|
| **S1 不改** | 保持现口径；documented 状态是「池内状态」（coverage 已写明 L0/L1 与 search_complete），UI/reason 文案补一句「按本次评估池计算」 | 0 风险；切 on 后会有 1/42 的 A→C 观感降级，需要解释 |
| **S2 参考剔除数值无效类** | adopt 参考池排除「未收敛 / Rs 偏差 / 多起点不稳」等坏拟合，仍保留 SE 巨、条件数高、弧尾外推等「不可辨识但有结构信息」的硬门剔除者 | 改 `fit_decide.decide` 的 `adopt_pool` 过滤 + 单测；对 OER-0.8V，T18 被剔后参考回落到 `P-3branch`（rwp 1.49，弧尾外推），chosen 1.58 与之差 0.09pp ≪0.8 → adopt 通过（C→A/B）。需整套重跑三表（oracle/sched）+ route 42 条，确认不放松其他谱的 C |
| **S3 只改展示** | 不动判决，只把 `adopt`/`state` 的池内语义写进 `coverage.claim` / 面板提示 | 成本最小；不消除 A→C 观感差 |

**建议**：先做 S2 的小实验——给 `adopt_pool` 的硬门原因分两类（数值无效 vs 不可辨识），统计 15 条「会翻转」的参考模型里属数值无效的占比；若占多数再落 S2 并整套重测；否则 S1/S3 + 文档说明。

## 5. 验证

- `runtime/python.exe tests/run_all.py`（core）＝ **186 通过，0 失败**（146.3 s；新增 6 项：`test_fit_sched` 2 项、`test_sched_route` 1 项、`test_sched_eval` 1 项、`test_shadow_scoreboard` 2 项）。
- `sched_eval_*.json` 主表已用 `--summarize` 回填 `l0_false_kill_band_*`；门槛指标未变（仍为 `oracle_key=auto`）。
