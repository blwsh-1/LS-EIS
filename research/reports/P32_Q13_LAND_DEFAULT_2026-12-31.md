# P32：Q13 落默认（C4 0.9995 + strict）与三张主表重跑（2026-12-31）

## 1. 这次改了什么（默认行为）

| 项 | 旧默认 | 新默认 | 回滚开关 |
|---|---|---|---|
| `PRUNE_CORR`（`app/panel/fit_models.py`） | 0.995 | **0.9995** | `BMDRT_PRUNE_CORR=0.995` |
| C4 剪枝条件（`fit_pipeline._prune_strict()`） | `kk >= 2`（同 K 也剪） | **strict：`kk > 触发K`**（只剪严格更高 K） | `BMDRT_PRUNE_STRICT=0/false/no/off` |

- 触发侧保持不变：`kk >= 2` 且 `max_corr >= 阈值` 才记 `skip_after`；消费侧 `_c4_skip_hit()` 按 strict 判定。
- `oracle`（C4 关）路径不受影响；`oracle_policy`（保留 C4、只关 BIC 前瞻）口径随新规则一起变，本次同批重跑。
- `tests/test_c4_prune.py` 同步改写：默认断言 0.9995 + strict、env 回滚旧口径、桩端到端覆盖 0.9991/0.9997 两档与同 K `-L` 变体。
- `research/tools/c4_holdout_probe.py` 的 `base` 变体改为显式旧口径（0.995 + strict=0），`q13` 改用默认值（原先 q13 靠 env 显式开，现在默认即 q13）。
- 核心测试 `tests/run_all.py`：**193 通过，0 失败**（140.8 s）。

## 2. 三张主表重跑（`sched_eval_{moo3,real22,stress}.json`）

任务 `prod,sched,oracle_policy`（`--resume` 保留不变的 `oracle`）；缓存开，数值口径。42 条全部成功、0 截断、0 失败。

| 指标 | A moo3 (14) | B real22 (22) | D stress (6) |
|---|---:|---:|---:|
| silent_miss | 0 | 0 | 0 |
| admissible_recall | 1.000 (n=14) | 1.000 (n=20，另 2 条 RECIRCULATE 无 oracle 可采纳) | 1.000 (n=6) |
| regret_bic max | 4.36 | 5.93 | 0.61 |
| 带内误杀 `l0_false_kill_band` | 0 | 1（`z15422339:ID30`，与基线同） | 0 |
| 状态分布 A/B/C | 4 / 8 / 2 | 6 / 2 / 14 | 0 / 0 / 6 |
| family_bias V/NA/P/X | 1.10 / 0.96 / 0.76 / 1.19 | 1.01 / 1.77 / 0.75 / 0.99 | 1.00 / 1.54 / 0.84 / 1.00 |

- 与 `sched_eval_*_q13.json`（实验变体实跑）逐条对照：**42/42 chosen 与 BIC 完全一致**，说明默认落地没有引入偏差。
- 唯一改判：real22 `z3633835:EIS_state_IV_35C02__first`
  - chosen `V-K2-ZARC-Wo`（−920.60） → **`X-RSER-K3-ZARC-W`（−946.7108）**，`rwp_w 2.1983`，state 仍为 **C**；
  - `oracle_policy.best_admissible` 同步变为 `X-RSER-K3-ZARC-W`（−946.7108）；
  - 其余 41 条 chosen/BIC/state 逐位不变。
- 质量门槛（silent / recall / regret / 带内误杀）与基线一致，全部通过。

## 3. 无缓存计时表（`sched_eval_{moo3,real22,stress}_uncached.json`）

`BMDRT_FIT_CACHE_DIR=` 空值关闭磁盘缓存，`prod,sched` 重跑，6 并发：

| | A R1 基线 | A 本次 | B R1 基线 | B 本次 | D R1 基线 | D 本次 |
|---|---:|---:|---:|---:|---:|---:|
| prod 均值 wall s | — | 50.0 | — | 50.1 | — | 60.5 |
| sched 均值 wall s | 55.7 | **56.3** | 46.8 | **47.3** | 59.4 | **60.1** |
| sched/prod | 1.08× | **1.12×** | 0.87× | **0.95×** | 1.00× | **0.99×** |
| 实际拟合均值 prod / sched | — | 24.6 / 20.5 | — | 27.1 / 21.3 | — | 26.2 / 21.0 |
| L0 均值 s | 22.1 | 21.7 | 20.0 | 19.5 | 21.2 | 20.8 |
| prod/sched chosen 一致 | — | 8/14 | — | 14/22 | — | 5/6 |

（R1 报告只单列了 sched 均值与比值；由 55.7/46.8/59.4 与 1.08/0.87/1.00 反推 prod 基线约 51.6/53.8/59.4 s。本次 prod 50.0/50.1/60.5，可见同一台机跨批次 prod 本身有 ~10% 漂移。）

**时间闸（≤1.1× 且均值 ≤60 s）**：B 两项都过（0.95×、47.3 s）；D 比值过（0.99×）但绝对值 60.1 s 压线超 0.1 s；A 绝对值过（56.3 s）但比值 1.12× 超 0.02。结合同批 prod 漂移（A prod 50.0 vs 反推基线 51.6）和 L0 未改代码仍从 22.1→21.7 s，这两处超线都在单次测量噪声量级，不能据此判定回退，也不宣称已稳过；如需敲定，应在同机再配对测 2–3 轮取中位。质量面无争议：Q13 增加的只是 23 条谱各 +1～2 次 L1 拟合（+1.1～1.8 s/谱，见 P31）。

## 4. 文件

| 文件 | 改动 |
|---|---|
| `app/panel/fit_models.py` | `PRUNE_CORR = 0.9995`（注释注明回滚开关） |
| `app/panel/fit_pipeline.py` | `_prune_strict()` 默认 True（env 0/false/no/off 回滚）；`_prune_corr()`/注释同步 |
| `tests/test_c4_prune.py` | 按新默认改写（默认 0.9995+strict、回滚 env、桩端到端） |
| `research/tools/c4_holdout_probe.py` | `base` 显式旧口径、`q13` 用默认；docstring 同步 |
| `research/synth_bank/sched_eval_{moo3,real22,stress}.json` | 三张主表重跑（prod/sched/oracle_policy，oracle 复用） |
| `research/synth_bank/sched_eval_{moo3,real22,stress}_uncached.json` | 无缓存 prod/sched 计时重跑 |
| `research/reports/P32_Q13_LAND_DEFAULT_2026-12-31.md` | 本报告 |

复现：

```
runtime\\python.exe tests\\run_all.py
runtime\\python.exe research\\tools\\sched_eval.py --dataset real22 --tasks prod,sched,oracle_policy --resume
set BMDRT_FIT_CACHE_DIR=& runtime\\python.exe research\\tools\\sched_eval.py --dataset real22 --tasks prod,sched --out research\\synth_bank\\sched_eval_real22_uncached.json
```


## 补记（2027-01-01，P37 三轮复测）

前文「A 比值 1.12×、D 60.1 s 属单次测量噪声」的判断被三轮配对复测修正：A 比值 3 轮 1.076/1.120/1.127（中位 1.120）、D 60.7 s，均稳定复现；
A 的超标由 moo3 3 条离群谱（sched L1 池更大）贡献，其中 2 条 sched 换来质量提升（`MoO3-OER-1.1V` C→B −241.7 BIC）。详见 `P37_Q14_C4_TIMING_RETEST_2027-01-01.md`。
