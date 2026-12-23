# 真实 22 条谱：P9 vs 原始基线 逐谱模型选择变化

数据来源：`research/synth_bank/route_auto_real22_p9.json`（P9，policy=`p9_v1`）与
`research/synth_bank/route_auto_real22.json`（基线，policy=`fingerprint_v3`）；
另附同日回滚 A/B `route_auto_real22_p9_rollback_ab.json`（`BMDRT_ROUTE_P9=0`，应逐条等同于基线）。

## 1. 总览

| 项 | 基线 fingerprint_v3 | P9 p9_v1 |
|---|---|---|
| 条数 | 22 | 22 |
| 判决与基线一致 | - | 22 / 22 |
| 状态一致 | - | 22 / 22 |
| 扩池条数 | 22 | 22 |
| 早停条数 | n/a | 0 |
| 状态分布 | {"A": 8, "C": 10, "B": 4} | {"A": 8, "C": 10, "B": 4} |
| Σ 耗时 | 897.5 s | 1576.1 s |
| 拟合调用 actual | （基线未记 n_fits，仅 secs） | 520 |
| reuse_hits / cache_hits | - | 438 / 0 |
| selected_from first/batch1/batch2 | - | 13 / 9 / 0 |
| decide_why 分布 | - | {"rwp": 12, "hard": 10} |
| 回滚 A/B 与 P9 同判 | - | 22 / 22 |

- 结论：`模型判决 22/22 与基线相同`；`状态 22/22 相同`；`Δrwp 最大绝对值 0.0000`。
- `decide_why` 全部为 `hard`（首轮 A/B 但残差否决或状态 C/D 不可采纳）或 `rwp`（首轮 rwp 超 `1.40·noise` 或 0.5 地板），**没有一条走 `stop`**，即真实谱全部扩池到二档 20 核心池（Stage B 批一 16 = 核心 13 + 哨兵 3，批二 4；首轮候选 3–7 个并入批一并逐条复用于批二）。
- `early_stop=0`：真实谱无一早停；符合 P9 冻结口径（真实数据不启用早停）。Stage B 后 22/22 仍为 `full_pool / search_complete=True`，哨兵 3 个均已在批一跑过。

## 2. 逐谱对照（22 条）

| # | tag | 基线 chosen | 基线 state | 基线 rwp | P9 chosen | P9 state | P9 rwp | P9 首轮 state/rwp | decide_why | 扩池 | 早停 | selected_from | P9 secs | 基线 secs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | MoO3-OER-1.3V | N-nested1-Ws | A | 2.1922 | N-nested1-Ws | A | 2.1922 | A / 2.3113 | rwp | Y | N | batch1 | 75.1 | 38.7 |
| 2 | MoO3-OER-1.0V | P-arcLpar | C | 2.7335 | P-arcLpar | C | 2.7335 | C / 3.4035 | hard | Y | N | batch1 | 79.5 | 43.7 |
| 3 | MoO3-OER-1.2V | V-K2-ZARC | B | 1.3316 | V-K2-ZARC | B | 1.3316 | A / 1.3316 | rwp | Y | N | first | 90.0 | 45.6 |
| 4 | MoO3-OER-1.1V | V-K1-ZARC-W | C | 1.6229 | V-K1-ZARC-W | C | 1.6229 | C / 1.5882 | hard | Y | N | batch1 | 96.5 | 51.9 |
| 5 | MoO3-环氧化-1V | P-arcLpar | C | 3.3475 | P-arcLpar | C | 3.3475 | C / 4.3543 | hard | Y | N | batch1 | 98.8 | 50.2 |
| 6 | MoO3-OER-0.8V | P-arcRL-mix | A | 1.0180 | P-arcRL-mix | A | 1.0180 | A / 2.6597 | rwp | Y | N | batch1 | 105.3 | 56.1 |
| 7 | MoO3-OER-0.9V | P-2arc-LR | C | 1.2007 | P-2arc-LR | C | 1.2007 | C / 3.6544 | hard | Y | N | batch1 | 111.0 | 60.7 |
| 8 | MoO3-环氧化-0.7V | P-par2-W | C | 4.1047 | P-par2-W | C | 4.1047 | C / - | hard | Y | N | batch1 | 76.2 | 44.8 |
| 9 | 2EMC1-1_5mA | P-RW | C | 30.1131 | P-RW | C | 30.1131 | C / 30.1131 | hard | Y | N | first | 50.8 | 25.2 |
| 10 | MoO3-环氧化-1.2V | P-3branch | B | 1.2267 | P-3branch | B | 1.2267 | A / 1.3335 | rwp | Y | N | batch1 | 66.7 | 36.3 |
| 11 | MoO3-环氧化-1.3V | V-K1-ZARC-W | B | 1.7799 | V-K1-ZARC-W | B | 1.7799 | A / 1.7799 | rwp | Y | N | first | 69.0 | 37.5 |
| 12 | MoO3-环氧化-0.9V | V-K2-ZARC | B | 2.2787 | V-K2-ZARC | B | 2.2787 | A / 2.2787 | rwp | Y | N | first | 84.8 | 41.1 |
| 13 | MoO3-环氧化-0.8V | V-K1-ZARC-W | C | 2.1196 | V-K1-ZARC-W | C | 2.1196 | C / 2.1196 | hard | Y | N | first | 102.5 | 57.1 |
| 14 | MoO3-环氧化-1.1V | V-K1-ZARC-W | C | 1.9735 | V-K1-ZARC-W | C | 1.9735 | C / 2.7207 | hard | Y | N | batch1 | 88.3 | 47.6 |
| 15 | 2EMC1-1_150mA | V-K1-ZARC-L | A | 7.5044 | V-K1-ZARC-L | A | 7.5044 | A / 7.5044 | rwp | Y | N | first | 45.7 | 30.7 |
| 16 | 2EMC1-1_200mA | V-K1-ZARC-L | C | 8.5427 | V-K1-ZARC-L | C | 8.5427 | C / 8.5427 | hard | Y | N | first | 39.1 | 27.5 |
| 17 | 2EMC1-1_100mA | V-K1-ZARC-L | A | 6.5815 | V-K1-ZARC-L | A | 6.5815 | A / 6.5815 | rwp | Y | N | first | 57.5 | 32.8 |
| 18 | 2EMC1-1_350mA | V-K1-ZARC-L | A | 8.4133 | V-K1-ZARC-L | A | 8.4133 | A / 8.4133 | rwp | Y | N | first | 48.4 | 34.9 |
| 19 | 2EMC1-1_670mA | V-K1-ZARC-L | A | 13.1044 | V-K1-ZARC-L | A | 13.1044 | A / 13.1044 | rwp | Y | N | first | 40.3 | 27.2 |
| 20 | 2EMC1-1_500mA | V-K1-ZARC-L | A | 10.6385 | V-K1-ZARC-L | A | 10.6385 | A / 10.6385 | rwp | Y | N | first | 48.0 | 35.2 |
| 21 | 2EMC1-1_750mA | V-K1-ZARC-L | A | 17.4907 | V-K1-ZARC-L | A | 17.4907 | A / 17.4907 | rwp | Y | N | first | 20.9 | 23.7 |
| 22 | 2EMC1-1_50mA | V-K1-ZARC-L | C | 7.5052 | V-K1-ZARC-L | C | 7.5052 | C / 7.5052 | hard | Y | N | first | 81.5 | 48.6 |

## 3. 首轮池与模型迁移

| # | tag | 首轮池 | 首轮 state | 首轮 rwp | noise_est(5点) | noise_d2(旧) | 阈值 | k_mult | 扩池 N | b1/b2 | b1_ran/b2_ran | actual | reuse |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | MoO3-OER-1.3V | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC+V-K1-ZARC-W+P-RW | A | 2.3113 | 0.0440 | 0.0880 | 0.500 | 1.40 | 23 | 20/3 | 15/3 | 23 | 20 |
| 2 | MoO3-OER-1.0V | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC | C | 3.4035 | 0.0370 | 0.1600 | 0.500 | 1.40 | 23 | 19/4 | 16/4 | 23 | 19 |
| 3 | MoO3-OER-1.2V | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC | A | 1.3316 | 0.0380 | 0.0870 | 0.500 | 1.40 | 23 | 19/4 | 16/4 | 23 | 19 |
| 4 | MoO3-OER-1.1V | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC | C | 1.5882 | 0.0360 | 0.1070 | 0.500 | 1.40 | 23 | 19/4 | 16/4 | 23 | 19 |
| 5 | MoO3-环氧化-1V | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC | C | 4.3543 | 0.1640 | 0.3070 | 0.500 | 1.40 | 23 | 19/4 | 16/4 | 23 | 19 |
| 6 | MoO3-OER-0.8V | V-K1-ZARC+V-K1-ZARC-W+P-RW | A | 2.6597 | 0.0280 | 0.7270 | 0.500 | 1.40 | 21 | 18/3 | 15/3 | 21 | 18 |
| 7 | MoO3-OER-0.9V | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC | C | 3.6544 | 0.0290 | 0.3830 | 0.500 | 1.40 | 23 | 19/4 | 16/4 | 23 | 19 |
| 8 | MoO3-环氧化-0.7V | V-K1-ZARC | C | - | 0.1350 | 1.0530 | 0.500 | 1.40 | 21 | 17/4 | 16/4 | 21 | 17 |
| 9 | 2EMC1-1_5mA | V-K1-ZARC+V-K1-ZARC-W+P-RW+V-K1-ZARC-L+V-K2-ZARC-L+V-K3-ZARC-L | C | 30.1131 | 0.2680 | 0.5400 | 0.500 | 1.40 | 24 | 21/3 | 15/3 | 24 | 21 |
| 10 | MoO3-环氧化-1.2V | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC | A | 1.3335 | 0.0450 | 0.0930 | 0.500 | 1.40 | 23 | 19/4 | 16/4 | 23 | 19 |
| 11 | MoO3-环氧化-1.3V | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC+V-K1-ZARC-W+P-RW | A | 1.7799 | 0.0570 | 0.0810 | 0.500 | 1.40 | 23 | 20/3 | 15/3 | 23 | 20 |
| 12 | MoO3-环氧化-0.9V | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC | A | 2.2787 | 0.1080 | 0.3970 | 0.500 | 1.40 | 23 | 19/4 | 16/4 | 23 | 19 |
| 13 | MoO3-环氧化-0.8V | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC+V-K1-ZARC-W+P-RW | C | 2.1196 | 0.0520 | 0.6070 | 0.500 | 1.40 | 23 | 20/3 | 15/3 | 23 | 20 |
| 14 | MoO3-环氧化-1.1V | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC | C | 2.7207 | 0.0530 | 0.1010 | 0.500 | 1.40 | 23 | 19/4 | 16/4 | 23 | 19 |
| 15 | 2EMC1-1_150mA | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC+V-K1-ZARC-L+V-K2-ZARC-L+V-K3-ZARC-L+P-arcRL+P-3arcRL | A | 7.5044 | 0.7040 | 1.0070 | 0.986 | 1.40 | 26 | 22/4 | 14/4 | 26 | 22 |
| 16 | 2EMC1-1_200mA | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC+V-K1-ZARC-L+V-K2-ZARC-L+V-K3-ZARC-L+P-arcRL+P-3arcRL | C | 8.5427 | 0.6280 | 1.0530 | 0.879 | 1.40 | 26 | 22/4 | 14/4 | 26 | 22 |
| 17 | 2EMC1-1_100mA | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC+V-K1-ZARC-L+V-K2-ZARC-L+V-K3-ZARC-L | A | 6.5815 | 1.0090 | 1.2010 | 1.413 | 1.40 | 26 | 22/4 | 16/4 | 26 | 22 |
| 18 | 2EMC1-1_350mA | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC+V-K1-ZARC-L+V-K2-ZARC-L+V-K3-ZARC-L+P-arcRL+P-3arcRL | A | 8.4133 | 1.1560 | 1.8420 | 1.618 | 1.40 | 26 | 22/4 | 14/4 | 26 | 22 |
| 19 | 2EMC1-1_670mA | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC+V-K1-ZARC-L+V-K2-ZARC-L+V-K3-ZARC-L+P-arcRL+P-3arcRL | A | 13.1044 | 0.8800 | 2.2250 | 1.232 | 1.40 | 26 | 22/4 | 14/4 | 24 | 20 |
| 20 | 2EMC1-1_500mA | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC+V-K1-ZARC-L+V-K2-ZARC-L+V-K3-ZARC-L+P-arcRL+P-3arcRL | A | 10.6385 | 0.7510 | 1.5710 | 1.051 | 1.40 | 26 | 22/4 | 14/4 | 23 | 19 |
| 21 | 2EMC1-1_750mA | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC+V-K1-ZARC-L+V-K2-ZARC-L+V-K3-ZARC-L+P-arcRL+P-3arcRL | A | 17.4907 | 2.1880 | 3.4850 | 3.063 | 1.40 | 26 | 22/4 | 14/4 | 24 | 20 |
| 22 | 2EMC1-1_50mA | V-K1-ZARC+V-K2-ZARC+V-K3-ZARC+V-K1-ZARC-W+P-RW+V-K1-ZARC-L+V-K2-ZARC-L+V-K3-ZARC-L | C | 7.5052 | 0.5530 | 0.9740 | 0.774 | 1.40 | 26 | 23/3 | 15/3 | 26 | 23 |

## 4. 说明

- `rwp` 单位 %，取 `rwp_w_chosen`（加权 rwp）。
- `P9 rwp` 与 `基线 rwp` 的差来自 (a) 噪声估计由 `noise_est_d2` 换成 `noise_est_local`，使阈值/决策改变；(b) 扩池后进入 20 核心二档池（P 族 13 全在池、V/NA 核心 7 个，K2/K3 保留；较旧版 P9 的 13+7 批次划分，Stage B 改为批一 16（核心 13 + 哨兵 N-nested2-R / P-2arc-Win / P-par2-W）+ 批二 4（P-4branch / T15_bmdrt_adr / P-RW / N-nested1-Wo）），(c) 早停与批一/批二顺序。真实 22 上三条都未改变最终模型。
- 真实 22 里 `2EMC1-*` 9 条 `hf_phase` 28.5–33.3°、`top3` 全 3，触发 `auto_L` 追加 `-L`；`MoO3-*` 13 条 `hf_phase` 为负、`top3` 0，不追加。详见 `../../04_supplementary/8deg_sensitivity_scan.md` 与 `real22_model_selection_changes.json`。

