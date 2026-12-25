# R/Rs 贴有效上界硬门：落地与最小验收（2026-12-25）

- 对应上一轮普查/评审：`research/reports/CUSTOM_R_BOUND_GATE_CENSUS_2026-12-25.md`（提交 `91282e0`）
- 本轮完成：① 补跑 205 语料缺失的 22 条真实谱；② `fit_decide` 落地 R/Rs 贴有效上界硬门（覆盖全部模型）；③ 新增单测 + 更新 S066 早停回归基线；④ 真实代码重跑 50 条受影响谱 + 8 条抽样；⑤ 全量测试通过。
- 产物/脚本：`research/tools/custom_bound_census_real_ext.py`、`custom_bound_gate_verify.py`、`research/synth_bank/census_custom_bound_fits_real_ext.json`、`custom_bound_gate_verify.json`、`tests/test_r_bound_gate.py`。

## 1. 205 语料补全与最终影响规模

205 = synth140 + gaps20 + real45；此前 183 覆盖 real45 旧 23，本轮补 `real_eis_new` 22 条（生产 AUTO 重跑，0 失败，273 s）：

| 语料 | 谱数 | 含任一 R@hi 拟合的谱 | 含 hard-empty 的谱 | R@hi 拟合数（任一 / hard-empty） | hard-empty 中 admissible | chosen | \|ΔBIC\|<6 | BIC 优于 chosen |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| synth140 | 140 | 51 | 30 | 110 / 54 | 54 | 1（P-ads A） | 4 | 0 |
| gaps20 | 20 | 12 | 7 | 26 / 12 | 12 | 1（P-3branch A） | 1 | 0 |
| real45 旧 23 | 23 | 15 | 6 | 43 / 7 | 7 | 1（P-2arc-LR C） | 1 | 0 |
| real_eis_new 22（新增） | 22 | 18 | 7 | 77 / 9 | 9 | 0 | 0 | 0 |
| **合计** | **205** | **96** | **50** | **256 / 82** | **82/82** | **3** | **6** | **0** |

- 82 个 hard-empty：custom 78、非 custom 4；家族 P 75 / V 3 / NA 4；模型 `P-arcLpar` 29、`P-3branch` 17、`P-ads` 12、`P-arcRL-mix` 7、`P-arcRL` 3、`P-3arcRL` 2、`P-arcRL1` 2、`P-2arc-Win` 1、`P-2arc-LR` 1、`P-4branch` 1、`V-K2-ZARC` 2、`V-K1-ZARC` 1、`T17` 1、`T16` 1、`N-nested2-R` 1、`N-nested1-W` 1。
- 新增 22 条里 hard-empty 9 个（`P-arcLpar` 6，其余 `P-2arc-Win`/`P-3branch`/`P-arcRL-mix` 各 1），全部在 admissible，**0 个 chosen、0 个 \|ΔBIC\|<6** → 补全后影响清单不变：仍 3 chosen + 3 state 变化。

## 2. 代码改动（`app/panel/fit_decide.py`）

1. 新增模块级 helper `_effective_bounds(md, f, z)`：callable bounds（V 族）按该谱 `w=2πf, z` 求值；静态 tuple/list 直接返回；取不到返回 `(None, None)`（`f` 缺失时跳过 callable）。
2. `decide`（style='bmdrt'）逐候选门控循环内、custom 告警块之前，对**全部模型**判定：`param_names` 中匹配 `R\d+` 或 `Rs` 的参数，若 `v ≥ hi·(1−1e−3)`（`hi` 为该谱有效上界且 >0），`hard.append(f'{nm} 贴上界（电阻支路退化为开路/纯电抗，参数不可辨识）')`。与既有 `arc_at_lo` / `rs_at_lo`（贴下界硬门）对称。
3. custom 告警块保留：非 R/Rs 参数贴界仍 warn；R/Rs 贴上界不再重复 warn（已进 hard）；贴下界告警不变。

影响：V 族 callable bounds 与非 custom 的 N/T 族此前连 warn 都没有，现在统一覆盖；不改变任何 Net 计算、只增加硬门原因。

## 3. 基线变化清单（需评审确认/入库）

真实代码重跑 50 条受影响谱 + 8 条抽样（`custom_bound_gate_verify.py`，2 并发，0 错误，836.6 s），全部命中预期：

| 谱 | 基线 chosen/state | 落地后 chosen/state | 变化 | 备注 |
|---|---|---|---|---|
| S117_p40_v6 | P-ads / A | P-arcRL / A | chosen | Rwp 0.846→0.989%；R@hi 原 chosen 被剔 |
| G17_p48c | P-3branch / A | P-ads / A | chosen | Rwp 0.450→0.510% |
| MoO3-OER-0.9V | P-2arc-LR / C | P-3branch / C | chosen | Rwp 1.201→1.463% |
| S065_arcRL_v4 | P-arcRL / B | P-arcRL / A | state B→A | 原 P-3branch（R2@hi）是等价候选 |
| S084_nested1_v3 | P-arcRL1 / B | P-arcRL1 / A | state B→A | 原 P-arcLpar（R2@hi） |
| S113_p40_v2 | P-arcRL / B | P-arcRL / A | state B→A | 原 P-ads（R2@hi） |

- 其余受影响 44 条：chosen/state 不变；但 50/50 条的 admissible 集合都清掉了至少 1 个 R@hi 退化解（合计 82 个全清，重跑后残留 `R@hi & hard空` = **0**）。
- 8 条未受影响抽样（2EMC1-1_100mA、MoO3-OER-1.0V、S011_K2_v0、S032_K1W_v1、S052_K1L_v1、S088_nested1_v7、S108_p39_v7、S134_pads_v3）：chosen/state/admissible 全部逐位一致，残留=0。
- 6 条变化与上一轮 monkeypatch 反事实探针结果全部一致（逐条 match）。
- 未变化的 199 条谱无需重跑：该门只对 `R/Rs@hi` 的拟合追加 hard 原因，其余拟合的数值/告警/排序输入完全相同；抽样验证与单元测试均确认。
- **测试基线更新**：`tests/test_route.py::test_s066_early_stop_regression` 中原断言 `comp['best_model']=='P-3branch'`（1.4326）不再成立——P-3branch 因 R2=1e7 被硬剔，早停竞争基准改为 `N-nested2-R` 1.4508，竞争列表不含 P-3branch；S066 的 chosen/state（N-nested2-R/A）、early_stop=False、batch1/2 计数、search_complete 等不变。已更新断言并在 docstring 记录原因。

## 4. 测试

- 新增 `tests/test_r_bound_gate.py`（已加入 `run_all` core 套件）4 项全过：
  - custom P-arcLpar R2=1e7 → hard 含 `R2 贴上界…`、chosen=None；
  - 同模型 R2=500 → 不加门、chosen 正常；
  - 非 custom N-nested2-R R2=1e7 → 同样硬剔；
  - `_effective_bounds` 对 V-K2-ZARC callable bounds 按谱尺度返回（hi[1]<1e6 且 =10·max|z|）。
- **`tests/run_all.py --api` 最终结果：116 通过 / 0 失败（87.5 s）**，日志 `research/reports/_tests_after_r_bound_gate_r4.log`。
- 途中两次全量运行出现环境性失败（非门控逻辑）：系统提交内存吃紧（无关进程 igfxextN 私有内存约 9.9 GB，页面文件不足）导致 `test_cache.test_drt_and_kk_cache` 里 scipy 子进程 `ImportError: DLL load failed … 页面文件太小`，以及 `test_server_api` 偶发 `ConnectionResetError`；两者单独重跑均 PASS，最终一次全量 116/116。中间日志 `_tests_after_r_bound_gate.log`、`_r2.log`、`_r3.log` 与 `_retry_cache_api.log` 留存。

## 5. 验收结论与边界

- 最小验收包已完成：205 影响普查补全（22 条）、硬门落地、单测、受影响 50 条 + 抽样 8 条真实代码回放、116 项测试全过。
- **未做**：205 条全量“改后快照”重跑（按前述论证非必需；如评审要归档快照可另行后台跑）。
- 旧 D7/D7.3、AUTO_REAL 等路径未改动；`AUTO_REAL` 走同一 `fit_decide.decide`，其 45 条真实谱同样受此门影响（本轮仅在 AUTO 路径统计/验证，未对 AUTO_REAL 输出的 chosen/state 做逐条差异统计——若后续启用该模式需复核）。
- 可选后续：为退化后的简化拓扑（如 `P-3branch R2@hi`、`P-ads R2@hi` 的纯 CPE 支路变体）补独立模型进池，让它们靠正常 BIC 参与比较（目前只有 `P-arcLpar→P-arcRL1` 已有现成替代）。


## 6. 补记：AUTO_REAL 45 条真实谱复核（2026-12-25 15:55）

- 脚本 `research/tools/auto_real_gate_recheck.py`，数据 `research/synth_bank/auto_real_gate_recheck.json`，报告 `research/reports/AUTO_REAL_GATE_RECHECK_2026-12-25.md`。
- 45/45、0 失败（wall 632 s，3 并发单线程）；29/45 chosen+state+admissible 全同；state 变化 0；chosen 变化 2：
  - `MoO3-OER-0.9V` P-2arc-LR→P-3branch（C，1.2007→1.4625），**由本轮新硬门**（R2 贴上界），与 AUTO 路径一致；
  - `MoO3-环氧化-0.7V` P-par2-W→T15_bmdrt_adr（C，4.1047→5.1027），**不是本轮新门**：P-par2-W 现犯 `弧尾外推`，来自更早的 `abc71b0`（12-23 23:19，理想 C 弧纳入 `_slow_tau`），基线 `staged_d6_auto_real_shadow.json`（12-23 22:28）早于该提交，属基线过期；现场重跑 AUTO 同谱也为 T15。
- admissible 变化 16 条谱、移除 20 个拟合（16 个新门 R@hi + 4 个旧门弧尾外推），无新增；新门在 real45 命中 128 个拟合/33 条谱，残留 admissible=0。
- 待办：启用 AUTO_REAL/D7 shadow 前刷新 12-23 的旧基线（`staged_d6_auto_real_shadow.json`、`staged_d6_pool_rc_x_eval.json`、`staged_d7_v2_real45*`），它们早于 `abc71b0`。
