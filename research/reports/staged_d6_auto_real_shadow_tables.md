# Stage D6 AUTO_REAL shadow 评估明细表

- 语料：real22+MoO3-OER-0.7V（23）+ 新 real_eis 子集（22）= 45 条；错误 0

## 1. AUTO vs AUTO_REAL 一致性

| 项目 | 值 |
|---|---|
| chosen 相同 | 45/45 |
| state 相同 | 45/45 |
| max abs Δrwp_w | 0.0 |

（无差异：AUTO 与 AUTO_REAL 的 chosen/state/rwp_w 逐条一致。）

## 2. 搜索边界与耗时

| 项目 | 值 |
|---|---|
| search_complete True | 45 |
| incomplete | 0 |
| unrun 合计 | 0 |
| skipped 合计 | 26 |
| pool size min/max/mean | 21/26/24.62 |
| early_stop True | 0 |
| AUTO 平均秒 | 53.29 |
| AUTO 中位秒 | 52.54 |
| AUTO_REAL 平均秒 | 52.97 |
| AUTO_REAL 中位秒 | 49.86 |
| 耗时比 (REAL/AUTO) | 0.99 |
| 其中 fit 平均秒 | 51.47 |
| 其中 dq 平均秒 | 0.28 |
| 其中 shadow 平均秒 | 1.22 |

## 3. 证据层（chosen）

| 指标 | 分布 |
|---|---|
| frac_best_class | {'stable': 35, 'weak': 4, 'unstable': 6} |
| acf_class | {'clean': 13, 'borderline': 19, 'structured': 13} |
| evidence_conflict | 25/45 |
| conflict_reasons | {'chosen_identifiability_severe': 14, 'chosen_multi_start_unstable': 10, 'chosen_residual_structured': 13, 'extra_structure_evidence_conflict': 1} |
| extra_structure_evidence_conflict | 1 |
| near_tie_rivals 非空 | 9 |
| 可采纳候选数 min/max/mean | 1/14/8.07 |

## 4. 数据质量前置（KK / 窗口 / DRT）

| 指标 | 计数 |
|---|---|
| KK status | {'ok': 27, 'warn': 14, 'fail': 4} |
| phase_sys | 24 |
| mu<0.1 | 15 |
| window_open (peak@fmin) | 26 |
| drt_window_loss (outside≥0.30) | 22 |
| DRT outside≥0.50 | 14 |
| DRT n_supported=0 | 10 |
| flags 计数 | {'phase_systematic': 24, 'window_open': 26, 'drt_window_loss': 22, 'multi_start_unstable': 10, 'residual_structured': 13, 'evidence_conflict': 25, 'kk_mu_low': 15, 'kk_warn': 14, 'kk_fail': 4} |

## 5. QSER-W shadow（不接管 chosen）

- 有 shadow 的谱：45，拟合条数：90，其中可采纳 40
- 会改选 chosen：4 条；会改状态：1 条

| tag | corpus | 主 chosen/state/rwp | shadow chosen/state/rwp |
|---|---|---|---|
| MoO3-OER-0.7V | moo3_14 | V-K1-ZARC-W / C / 2.9738 | X-QSER-K2-ZARC-W / C / 2.016 |
| MoO3-环氧化-0.7V | real22 | P-par2-W / C / 4.1047 | X-QSER-K1-ZARC-W / C / 4.3923 |
| MoO3-环氧化-0.8V | real22 | V-K1-ZARC-W / C / 2.1196 | X-QSER-K1-ZARC-W / C / 1.9468 |
| MoO3-环氧化-1V | real22 | P-arcLpar / C / 3.3475 | X-QSER-K1-ZARC-W / A / 3.2955 |

改状态：

- MoO3-环氧化-1V: C → A（P-arcLpar → X-QSER-K1-ZARC-W）

### 逐条表

| tag | corpus | chosen | state | rwp | fb | fb_class | acf | acf_class | flags | conflict | kk | win_open | drt_out | drt_nsup |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2EMC1-1_100mA | real22 | V-K1-ZARC-L | A | 6.5815 | 1.0 | stable | 0.325 | clean | - | - | ok | - | 0.0 | 1 |
| 2EMC1-1_150mA | real22 | V-K1-ZARC-L | A | 7.5044 | 1.0 | stable | 0.4669 | clean | - | - | warn | - | 0.0 | 1 |
| 2EMC1-1_200mA | real22 | V-K1-ZARC-L | C | 8.5427 | 1.0 | stable | 0.3628 | clean | - | - | warn | Y | 0.0 | 1 |
| 2EMC1-1_350mA | real22 | V-K1-ZARC-L | A | 8.4133 | 1.0 | stable | 0.4503 | clean | - | - | warn | - | 0.0 | 1 |
| 2EMC1-1_500mA | real22 | V-K1-ZARC-L | A | 10.6385 | 1.0 | stable | 0.3041 | clean | - | - | warn | - | 0.0 | 1 |
| 2EMC1-1_50mA | real22 | V-K1-ZARC-L | C | 7.5052 | 1.0 | stable | 0.7336 | borderline | - | - | ok | - | 0.0 | 0 |
| 2EMC1-1_5mA | real22 | P-RW | C | 30.1131 | 1.0 | stable | 0.8277 | borderline | - | - | warn | Y | 0.938 | 0 |
| 2EMC1-1_670mA | real22 | V-K1-ZARC-L | A | 13.1044 | 1.0 | stable | 0.3048 | clean | identifiability_severe | chosen_identifiability_severe | warn | - | 0.0 | 1 |
| 2EMC1-1_750mA | real22 | V-K1-ZARC-L | A | 17.4907 | 1.0 | stable | 0.2217 | clean | identifiability_severe | chosen_identifiability_severe | warn | Y | 0.0 | 0 |
| MoO3-OER-0.7V | moo3_14 | V-K1-ZARC-W | C | 2.9738 | 1.0 | stable | 0.6588 | borderline | - | - | ok | Y | 1.0 | 0 |
| MoO3-OER-0.8V | real22 | P-arcRL-mix | A | 1.018 | 0.5 | weak | 0.6821 | borderline | multi_start_unstable | chosen_multi_start_unstable | ok | Y | 0.488 | 1 |
| MoO3-OER-0.9V | real22 | P-2arc-LR | C | 1.2007 | 0.25 | unstable | 0.8466 | borderline | multi_start_unstable,identifiability_severe | chosen_multi_start_unstable,chosen_identifiability_severe | ok | - | 0.0 | 2 |
| MoO3-OER-1.0V | real22 | P-arcLpar | C | 2.7335 | 0.5 | weak | 0.9125 | structured | multi_start_unstable,residual_structured,identifiability_severe | chosen_multi_start_unstable,chosen_residual_structured,chosen_identifiability_severe | ok | - | 0.296 | 1 |
| MoO3-OER-1.1V | real22 | V-K1-ZARC-W | C | 1.6229 | 1.0 | stable | 0.8013 | borderline | - | - | ok | - | 0.321 | 1 |
| MoO3-OER-1.2V | real22 | V-K2-ZARC | B | 1.3316 | 1.0 | stable | 0.4967 | clean | - | - | ok | - | 0.375 | 1 |
| MoO3-OER-1.3V | real22 | N-nested1-Ws | A | 2.1922 | 1.0 | stable | 0.6212 | clean | - | - | ok | Y | 0.676 | 1 |
| MoO3-环氧化-0.7V | real22 | P-par2-W | C | 4.1047 | 1.0 | stable | 0.3816 | clean | identifiability_severe | chosen_identifiability_severe | ok | Y | 0.94 | 0 |
| MoO3-环氧化-0.8V | real22 | V-K1-ZARC-W | C | 2.1196 | 1.0 | stable | 0.7505 | borderline | - | - | ok | - | 0.0 | 1 |
| MoO3-环氧化-0.9V | real22 | V-K2-ZARC | B | 2.2787 | 0.75 | weak | 0.5456 | clean | multi_start_unstable | chosen_multi_start_unstable | ok | - | 0.0 | 1 |
| MoO3-环氧化-1.1V | real22 | V-K1-ZARC-W | C | 1.9735 | 1.0 | stable | 0.9563 | structured | residual_structured | chosen_residual_structured | ok | - | 0.345 | 1 |
| MoO3-环氧化-1.2V | real22 | P-3branch | B | 1.2267 | 0.25 | unstable | 0.4116 | clean | multi_start_unstable,identifiability_severe | chosen_multi_start_unstable,chosen_identifiability_severe | ok | Y | 0.394 | 1 |
| MoO3-环氧化-1.3V | real22 | V-K1-ZARC-W | B | 1.7799 | 1.0 | stable | 0.6109 | clean | - | extra_structure_evidence_conflict | ok | Y | 0.638 | 1 |
| MoO3-环氧化-1V | real22 | P-arcLpar | C | 3.3475 | 0.1429 | unstable | 0.8978 | structured | multi_start_unstable,residual_structured,identifiability_severe | chosen_multi_start_unstable,chosen_residual_structured,chosen_identifiability_severe | ok | - | 0.395 | 1 |
| z15422339:ID01 | real_eis_new | V-K1-ZARC-L | C | 3.4792 | 1.0 | stable | 0.8518 | structured | residual_structured | chosen_residual_structured | ok | Y | 0.0 | 1 |
| z15422339:ID10 | real_eis_new | V-K1-ZARC-L | A | 3.3866 | 1.0 | stable | 0.847 | borderline | - | - | ok | Y | 0.0 | 1 |
| z15422339:ID20 | real_eis_new | V-K1-ZARC-L | A | 3.456 | 1.0 | stable | 0.8502 | structured | residual_structured | chosen_residual_structured | ok | Y | 0.0 | 1 |
| z15422339:ID30 | real_eis_new | V-K1-ZARC-L | A | 3.4502 | 1.0 | stable | 0.8512 | structured | residual_structured | chosen_residual_structured | ok | Y | 0.0 | 1 |
| z15422339:ID40 | real_eis_new | V-K1-ZARC-L | A | 3.51 | 1.0 | stable | 0.8529 | structured | residual_structured | chosen_residual_structured | ok | Y | 0.0 | 1 |
| z15422339:ID54 | real_eis_new | V-K1-ZARC-L | C | 3.5649 | 1.0 | stable | 0.8522 | structured | residual_structured | chosen_residual_structured | ok | Y | 0.0 | 1 |
| z15528138:RECIRCULATE_cell_01_2Arms_072_cycles | real_eis_new | P-RW | A | 90.984 | 1.0 | stable | 0.7769 | borderline | identifiability_severe | chosen_identifiability_severe | fail | - | 0.0 | 0 |
| z15528138:RECIRCULATE_cell_01_970_CYCLES | real_eis_new | P-RW | A | 90.975 | 1.0 | stable | 0.8071 | borderline | identifiability_severe | chosen_identifiability_severe | fail | - | 0.0 | 0 |
| z15795175:ID0001 | real_eis_new | P-arcRL1 | C | 1.4649 | 0.25 | unstable | 0.9674 | structured | multi_start_unstable,residual_structured,identifiability_severe | chosen_multi_start_unstable,chosen_residual_structured,chosen_identifiability_severe | ok | - | 0.436 | 1 |
| z15795175:ID1275 | real_eis_new | P-RW | C | 16.5359 | 1.0 | stable | 0.902 | structured | residual_structured,identifiability_severe | chosen_residual_structured,chosen_identifiability_severe | fail | Y | 0.0 | 0 |
| z24564758:20260522_1520_INRIM_Brand1_10F_3_EIS_pot_0V30_65C_4k4_963 | real_eis_new | N-nested1-Wo | C | 16.1687 | 1.0 | stable | 0.8039 | borderline | - | - | warn | Y | 0.967 | 0 |
| z24564758:20260522_1520_INRIM_Brand1_10F_3_EIS_pot_2V70_65C_4k4_965 | real_eis_new | N-nested1-Wo | C | 9.8495 | 1.0 | stable | 0.7853 | borderline | - | - | warn | Y | 0.978 | 0 |
| z3633835:EIS_state_III_25C01__first | real_eis_new | V-K1-ZARC-W | C | 9.9544 | 1.0 | stable | 0.7214 | borderline | - | - | warn | Y | 0.68 | 1 |
| z3633835:EIS_state_III_25C01__last | real_eis_new | V-K1-ZARC-W | C | 11.1218 | 1.0 | stable | 0.7978 | borderline | - | - | warn | Y | 0.0 | 1 |
| z3633835:EIS_state_III_45C02__first | real_eis_new | V-K1-ZARC-W | C | 19.6614 | 1.0 | stable | 0.8402 | borderline | identifiability_severe | chosen_identifiability_severe | warn | - | 0.599 | 1 |
| z3633835:EIS_state_II_25C01__first | real_eis_new | V-K1-ZARC-W | C | 11.5292 | 1.0 | stable | 0.7138 | borderline | - | - | warn | Y | 0.544 | 1 |
| z3633835:EIS_state_IV_35C02__first | real_eis_new | P-par2-W | C | 2.8021 | 0.2 | unstable | 0.76 | borderline | multi_start_unstable,identifiability_severe | chosen_multi_start_unstable,chosen_identifiability_severe | ok | Y | 0.732 | 1 |
| z3633835:EIS_state_IX_35C01__first | real_eis_new | N-nested2-R | C | 4.1833 | 0.6 | weak | 0.9152 | structured | multi_start_unstable,residual_structured | chosen_multi_start_unstable,chosen_residual_structured | ok | Y | 0.685 | 1 |
| z3633835:EIS_state_I_25C08__first | real_eis_new | P-arcRL | A | 3.7811 | 0.1667 | unstable | 0.866 | structured | multi_start_unstable,residual_structured,identifiability_severe | chosen_multi_start_unstable,chosen_residual_structured,chosen_identifiability_severe | ok | - | 0.41 | 2 |
| z3633835:EIS_state_VII_25C07__first | real_eis_new | V-K1-ZARC-W | C | 11.7989 | 1.0 | stable | 0.7375 | borderline | - | - | warn | Y | 0.748 | 1 |
| z3633835:EIS_state_VI_25C42__first | real_eis_new | V-K1-ZARC | B | 26.2507 | 1.0 | stable | 0.7886 | borderline | - | - | fail | Y | 0.0 | 1 |
| z3633835:EIS_state_V_25C02__first | real_eis_new | V-K1-ZARC-W | C | 5.0054 | 1.0 | stable | 0.9507 | structured | residual_structured | chosen_residual_structured | ok | Y | 0.55 | 1 |
