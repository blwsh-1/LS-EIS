# 合成谱集与指纹路由评估数据（research/synth_bank）

| 文件 | 内容 | 生成 |
|---|---|---|
| `synth_140_20261220.jsonl` | 140 条合成谱（14 电路 × 10 变体，61/41 点，0.3/0.6/1% 噪声） | `research/tools/synth_bank.py` |
| `fingerprints_140.json` | 140 条的无拟合指纹（窗宽/噪声/Im>0 回环/峰/尾斜率/相位等） | `research/tools/fingerprint_probe.py --features` |
| `oracle_fits_eval.json` | 18 条分层子集 × 14 模型并集池拟合（rwp_w / bic / hard） | `research/tools/fingerprint_probe.py --fit`（约 3.5 min） |
| `routing_eval_20261220.json` | 规则路由 + 二级扩池评估（recall / regret / pool size + 逐例） | `research/tools/fingerprint_probe.py --route` |

复现（仓库根目录）：
```bat
runtime\python.exe research\tools\synth_bank.py
runtime\python.exe research\tools\fingerprint_probe.py --features
runtime\python.exe research\tools\fingerprint_probe.py --fit
runtime\python.exe research\tools\fingerprint_probe.py --route
```

结论与剖析见 `research/reports/FINGERPRINT_ROUTING_2026-12-20.md`。

## 2026-12-20 晚：缺口探针与候选新模型

| 文件 | 内容 |
|---|---|
| `gap_probe_20261220.json` | 20 条唯一缺口电路各 1 条合成谱 × V+NA+P(33) 拟合（`research/tools/gap_circuits_probe.py`） |
| `new_models_probe_20261220.json` | 5 个候选新模型临时注册后的 38 模型池：5 目标 + 5 对照（`new_models_probe.py`） |
| `new_models_eval_20261220.json` | 公平对照：UNION14+NEW(19) 对 5 目标 + 5 阴性对照（`new_models_eval.py`） |

报告：`research/reports/GAP_CIRCUITS_PROBE_2026-12-20.md`、`research/reports/NEW_MODELS_AB_2026-12-20.md`。

## 2026-12-21：全量 140 条指纹路由 v2 + 漏洞审计

| 文件 | 内容 | 生成 |
|---|---|---|
| `oracle_fits_140.json` | 140 条 × UNION14 并集池拟合（多进程 598 s） | `research/tools/oracle_fit_all.py` |
| `fingerprints_140_v2.json` | 稳健指纹（hf_phase / lf_im / 噪声自适应 loop / 峰宽等） | `research/tools/routing_v2.py --features` |
| `routing_eval_140_v2.json` | 规则池 proxy 指标 + 逐例（含 oracle_ok 有效集拆分） | `routing_v2.py --eval` |
| `route_pool_fits_140.json` | 路由池真实重拟合（104.5 s/140，平均 4.8 s/条） | `research/tools/route_fit_verify.py` |
| `routing_v2_audit.json` | proxy vs 实际 / 四态 / 扩池策略 / 族分布 审计 | `research/tools/routing_v2_audit.py` |
| `new_models_gaps20.json` | 20 缺口谱 × UNION14+NEW(19)（worker 内临时注册 NEW） | `research/tools/new_models_regress.py --gaps` |
| `new_models_real_subset.json` | 11 条真实谱子集（OER 6 档 + 环氧化 2 档 + 2EMC 3 档）× V核心+P(12) vs +NEW(17) | `new_models_regress.py --real` |

报告：`research/reports/FINGERPRINT_ROUTING_V2_2026-12-21.md`。
注：上一轮 `UNION15+NEW(20)` 实为 `UNION14+NEW(19)`（UNION 14 个模型），本轮已更正。

| 文件 | 内容 | 生成 |
|---|---|---|
| `route_auto_gaps20.json` | 生产 `fit_spectrum(models=['AUTO'])` × 20 缺口谱（最终扩池策略） | `research/tools/route_prod_eval.py --gaps` |
| `route_auto_synth140_every3.json` | 生产 AUTO × 合成谱每 3 取 1（47 条 ×14 电路；跑于 B 态规则删除前，chosen/rwp 同终版） | `route_prod_eval.py --synth --every 3` |

报告：`research/reports/AUTO_ROUTING_PROD_2026-12-21.md`。

| 文件 | 内容 | 生成 |
|---|---|---|
| `route_auto_synth140_p39.json` | 生产 AUTO × p39 电路全部 10 条（P-arcLpar 入库后；10/10 噪声底，A3/B7，均 94.9 s） | `route_prod_eval.py --synth --circuit p39` |

（注：`route_auto_synth140_every3.json` 已按「P 弧内 L 结构化起点」修复重跑：有效召回 0.976；其 JSON 生成于 `P-arcLpar` 入库前，p39 行以 `route_auto_synth140_p39.json` 为准。）
报告：`research/reports/GAP_CLOSURE_ARCL_AND_P39_2026-12-21.md`。

## 2026-12-21 晚：二档筛选池（不自动跑全族）

| 文件 | 内容 | 生成 |
|---|---|---|
| `route_auto_gaps20.json` | 20 缺口谱 × AUTO（二档筛选池 21–23；20/20 不劣旧 33 池，均 31.8 s） | `route_prod_eval.py --gaps` |
| `route_auto_synth140_every3.json` | 47 条分层 × AUTO（二档筛选池；47/47 达标、有效 42/42，均 24.6 s，扩池 27 均 40.3 s） | `route_prod_eval.py --synth --every 3` |
| `route_auto_synth140.json` | 全量 140 条 × AUTO（139/140 达标、有效 121/122，均 25.1 s，扩池 78 均 42.8 s） | `route_prod_eval.py --synth` |

报告：`research/reports/SCREENED_ESCALATION_2026-12-21.md`。
注：曾试放宽扩池阈值到 1.25×噪声估计，缺口 G14/G15 被误放过（+49%/+55%），已回退 0.95×。
| `route_auto_real22.json` | 22 条真实谱（13 MoO3 + 9 2EMC）× AUTO 二档路由（A8/B4/C10，eq>0 4 条，13/22 C 理由与候选数） | `research/tools/route_real_eval.py` |
| `route_auto_moo3_series.json` | MoO3 14 条（OER 0.7–1.3V + 环氧化 0.7–1.3V）× AUTO（A2/B4/C8；拓扑漂移见报告） | `research/tools/moo3_series_consensus.py` |
| `moo3_consensus.json` | 14 条 admissible BIC 权重跨条件支持度（最高 V-K1-ZARC-W 3.23/14，无共识） | 同上 |

## 2027-01-01：等价审计 / 真值标签 / universe 一致性（夜间静默）

| 文件 | 内容 | 生成 |
|---|---|---|
| `equiv_audit.json` | 108 模型结构同构（12 组）+ 14 真值电路匹配（唯一缺口 p40；nested1/p03=N-nested2-R） | `research/tools/equiv_audit.py` |
| `synth_truth_labels.json` | 140 条真值分层（identifiable 94 / gate_rejected 26 / ambiguous 10 / no_library 10） | `research/tools/synth_truth_labels.py` |
| `universe_consistency.json` | universe 76 一致性检查（唯一告警 T17≡P-arcLpar） | `research/tools/universe_consistency.py` |
| `l0_diag_ablation.json` | 50 谱全池 L0 diag=True/False 配对消融（diag 成本 +0.52 s/谱≈2–3%） | `research/tools/l0_diag_ablation.py` |
| `real_fullpool_audit.json` | Q2 真实 63 条全池 competitive oracle 审计（clean winner 32/42，10 条 not_run 全在声明池外） | `research/tools/real_fullpool_audit.py` |
| `sched_eval_{ds}_round{1..3}.json` + `c4_timing_retest_summary.json` | Q14 同机 3 轮无缓存 prod/sched 配对复测（A 1.120×、B 0.950×、D 1.000×；A 由 3 条 moo3 离群谱贡献） | `research/tools/c4_timing_retest.py` |
| `q5_firstround_probe.json` | Q5 首轮决策消融（140 合成旧扩 68 → 新扩 75，new-only 7） | `research/tools/q5_firstround_probe.py` |
| `q7_full_search_probe.json` | Q7 彻底模式在 6 条池外干净胜出谱：6/6 找回，status 全 complete | `research/tools/q7_full_search_probe.py` |
| `route_auto_synth140_20270101_q5.json` | Q5 新默认 140 全量（仅 S132 改判，wall 587.8 s） | `research/tools/route_prod_eval.py` |
| `route_auto_synth140_20270101_q8.json` | Q8 硬门复核默认开 140 合成全量（oracle 容差 140/140） | `research/tools/route_prod_eval.py` |
| `gate_review_probe_synth_diff.json` / `gate_review_probe_real36.json` | Q8 ON/OFF 配对探针：合成差异归因 + 真实 36 条（31/31 复核落回同解，1 条 rescue） | `research/tools/gate_review_probe.py` |
| `q6_pool_eval_real63.json` | Q6 批二扩池真实 63 条 ON/OFF 配对（10/10 漏判找回、竞争带 45/60→59/60） | `research/tools/q6_pool_eval.py` |
| `q6_timing_uncached.json` | Q6 无缓存 18 对配对计时（57.64→73.93 s，1.28×） | `research/tools/q6_timing_uncached.py` |
| `route_auto_synth140_20270101_q6.json` | Q6+Q8 默认 140 合成结果（oracle 容差 140/140） | `research/tools/route_prod_eval.py` |
