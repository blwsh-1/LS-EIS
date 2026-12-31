# P30：adopt 参考「稳定解」规则落地 + 42 条路线复核（2026-12-31）

## 1. 落地内容

按 P29 S2 实验结论（broad/bound 规则否决、unstable+noconv 规则推荐），落**窄规则**：

| 文件 | 改动 |
|---|---|
| `app/panel/fit_decide.py` | 新增 `ADOPT_REF_SKIP_FLAGS=('多起点不稳','未收敛')`、`adopt_ref_policy()`、`adopt_ref_ok(m, diag)`、`adopt_ref_pool(order, fits, diag)`；`decide()` 的 `adopt_pool` 改调 `adopt_ref_pool`（先剔 unconverged，再剔硬门含「多起点不稳/未收敛」的参考；剔除后为空则兜底回旧池）。env `BMDRT_ADOPT_REF=legacy` 回退旧口径（默认 `stable`）。 |
| `research/tools/shadow_scoreboard.py` | state 升降改「档」口径：A/B 同属可采纳档（A↔B 不算升降），C 不可采纳档、D 无法解释档；A→B 不再误报 state regress。 |
| `tests/test_decide_gates.py` | 新增 `test_adopt_ref_pool_stable_vs_legacy`（过滤语义 + legacy 开关 + 空池兜底）、`test_decide_adopt_ref_skips_unstable_reference`（decide 端到端：不稳参考不再把可采纳 chosen 压成不可采纳；legacy 下仍压）。 |
| `tests/test_shadow_scoreboard.py` | 改进用 C→A 表示 upgrade，补 A→B 不算降级的断言。 |

要点：
- 只剔除**优化器结果不可信**的参考（硬门文本含「多起点不稳」或「未收敛」）；**贴界、R 标准误、弧尾外推等不剔除**（P29 证明剔除它们会让 12/40 条 adopt 恒过、放行 16% Rwp 的欠拟合解）。
- `adopt_gate` 本身、硬门、`chosen`、BIC/召回全部不动；只动「全池最优」参考池的构成。
- 旧结果（无 `adopt` 字段的 legacy 补算 `panel_meta._adopt_of` / `export_data._unadoptable`）不带 gates，保持旧补算口径不改。

## 2. 42 条路线复核（shadow/on 实跑）

做法同 P27：`fit_spectrum(models=['AUTO'])` 经 `BMDRT_SCHED=shadow`、再 `on`，无缓存；基线为落规则前的 `sched_route_*_pre_s2.json`，新结果 `sched_route_{moo3,real22,stress}.json`。

### 2.1 与基线逐条对比（42 条）

| 项 | 结果 |
|---|---|
| `chosen` / BIC（on、prod、shadow 三路） | **42/42 逐位不变**（0 条变化） |
| `on == shadow_sched`（chosen/state/BIC） | **42/42**，shadow 0 错、0 截断 |
| state 变化 | **仅 2 条**（均在 moo3，on/shadow 的 C→B）：`MoO3-OER-0.7V`（chosen `T16_bmdrt_nested2`，−1011.63）、`MoO3-OER-0.8V`（chosen `V-K2-ZARC-Wo`，−1053.23）；prod 状态全部不变 |
| 相对 prod 的 chosen/BIC 变化 | 与 P27 相同（moo3 6、real22 8、stress 1；11 好 / 4 差，最大 +5.92） |
| 路线产物 | `policy='sched'`、coverage claim / export 列、无 error、无截断：全部通过 |

为什么是 2 条而不是离线估计的 1 条：`MoO3-OER-0.7V` 的旧参考同为 `T18_bmdrt_nested3`（rwp 1.154，硬门含 `Rs 偏差 −53.8%` + `多起点不稳 0.25`），但当时挡住 chosen 的是 adopt **中段侧翼**门（T18 中段 0.596% vs chosen 1.255%，2.11×）。离线脚本未模拟中段门所以漏掉它；落规则后 T18 同时退出全谱参考与中段对照，两条都变为可采纳（C→B）。这也印证了 P29 的截断/中段局限。

### 2.2 切 on 后相对 prod 的状态档（修复后）

| 档位变化（A/B = 可采纳，C，D） | 条数 |
|---|---:|
| 升档（C→A/B） | **8**（moo3 5、real22 3） |
| 降档 | **0**（修复前：1 条 A→C，即 `MoO3-OER-0.8V`） |
| 同档 | 32（其中 `MoO3-OER-0.8V` prod A→on B 为等价档） |

`MoO3-OER-0.8V` 现态：chosen `V-K2-ZARC-Wo`（BIC −1053.23、rwp 1.58%）adopt 通过、state **B**（等价候选 `N-nested2-R`，ΔBIC 0.64<6）；prod 仍为 A（`N-nested2-R`）。两者都可采纳，不再出现「切 on 后状态从可采纳降到不可采纳」。

### 2.3 耗时（参考，无缓存、6 并发）

| | 基线（pre-S2） | 新（S2） |
|---|---:|---:|
| on 均值 moo3 / real22 / stress | 54.7 / 46.2 / 52.5 s | 54.0 / 45.6 / 55.7 s |
| shadow 均值 moo3 / real22 / stress | 93.5 / 80.9 / 83.0 s | 93.5 / 80.8 / 94.1 s |
| L0 均值 | 22.0 / 19.6 / 18.7 s | 22.1 / 19.4 / 21.5 s |

规则只影响判决（adopt 参考池过滤），不增加拟合；差异属并发噪声。

## 3. 评估主表同步

`sched_eval_moo3.json` 只重跑两条受影响的 `sched`（`MoO3-OER-0.7V`、`MoO3-OER-0.8V`）并回填摘要：

- 两行 chosen/BIC 与之前逐位一致，state 由 C→B；
- 主表门槛指标不变：silent_miss 0、recall 1.000、regret_bic max 4.36、`l0_false_kill_band` 0。

## 4. 回滚

`BMDRT_ADOPT_REF=legacy`（或 `0/off/old`）→ 恢复旧口径（参考含不稳解），42 条结果应与 `sched_route_*_pre_s2.json` 一致（P29 单测覆盖 decide 端到端两种口径）。

## 5. 验证与测试

- `tests/test_decide_gates.py` 新增 2 项（`test_adopt_ref_pool_stable_vs_legacy`、`test_decide_adopt_ref_skips_unstable_reference`）；`tests/test_shadow_scoreboard.py` 更新（档位口径 + A→B 断言）。
- `runtime/python.exe tests/run_all.py`（core）＝ **189 通过，0 失败**（142.6 s）。
- 42 条 route 复核：`research/synth_bank/sched_route_{moo3,real22,stress}.json`（新）+ `*_pre_s2.json`（基线）。
