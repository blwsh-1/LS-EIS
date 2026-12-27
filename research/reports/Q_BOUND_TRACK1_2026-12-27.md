# Track 1：V 族 Q 下界包络修正（0.3 → 1.0）与全量回归

- 日期：2026-12-27
- 改动文件：`app/panel/fit_models.py`
  - 新增 `_v_q_lo_exp()`：默认返回 `1.0`；`BMDRT_V_Q_ENV_EXP=0.3` 可回旧口径做 A/B；
  - `_register_vk._bounds`：`lo_Q = tau_lo ** q_exp / r_max`（原 `** 0.3`）。
  - 数学依据：Q = τ^n / R，τ<1 时 τ^n 关于 n∈[0.3,1] 在 n=1 取最小，
    故全 n 包络下界是 `tau_lo / r_max`（与 `_register_rc` 同口径），旧版 0.3
    把高 n 快弧的下界抬高 1–2 个数量级，连窗内峰位的合法弧都挡。
- 未改：X 族 `x_family.py:158`（不在 AUTO 默认池，另行评估）、`fit_core.log_bound`
  2% log 区间贴界阈值、P/N 族静态 bounds、其他门控。

## 1. 单测

- 新增 `tests/test_v_q_bound.py`（默认公式 / env 回滚 / S007 真值余量），已注册进
  `tests/run_all.py` core。
- `python tests/run_all.py`：**117 通过，0 失败**（81.3s）。

## 2. 205 条 A/B（同代码仅 Q 口径不同；AUTO 全走 `models=['AUTO']`）

数据：`research/synth_bank/q_bound_ab_old.json`（`q_env=0.3`）与
`q_bound_ab_new.json`（默认 1.0），对比见 `q_bound_ab_diff.json`；
脚本 `research/tools/q_bound_ab_eval.py` / `q_bound_ab_compare.py`；
两臂各 205 条、0 失败、墙钟约 1074s / 1071s（5 进程）。

| 语料 | 条数 | chosen 变 | state 变 | admissible 变 | rwp 变 |
|---|---|---|---|---|---|
| synth140 | 140 | 2 | 1 | 14 | 2 |
| gaps20 | 20 | 1 | 0 | 5 | 1 |
| real45 | 45 | 0 | 0 | 6 | 0 |

- 未变的 202 条 Rwp 逐位一致（`same_rwp_max_abs_diff = 0.0`）。
- 状态转移：仅 `B→A` 1 条（S007），无任何 `A/B→C` 退化。

### chosen 变化明细（共 3 条）

1. `S007_K1_v6`（synth140, K1）：`P-arcRL1` B 0.40932% → **`V-K1-ZARC` A 0.41145%**
   （V-K1 BIC -1405.7 vs P-arcRL1 -1402.2；旧例的 Q 贴界硬门消失，首轮即可采纳）。
2. `S029_K3_v8`（synth140, K3）：`P-3arcRL` A 0.35462% → **`V-K3-ZARC` A 0.35470%**
   （V-K3 BIC -938.0 vs P-3arcRL -933.6；旧版 V-K3 Rwp 0.4479% 是 Q 下界卡住造成的局部解）。
3. `G03_p33`（gaps20）：`P-arcRL` B 0.41045% → **`V-K2-RC-ZARC` B 0.41046%**
   （BIC -1396.68 vs -1387.08，改善 9.6；G03 真值是 `R+(C|R)+(R|W)`，新模型的
   理想 RC 弧 + n≈0.5 的 CPE 弧更接近真值；Rwp 基本不变）。

### 命中率口径（synth140）

| 指标 | old | new |
|---|---|---|
| V 真值（K1/K2/K3/K1W/K1L, n=50）判到 P 族 | 3（S007,S029,S030） | **1（S030）** |
| 干净子集 V 真值（n=48）判到 P 族 | 1 | 1（S030） |
| 干净子集 V 等价族（n=58）判到 P 族 | 2 | 2（S030,S084） |
| V 真值被判到 V 族/T16 | 46 / 1 | **48 / 1** |
| P 真值族分布（7 电路 n=70） | P53/N1/T17 8/V8 | 完全不变 |

### real45 说明

- 45 条真实谱 chosen/state/rwp 全不变；仅 6 条 admissible 列表变化：
  - 5 条 2EMC 系移除 `V-K1-ZARC-W`（新 bounds 下该候选拟合变差：如 150mA
    Rwp 27.68→36.35%，触发 Q 贴界/CPE 指数贴界/R1 贴下界，属垃圾候选被剔除）；
  - 1 条 `z24564758:...` 新增 `V-K1-ZARC / V-K1-ZARC-W` admissible（chosen 仍
    `N-nested1-Wo` C，未影响判决）。

## 3. AUTO_REAL（D6）45 条复核

- 旧 bound 存档：`research/synth_bank/auto_real_gate_recheck_oldbound_20261225.json`；
  新结果：`research/synth_bank/auto_real_gate_recheck_newbound_20261227.json`（原 tracked 基线 `auto_real_gate_recheck.json` 原样保留）。
- 对比旧存档：只有 2 条 chosen/state 不同：
  `z15528138:RECIRCULATE_cell_01_2Arms_072_cycles / _970_CYCLES`
  `P-RW A 90.98% → None C`。**归因核实**：这两条是 convert.py 修列偏移后重导
  数据造成，与 Q 下界无关（旧口径 A/B 臂在现数据上同样为 `None C`）。
- 因此 Q 下界修正对 AUTO_REAL 45 条 **zero chosen/state/rwp 变化**。
- AUTO vs AUTO_REAL 一致性复核：现数据 45 条 chosen/state 差异 **0**。

## 4. 遗留 / 注意

- Track 2 未做（S030、S084 的弱可辨识替代；`N-nested1-Wo` 早停未跑；P 替代告警降 B）。
- `X-*` 族仍是 `tau_lo**0.3`（不进默认 AUTO 池）；`ext` 语料如需一致再单独回归。
- 本报告依据 A/B 快照 `q_bound_ab_old/new.json`；两臂均 0 error。
