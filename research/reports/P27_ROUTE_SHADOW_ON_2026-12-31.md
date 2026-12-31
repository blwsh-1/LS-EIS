# P27：BMDRT_SCHED=on 实跑与影子对照（2026-12-31）

## 1. 做法

经真实入口 `fit_spectrum(models=['AUTO'])`（不走 `fit_spectrum_sched` 直调），对三组数据逐条跑两次：

1. `BMDRT_SCHED=shadow`：AUTO 正常跑 → 同调用内再跑调度影子，影子写入 `dec['route']['shadow_sched']`；
2. `BMDRT_SCHED=on`：同一谱再跑一次，结论直接来自调度器。

每次调用前 `fit_cache.reset()` 且 `BMDRT_FIT_CACHE_DIR=''`（无缓存）。工具：`research/tools/sched_route_pilot.py`；结果：`research/synth_bank/sched_route_{moo3,real22,stress}.json`。

## 2. 结论

- **接线无偏差**：`on` 与影子 `shadow_sched` 在 42/42 条上逐位一致（chosen / state / BIC，|ΔBIC|≤1e-6）；`on` 与规范表 `sched_eval_*.json` 的 `sched` 也 42/42 一致（含 L0 默认墙钟闸，无截断）。
- **影子无异常**：`shadow_errors=0`，`shadow_sched` 17 个字段齐（`mode/chosen/state/bic/rwp_w/l1_pool/promoted/n_l0/n_l0_failed/truncated/l0_elapsed_s/l1_elapsed_s/total_s/params/coverage/prod/same_chosen/bic_delta`）。
- **切 on 后的可见变化**：42 条中 2 条双方 `chosen=None`（RECIRCULATE），40 条可比较 → **15 条结论改变**（37.5%）：11 条 BIC 变好、4 条变差；变差幅度 +0.61 / +0.61 / +0.64 / +5.92，全部在 ΔBIC≤6 带内；最大改善 −610.04。
- **状态跟随**：15 条改变里 6 条 `state` 也变（A↔B↔C），示例：`state_I_25C08` B→A（−610.04，`P-arcRL → V-K4-ZARC-L`）；`MoO3-环氧化-1.1V` C→A（−166.47）；`MoO3-OER-0.8V` A→C（+0.64，唯一变的 A 态被换成 C 态）。

## 3. 分数据集

| 指标 | A moo3 | B real22 | D stress |
|---|---:|---:|---:|
| 可比较条数 / 有 changed | 14 / **6** | 20 / **8** | 6 / **1** |
| 变好 / 变差 | 5 / 1 | 6 / 2 | 0 / 1 |
| 最大改善（BIC 差） | −241.74 | −610.04 | — |
| 最大变差 | +0.64 | +5.92 | +0.61 |
| state 改变条数 | 4 | 2 | 0 |
| `on == shadow_sched` | 14/14 | 22/22 | 6/6 |
| 截断（shadow / on） | 0 / 0 | 0 / 0 | 0 / 0 |
| on 墙钟均值（s） | 54.7 | 46.2 | 52.5 |
| shadow 墙钟均值（s） | 93.5 | 80.9 | 83.0 |
| shadow/on 倍数 | 1.71× | 1.75× | 1.58× |
| L0 均值（s） | 22.0 | 19.6 | 18.7 |
| L1 均值（s） | 21.4 | 11.7 | 13.0 |

shadow 墙钟减去 L0/L1 后的剩余（≈prod 段 + 衔接）均值 50.1 / 49.6 / 51.4 s，即**观察期开 shadow 的代价 ≈1.6–1.8× 单次 on**。

## 4. 15 条结论变化明细（prod → on）

| 数据 | 谱 | prod 选中 | on 选中 | ΔBIC | state |
|---|---|---|---|---:|---|
| moo3 | MoO3-OER-1.2V | P-3branch | X-QSER-K2-ZARC-Ws | −8.15 | B→B |
| moo3 | MoO3-OER-0.8V | N-nested2-R | V-K2-ZARC-Wo | +0.64 | **A→C** |
| moo3 | MoO3-OER-1.1V | P-3branch | X-QSER-K2-ZARC-Ws | −241.74 | **C→B** |
| moo3 | MoO3-环氧化-1.1V | V-K1-ZARC-W | X-QSER-K2-ZARC-Ws | −166.47 | **C→A** |
| moo3 | MoO3-环氧化-1.2V | P-3branch | X-QSER-K2-ZARC-Ws | −6.66 | B→B |
| moo3 | MoO3-环氧化-0.8V | X-QSER-K1-ZARC-W | V-K1-ZARC-Ws | −27.32 | **C→A** |
| real22 | state_III_45C02 | V-K1-ZARC-W | V-K1-RC | +5.92 | C→C |
| real22 | state_IV_35C02 | V-K1-ZARC-W | V-K2-ZARC-Wo | −37.23 | C→C |
| real22 | state_I_25C08 | P-arcRL | V-K4-ZARC-L | −610.04 | **B→A** |
| real22 | state_III_25C01 | V-K1-ZARC-W | V-K2-ZARC-W | −10.64 | **C→B** |
| real22 | state_VII_25C07 | V-K1-ZARC-W | N-nested2-Qb | −41.73 | C→C |
| real22 | state_IX_35C01 | T16_bmdrt_nested2 | V-K2-ZARC-W | −52.08 | C→C |
| real22 | state_V_25C02 | V-K1-ZARC-W | V-K2-ZARC-W | −51.52 | C→C |
| real22 | INRIM_Brand1_10F_3 | N-nested1-Wo | V-K1-ZARC-Wo | +0.61 | C→C |
| stress | EDLC-0.30V | N-nested1-Wo | V-K1-ZARC-Wo | +0.61 | C→C |

## 5. 接线产物审计（42/42）

- `route.policy='sched'`、`route.sched_mode='on'`；
- `coverage.stage='l0+l1'`、`coverage.claim` 非空，`export_data._coverage_claim` 列与之逐字一致；
- `route.final_selected == chosen`，`reason` 以「调度路由：」开头；
- 默认 `BMDRT_SCHED=off` 未改动，生产行为不变。

## 6. 验证与测试

- `runtime/python.exe tests/run_all.py`（core）＝ **180 通过，0 失败**（150.4 s，含新增 `tests/test_sched_route_pilot.py` 1 项）。本轮只新增研究工具与测试，未改生产代码；默认 `BMDRT_SCHED=off` 不变。

## 7. 遗留

- 15 条变化中 4 条变差（最大 +5.92）：是否接受属产品判断。变差最大的是 `state_III_45C02`，prod 选中 `V-K1-ZARC-W`（C 态）→ on 选 `V-K1-RC`（C 态，+5.92）；另一个 `MoO3-OER-0.8V` 由 A 态降为 C 态（+0.64），是 `state` 语义上最明显的一次回退。
- 建议：真实流量继续 `shadow` 观察一段时间（成本 ~1.6–1.8×），重点看 `same_chosen=False` 样本里是否出现 `state` 降级或 ΔBIC>6 的条目，再决定 `on`。
