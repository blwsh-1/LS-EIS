# P2.6：调度器在 real22（B 组）与压力集（D 组）上的评估

日期：2026-12-30  
规格：`docs/候选覆盖与调度规格_2026-12-30.md` §10.1 B/D、§10.2 门槛、§10.4 压力专项  
工具：`research/tools/sched_eval.py --dataset moo3|real22|stress`  
数据（均在本目录 `research/synth_bank/`）：

| 文件 | 内容 |
|---|---|
| `sched_eval_real22.json` | B 组 22 条 × prod/sched/oracle（缓存开，主表） |
| `sched_eval_stress.json` | D 组 6 条 × 三路（缓存开，主表） |
| `sched_eval_real22_uncached.json` / `sched_eval_stress_uncached.json` / `sched_eval_moo3_uncached.json` | 关缓存 + 任务间清内存缓存的**公平计时/起点表**（prod+sched） |
| `sched_eval_{moo3,real22,stress}_l0s4*.json` | 变体：`SCHED_L0_STARTS=4`（预算 0.55/点、上限 70 s），只重跑 sched，结果见 §4 |
| `sched_eval_moo3_uncached_p25.json` | P2.5 的旧计时表（有内存缓存串扰，仅留档，见 §5） |

## 0. 结论

1. **B（real22）与 D（压力集）都没有过门槛**：基线（Q5–Q8 默认）B 严格 `silent_miss=2`（门槛 0）、`admissible_recall=0.85`（门槛 ≥0.98）；D `silent_miss=1`（门槛 0）。3 条失败可归成 3 个独立根因（§3），其中 1 条不是调度器的问题（C4 剪枝 vs oracle 口径），另 2 条都是 **L0 粗拟合（3 起点）落进坏盆地/欠收敛**。
2. **P2.5 报告里的「0.76× 省时」是计时口径错误**：旧 `_worker` 在 prod→sched 之间没清内存缓存，sched 的 L1 有一部分命中了 prod 刚填的进程内缓存（旧表 sched 实际拟合 9.6 次 vs 公平口径 20.1 次）。公平重测：MoO3 prod 51.8 s / sched 54.0 s = **1.04×**（per-tag 中位 0.91、p90 1.63），real22 **0.83×**，stress **0.86×**。A 组的省时优势并不成立，且按 §10.2 的「p90 ≤1.2×」A/B/D 都不合格（B p90 1.06 合格）。
3. 把 L0 起点 3→4（变体实验）能修掉 B 的 `state_VII`（chosen 变为 oracle 最优，0-regret），B 变为 `silent=1 / recall=0.90`，A 不回退；但耗时 +7.5 s L0，三组墙钟比变成 1.20 / 0.91 / 1.05，**直接按 4 起点上默认会过不了时间门槛**，见 §4。
4. 结论：**暂不接 `BMDRT_SCHED=on/shadow`**。先定 Q10–Q13（§7）：计时规程、L0 质量与重试分配的两难、以及 oracle 是否分「理想 / 生产可达」两档。

## 1. 工具扩展（`research/tools/sched_eval.py`、`app/panel/fit_sched.py`）

- `--dataset moo3|real22|stress`（默认 moo3，向后兼容）；`--out` 缺省 `sched_eval_<dataset>.json`（moo3 仍用旧名）。数据集装载：`moo3_d4_boundary.load_spectra()` / `real_eis_subset.load_subset()` / `stress` 6 条映射（`STRESS` 表）：
  `epox-0.7`←`MoO3-环氧化-0.7V`、`state-III`←`z3633835:EIS_state_III_25C01__first`、`21700-ID01`←`z15422339:ID01`、`EDLC-0.30V`←`z24564758:...0V30...`、`bio-ID0001`/`bio-ID1275`←`z15795175:ID0001/ID1275`。
  口径：real 谱按 `real_eis_subset` 约定传 `(f, zre, zim)`（容性 zim 为负，**不取反**）；文件是降频排列，`fit_pipeline` 内部 argsort，与原工具一致。
- 计时公平性：`_worker` 在每个 prod/sched 任务前 `fit_cache.reset()`（清进程内缓存，不动磁盘），`meta.cache_dir` 记录是否关磁盘缓存。
- 摘要：`admissible_recall` 在 oracle 无可采纳模型时记 `None`（不再算错），均值只在有定义标签上算并输出 `admissible_recall_n / _undefined`；新增 `regret_rwp` 中位/最大、`family_bias`（合并各谱的 L1 占比 / oracle 可采纳占比）、`fits`（`fit_counts.actual` 均值与比）、`truncated_tags`、`l0_failed_*`、`failed_tags`；`--summarize` 同时把 `summary` 写回文件。
- `fit_sched._time_budget` 支持 `SCHED_L0_TIME_BUDGET_PER_PT / _MIN / _MAX` env（变体实验用，默认值不变）。
- 测试：`tests/test_sched_eval.py`（4 项：数据集装载与单调性、stress 指向同一数组、real 符号/窗口口径、摘要新字段与无 oracle 表）；`run_all.py` core 加入。

## 2. 基线结果（Q5–Q8 默认；三路主表 + 无缓存计时）

| 指标 | 门槛（§10.2） | A moo3（14） | **B real22（22，20 定义）** | **D stress（6）** |
|---|---|---:|---:|---:|
| 严格 silent_miss | A/B/D = 0 | 0/14 | **2/20**（`state_VII`、`bio-ID0001`） | **1/6**（`bio-ID0001`） |
| admissible_recall | A=1.0；B≥0.98 | 1.000 | **0.850**（17/20） | 0.833（5/6） |
| regret_bic 中位 / 最大 | ≤2 / ≤6 | 0 / 4.36 | 0 / **26.11** | 0 / **7.5** |
| regret_rwp 中位 / 最大 | ≤0.1 / ≤0.5 | 0 / 0 | 0 / 0.352 | 0 / 0.037 |
| 0-regret 条数 | — | 12/14 | 13/20 | 4/6 |
| l0_false_kill / L0 评估数 | ≤2% | 68/1064 = 6.4% | 62/1672 = 3.7% | 12/456 = 2.6% |
| 整族全灭 | =0 | 0 | 0 | 0 |
| family_bias V/NA/P/X | ∈[0.7,1.5] | 1.12/0.94/0.76/1.17 | 1.06/**1.76**/0.73/0.94 | 1.04/1.46/0.85/0.95 |
| 无缓存墙钟 均值 prod | — | 51.8 s | 54.0 s | 59.2 s |
| 无缓存墙钟 均值 sched | ≤55 s | 54.0 s | 45.0 s | 51.0 s |
| 均价比 sched/prod | ≤0.9× | **1.04×** | 0.83× | 0.86× |
| per-tag 比 中位 / p90 / max | ≤0.9 / ≤1.2 | 0.91/1.63/2.30 | 0.86/1.06/1.34 | 0.86/1.39/1.39 |
| 拟合次数（actual）prod→sched | ≤1.0× | 24.6→20.1（0.82×） | 26.6→20.0（0.75×） | 25.8→19.8（0.77×） |
| 缓存开/关逐位一致 | 100% | 14/14 | 22/22 | 6/6 |

- `chosen` 与 oracle 自己的 chosen 一致：B 19/22（2 条双方都是 `None`）、D 4/6；B 不一致的 3 条就是 §3 的 1–3；D 不一致 2 条是 §3 的 2 与 EDLC（EDLC 实际与 oracle chosen 相同，只是 prod 不同）。
- 对 prod：B 上 chosen 更优 6 条（差 6.7–610 BIC）、更差 3 条（5.93 / 0.61 / 7.5）、相同 13 条；D 上更优 0、更差 2（7.5 / 0.61）、相同 4。
- 两条 `RECIRCULATE` 模组谱（26 点）**oracle 也没有任何可采纳模型**（prod/sched chosen 都是 `None`），按新口径从 recall 分母剔除；`family_bias` 在 B 上 NA=1.76 超出 [0.7,1.5]（NA 便宜且占 L1 多），属偏置告警而非错误。
- 无缓存 `fits`：缓存主表里 sched 的 `actual` 接近 0（命中或复用），**不要用主表算起点比**，见 §5。

## 3. 失败根因（逐条）

### 3.1 B `z3633835:EIS_state_VII_25C07__first`：L0 3 起点欠收敛 → 漏 `N-nested2-Qb`

- oracle：`N-nested2-Qb` −613.89（rwp 9.156）是唯一最优可采纳；sched 选 `X-RSER-K2-ZARC-Wo` −605.42（= prod 也是 −572.16，sched 已比 prod 好 33 BIC），regret 8.46。
- L0（3 起点）：`converged`、rwp 9.802、bic **−597.5**、`pre_hard=['弧尾外推…']`（纯软门）、`frac_best=0.667`。它进了 `soft_pending` 资格，但分数排在 6 个救回名额之外；L0 偏低 16 BIC 使它在 L1 池外。
- 直接验证（同谱同 `l0_one`，只改起点数）：**3 起点 −597.5（rwp 9.802）→ 4 起点起 −613.9（rwp 9.156，= oracle）**；再往上不变。即 +1 个起点即可，属「`converged` 但没到全局」而非预算/晋级规则问题。
- 变体 L0=4 后：chosen 直接变成 `N-nested2-Qb`（= oracle 最优，regret 0）。

### 3.2 B/D `z15795175:ID0001`（生物阻抗，256 点，域外）：`P-par2-W` L0 落坏盆地

- oracle：`P-par2-W` −4655.92（rwp 1.428）；prod 选到了它；sched 选 `P-arcRL1` −4648.42（ΔBIC 7.5，state C），`P-par2-W` 不在 L1 池（严格 silent）。
- L0：`P-par2-W` `converged_bound`（C1、C2 贴界）、rwp 3.611、bic −3706.0、`cond≈1.4e301`；同谱 76 个模型里 **43 个** `converged_bound`，每族 2 次的重试名额被顺序靠前的 P 族模型（`P-2arc-LR`、`P-3arcRL`）用掉，它没轮到。
- 直接验证：3/4/5/6 起点都停在坏盆地（−3707.4，rwp 3.606），**8 起点**才到 −4655.7（rwp 1.428）。所以「+1 起点重试」对这条无效（4–6 起点仍失败），且该谱几乎一半模型都贴界，重试名额按顺序分本身也不合理。
- 该谱是 1 Hz–6.3 MHz 的生物阻抗（电池 EIS 域外），P 族又多分支、易多盆地；`P-arcRL1` 与 `P-par2-W` 在注册表里**没有邻接边**（P 族无 add_* 映射），§8-3 的 1-hop 邻域补查也够不到它。

### 3.3 B `z3633835:EIS_state_IV_35C02__first`：C4 剪枝（生产策略）vs oracle 口径

- `X-RSER-K3-ZARC-W` **在 L1 池里**（所以不记 silent），但 L1 里被 C4 剪枝跳过：`skip_reason="C4 剪枝：X-RSER-K2-ZARC-W 的 max_corr=0.9991≥0.995 已共线，K3 不再单独拟合"`。
- oracle 按定义**关闭 C4** → 它被完整拟合，成为 oracle 最优（−946.71，通过硬门）；sched 只能选到 `V-K2-ZARC-Wo` −920.60（比 prod 的 −883.37 好 37.2 BIC）。这是「oracle 理想可达 vs 生产策略不可达」的差，不是调度器漏选；只要 C4 开着，prod 和 sched 都拿不到 −946.71。
- 顺带：K2 的 `max_corr=0.9991` 是 K2 自己共线，却把更繁的 K3 剪掉；K3 在 oracle 里是干净可采纳的。这条 C4 规则是否过狠值得单独回看（属生产策略问题）。

### 3.4 其余差异（都不是错误）

- `state_III_45C02`（ΔBIC 5.93，chosen=`V-K1-RC`，两边 oracle chosen 也是它）、`state_III_25C01__last`（4.95，chosen=`V-K2-ZARC-W`=oracle chosen）、`state_II`（1.06）、`EDLC-0.30V`（0.61，chosen=`V-K1-ZARC-Wo`=oracle chosen，prod 选了 `N-nested1-Wo`）：都在 `decide` 的 ΔBIC≤6 简约带内。

## 4. 变体实验：L0 起点 3→4（env 覆盖，不改默认）

设置：`SCHED_L0_STARTS=4 SCHED_L0_TIME_BUDGET_PER_PT=0.55 SCHED_L0_TIME_BUDGET_MAX=70`（3 起点时 0.40/25/50 的等效放大；只重跑 sched 与 oracle/prod 对齐，缓存开）。

| 指标 | A moo3 | B real22 | D stress |
|---|---:|---:|---:|
| silent_miss（基线→变体） | 0 → 0 | 2 → **1**（余 `bio-ID0001`） | 1 → 1 |
| admissible_recall | 1.000 → 1.000 | 0.850 → **0.900**（18/20） | 0.833 → 0.833 |
| regret_bic 最大 | 4.36 → 4.36 | 26.11 → 26.11 | 7.5 → 7.5 |
| 0-regret 条数 | 12/14 → 12/14 | 13/20 → **14/20** | 4/6 → 4/6 |
| L0 均值（无缓存） | 20.3 → 27.8 s | 17.4 → 22.7 s | 17.8 → 25.8 s |
| sched 墙钟 均值（无缓存） | 54.0 → **62.2 s** | 45.0 → 49.2 s | 51.0 → **62.2 s** |
| 对 prod 均价比 | 1.04 → **1.20×** | 0.83 → 0.91× | 0.86 → **1.05×** |
| 截断 (`truncated`) | 0 | 0 | 0 |

- 变体唯一改变的结果是 `state_VII`：`X-RSER-K2-ZARC-Wo → N-nested2-Qb`（−613.8863 = oracle 最优）。
- A 不回归，但三组耗时都上升，A/D 超过 0.9×（A 1.20×、D 1.05×）；按现在的设计「加 L0 起点」不是可上线的修法，需要配合别处省时或改成定向加起点。

## 5. 计时口径修正（重要）

- 旧 `sched_eval._worker` 同一进程里先 prod 后 sched，`fit_cache._LRU` 不清：sched 的 L1 对与 prod 相同的模型直接命中内存缓存。旧表实际拟合数 sched 9.6 vs 公平口径 20.1；公平后 MoO3 无缓存 54.0 s（prod 51.8 s）。
- 新口径：每个任务前 `fc.reset()`（清内存，不动磁盘）；关磁盘用 `BMDRT_FIT_CACHE_DIR=''`。`sched_eval_moo3_uncached.json` 是重测值，旧表留档为 `_p25.json`。
- 确定性未受影响：缓存开/关三组逐位一致（14/14、22/22、6/6）。P2.5 报告里「0.76×」与「cached/uncached 14/14」两件事中，后者成立，前者作废。

## 6. 压力专项核对（§10.4）

| 专项 | 结果 |
|---|---|
| 窗口截断 `epox-0.7` | oracle 里 `V-K2-ZARC-W` **不过门**（`R1 标准误 ±57%`、`弧尾外推`），`V-K1-ZARC-Ws` 也不过（`Rws1 ±234%`+外推）；L0 `pre_hard` 同口径（R1 ±58%+外推）。sched chosen=`X-QSER-K1-ZARC-W` −823.12 = oracle 最优 = prod（state C）；没有跨谱信息改写 |
| X/V 近退化 | `epox-0.7` 的 chosen 本身就是 X 族（X-QSER-K1-ZARC-W），L0 没有把 X 族误杀；三组「整族全灭」=0；X 在 L1 占比 0.94–0.98× |
| P 靠自由度赢 | `bio-ID0001` L1 池保留 4 个 P 模型，chosen 是 `P-arcRL1`（state C），oracle 最优是 `P-par2-W`；P 族未被过滤，失败只在 §3.2 的 L0 盆地 |
| 域外谱不崩 | `bio-ID0001` L0 40.06 s（预算 50 s，3 起点，`truncated=False`，`n_l0_failed=1` 是单模型 max_nfev，不是异常）；`bio-ID1275` L0 8.32 s、failed 0；三组 `truncated_tags=[]`，无失败标签 |

## 7. 建议的下一步（待定 Q10–Q13）

- **Q10 计时规程**：`sched_eval` 已改公平口径；后续所有门槛结论以无缓存公平表为准，P2.5 的 0.76× 不再引用。
- **Q11 L0 质量 vs 时间**：全局 4 起点修 `state_VII` 但 +7.5 s、A/D 超时。候选方向：(a) 定向重试——当前重试只触发 `converged_bound`，`state_VII` 的 `N-nested2-Qb` 是 `converged` 但 `frac_best=0.67`（多起点分歧信号），可对 `frac_best < 1` 的干净解补 1 起点（成本待测）；(b) 阈值/预算细调（`SCHED_L0_RESCUE_N`、`within_slack` 权重）；(c) 接受 A 1.04× 现状、先把 L1 池/起点压下来再谈加 L0（`starts` 比 0.75–0.82 还有空间）。
- **Q12 重试分配**：现规则「每族 ≤2 次、按 L0 顺序先到先得」。`bio-ID0001` 43/76 贴界时名额很快用完且 8 起点才出坏盆地。候选：按可疑度排序（`cond` 极大、贴界参数个数、rwp 相对族内中位）/按族轮转再分配；或 L2 对 `soft_pending` 落选但接近晋级线的模型做 +4 起点复核（仅 P/NA 等便宜族，单谱成本可控）。
- **Q13 oracle 口径**：是否分「oracle_ideal（C4 关，现定义）」与「oracle_policy（C4 开，生产可达）」两档；B 组 `state_IV` 属后者差异，若按 policy 参考，sched 在 B 的失败面收敛为 §3.1+§3.2 两条。另建议回看 C4「K2 共线 → 剪 K3」规则是否过严。
- **暂不做**：`BMDRT_SCHED=shadow/on` 接线（门槛未过）；L2 实现（等 Q11/Q12 定方向）；synth140（C 组）评估（B/D 问题定位后再扩）。

## 8. 复现命令

```
runtime\python.exe research\tools\sched_eval.py --dataset real22 --tasks prod,sched,oracle --workers 6 --resume
runtime\python.exe research\tools\sched_eval.py --dataset stress  --tasks prod,sched,oracle --workers 6 --resume
BMDRT_FIT_CACHE_DIR='' runtime\python.exe research\tools\sched_eval.py --dataset real22 --tasks prod,sched --workers 6 --out research\synth_bank\sched_eval_real22_uncached.json
# 变体（L0=4）：先复制主表再只重跑 sched，或直接新表
SCHED_L0_STARTS=4 SCHED_L0_TIME_BUDGET_PER_PT=0.55 SCHED_L0_TIME_BUDGET_MAX=70 runtime\python.exe research\tools\sched_eval.py --dataset real22 --tasks sched --workers 6 --resume --out research\synth_bank\sched_eval_real22_l0s4.json
runtime\python.exe research\tools\sched_eval.py --dataset real22 --summarize
```

测试：`tests/run_all.py --api --fuzz --real` —— 见 §9。

## 9. 回归

- `runtime/python.exe tests/run_all.py --api --fuzz --real`：180 通过，0 失败（core 新增 `test_sched_eval.py` 4 项 + `test_fit_sched.py::test_l0_starts_fam_env_and_override` 1 项）；R1 落默认后为 **181 通过，0 失败**（新增 `test_oracle_key_auto_prefers_policy`）。

## 10. 候选修法验证（2026-12-30 晚，Q10–Q13 的实测依据）

两个候选机制已实现为实验开关（默认不变），并用同一套 `sched_eval` 验证：

1. **按族 L0 起点**：`SCHED_L0_STARTS_FAM='NA=4,P=8'`（`fit_sched.params()['l0_starts_fam']`；`l0_screen` 对指定族用该起点数，重试仍在其上加 1；墙钟同步设 `SCHED_L0_TIME_BUDGET_PER_PT=0.5 / MAX=80` 保证不截断）。
   - 依据：NA/P 两族只占 L0 时间 ~15–25%（MoO3 单核实测 V 2.6 s / X 6.2 s / P 1.6 s / NA 0.9 s），但 `state_VII` 的 `N-nested2-Qb`（NA）要 4 起点、`bio-ID0001` 的 `P-par2-W`（P）要 8 起点才脱离坏盆地。
2. **reference 分档**：`--tasks oracle_policy` 产出「保留生产 C4、只关 BIC 前瞻」的参考上界（`oracle_policy` 字段），`--oracle-key oracle_policy` 按它算门槛指标。三组 42 条里 ideal 与 policy 的最优可采纳只在 `state_IV_35C02` 一条不同（`X-RSER-K3-ZARC-W` → `X-RSER-K2-ZARC-Wo` −920.77）。

### 10.1 结果（`sched_eval_*_fam.json` / `*_fam_uncached.json`）

| 指标 | 门槛 | A moo3 | B real22 | D stress |
|---|---|---:|---:|---:|
| silent_miss（ideal / policy） | 0 | 0 / 0 | **0 / 0** | **0 / 0** |
| admissible_recall（ideal / policy） | A=1；B≥0.98 | 1.000 / 1.000 | 0.950 / **1.000** | 1.000 / 1.000 |
| regret_bic 最大（ideal / policy） | ≤6 | 4.36 / 4.36 | 26.11 / **5.93** | **0.61** / 0.61 |
| 0-regret 条数 | — | 12/14 | 15/20 | 5/6 |
| l0_false_kill / L0 数 | ≤2% | 68/1064 6.4% | 53/1672 3.2% | 11/456 2.4% |
| family_bias V/NA/P/X | [0.7,1.5] | 1.10/0.96/0.76/1.19 | 1.03/**1.80**/0.76/0.93 | 1.00/1.54/0.84/1.00 |
| L0 均值（无缓存） | — | 22.1 s | 20.0 s | 24.2 s |
| sched 墙钟均值（无缓存） | ≤55 s | 55.7 s | 46.8 s | 62.9 s（6 条、并行噪声大） |
| 对 prod 均价比 | ≤0.9× | 1.08× | 0.87× | 1.06× |
| per-tag 中位 / p90 | ≤0.9 / ≤1.2 | 1.00 / 1.58 | 0.94 / 1.28 | 1.01 / 1.58 |
| 截断 | 0 | 0 | 0 | 0 |
| 缓存开/关一致 | 100% | 14/14 | 22/22 | 6/6 |

与基线相比只改了 3 条谱的 chosen（都是变好）：B `state_VII` → `N-nested2-Qb`（−613.8863 = oracle 最优）、B/D `bio-ID0001` → `P-par2-W`（−4655.921 = oracle 最优）；A 逐条不变。L1 池均值 21.1（B 21.0→21.0）、A 20.1 基本不变。

### 10.2 还差什么

- **质量门槛全部达标**（B 必须用 policy 参考，或接受 ideal 下 `state_IV` 的 0.95 / 0.05 归因）；A 无回归。
- **时间门槛仍不过**：A 1.08×（基线 1.04×）、D 1.06×（基线 0.86×；D 只有 6 条，`state-III` 的 L1 在同机并行下从 21.6 s 跳到 34.9 s，均值噪声大）；B 0.87×。逐条看，L0 增加是确定性的（+1.8～+6.4 s），L1 不变。
- **`l0_false_kill` 仍超 2%**（A 6.4% / B 3.2% / D 2.4%），但均不在 ΔBIC≤6 带内（否则已经是 silent）——建议把指标改成「ΔBIC≤6 带内没进 L1」或保留「整族全灭=0」硬条件（Q14）。
- **family_bias NA 在 B 仍 1.80**：NA 便宜、oracle 可采纳占比低而 L1 覆盖多；属偏置提示而非错选。

### 10.3 可选的三条路（需拍板）

| 路线 | 做法 | 代价/风险 |
|---|---|---|
| R1 质量优先、时间改判 | `NA=4,P=8` 落默认 + 以 `oracle_policy` 作门槛参考；时间闸改为「均值 ≤1.1× 且绝对 ≤60 s、p90 ≤1.6×」 | 需要改规格 §10.2；A 墙钟 56 s 仍 ≤60 |
| R2 质量优先、继续压时间 | 同 R1 的 L0 规则，再从 L1 池/起点省时：把 L1 均值 21 → ≤17（约 −6 s）或 L1 用 L0 解热启动（大改，破坏 L1=生产同参前提） | 需要新一轮 Q6 式标定（CAP/TOP_N 再收紧），有召回回退风险 |
| R3 只止血不改闸 | 只加 `NA=4`（修 `state_VII`，L0 +0.2～1.1 s，B silent 1/recall 0.90），`bio-ID0001` 作为域外已知局限记录 | 不满足 B≥0.98 与 D=0 |

推荐：**R1**（质量已可交付，时间与 prod 同量级：B 更快、A/D 慢 6–8%），并把 R2 的「L1 池收紧」作为后续单独实验（不与 R1 混改）。

## 11. R1 落默认（2026-12-30 晚，最终态）

按用户拍板的 **R1** 落地（不是实验开关，是默认值）：

| 项 | 落地内容 |
|---|---|
| L0 按族起点 | `fit_sched.SCHED_L0_STARTS_FAM_DEFAULT = {'NA': 4, 'P': 8}`；`params()['l0_starts_fam']` 默认即此；env `SCHED_L0_STARTS_FAM` 可覆盖，显式空串关闭（回全 3 起点） |
| L0 墙钟闸 | `PER_PT 0.40→0.50`、`MAX 50→80`（`min(80, max(25, 0.50*n))`），保证按族起点后不截断；env `SCHED_L0_TIME_BUDGET_PER_PT/_MIN/_MAX` 可调 |
| 门槛参考档 | `sched_eval --oracle-key` 默认 `auto`：有 `oracle_policy`（保留 C4、只关前瞻）用它，否则退回 `oracle`；`oracle` 保留为理想上界 |
| 时间闸（§10.2） | 改为 **均值 ≤1.1× 现 AUTO 且绝对均值 ≤60 s**；per-tag p90（1.58/1.28/1.61）仅作观察、不当硬闸 |
| 产物 | 主表 `sched_eval_{moo3,real22,stress}.json` 已按新默认重生成；旧基线留档 `*_pre_r1.json`；R1 无缓存表 `*_fam_uncached.json`（A/B）与 `sched_eval_stress_r1_uncached.json`（D 配对 prod+sched） |

### 11.1 R1 最终指标（主表，`oracle_key=auto` → policy）

| 指标 | 门槛 | A moo3 | B real22 | D stress |
|---|---|---:|---:|---:|
| silent_miss | 0 | 0/14 | **0/20** | **0/6** |
| admissible_recall | A=1；B≥0.98 | 1.000 | **1.000**（20/20） | 1.000（6/6） |
| regret_bic 中位 / 最大 | ≤2 / ≤6 | 0 / 4.36 | 0 / **5.93** | 0 / 0.61 |
| 0-regret 条数 | — | 12/14 | 15/20 | 5/6 |
| L0 均值（无缓存） | — | 22.1 s | 20.0 s | 21.2 s |
| 墙钟均值 sched vs prod | 均值 ≤1.1× 且 ≤60 s | 55.7 vs 51.8 = **1.08×** | 46.8 vs 54.0 = **0.87×** | 59.4 vs 59.7 = **1.00×** |
| per-tag 比值 中位 / p90 / max | （观察） | 1.00 / 1.58 / 2.29 | 0.94 / 1.28 / 1.49 | 0.93 / 1.61 / 1.61 |
| 起点数 actual（prod→sched） | ≤1.0× | 24.6→20.1 | 26.6→20.5 | 25.8→20.2 |
| 截断 | 0 | 0 | 0 | 0 |
| 缓存开/关一致 | 100% | 14/14 | 22/22 | 6/6 |

- 注：B 的 `regret_known_bic_max` 仍显示 26.11——那是 ideal oracle 的 `X-RSER-K3-ZARC-W`（生产 C4 不可达）；门槛用的 `regret_bic`（policy 参考）是 5.93。
- `l0_false_kill`：A 64/1064=6.0%、B 45/1672=2.7%、D 10/456=2.2%，仍高于 2% 但均不在 ΔBIC≤6 带内；Q14 未定（口径问题）。
- `family_bias`：A 1.26/0.90/0.72/1.11、B 1.07/**1.70**/0.72/0.97、D 1.08/1.49/0.81/0.97（NA 在 B 仍偏高，偏置提示）。
- 与 prod 对照（chosen BIC）：B 更优 6 条、更差 2 条（5.93、0.61）、相同 12 条（另 2 条双方 `None`）；D 更差 1 条（0.61）、相同 5 条；A 更优 5、更差 1（0.63）、相同 8。
- 测试：`tests/run_all.py --api --fuzz --real` = **181 通过，0 失败**（新增 `test_oracle_key_auto_prefers_policy`；`test_l0_starts_fam_env_and_override` 与 `test_l0_seed_and_time_budget` 按 R1 默认值更新）。

### 11.2 下一步

门槛按 R1 口径已过：可开工 **P3 `BMDRT_SCHED=shadow` 接线**（`fit_route.py` 在 AUTO 跑完后追加调度影子，只写 `route['shadow_sched']`），及 `export_data` coverage 注、`docs` 更新；`Q14`（false-kill 口径）与 C4 规则回看仍待办。
