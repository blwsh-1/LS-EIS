# 门控普查：R 贴上界（退化/边界最优）在生产 AUTO 中被漏放为可采纳/选中

- 日期：2026-12-25
- 触发问题：`fit_decide.decide` 对 `custom=True` 模型（V/P/T 等）参数贴界只写 warn、不硬剔；对非 custom 模型连 warn 都没有。上一轮 MoO3 CPE 贴界收口已暴露「R1=1e7 贴上界却能过门」，本轮把规模、是否进入 admissible/chosen、以及升硬门的影响做全量普查与反事实评估。
- 产物：
  - 脚本 `research/tools/custom_bound_census.py`（160 条生产 AUTO 重跑 + 逐候选贴界落盘）
  - 脚本 `research/tools/custom_bound_gate_probe.py`（反事实硬门探针，进程内 monkeypatch decide，不改生产文件）
  - 数据 `research/synth_bank/census_custom_bound_fits.json`（160 条全候选参数/hard/warn/贴界）
  - 数据 `research/synth_bank/custom_bound_gate_probe.json`（18 条关键谱基线 vs 加门后）
  - 日志 `research/synth_bank/_census_custom_bound.log`、`_custom_bound_gate_probe.log`

## 1. 结论摘要

1. **生产 AUTO 里确实有 R 贴上界（≈1e7 或动态上界 10·|Z|max）却未被硬剔的候选，而且不是个案**：
   - 重跑 160 条（synth140 + gaps20）+ 复用 D6 真实 23 条（auto 臂与 real22_p9 22/22 一致）= **183 条**谱；
   - 179 个拟合含 R/Rs@hi；其中 **73 个 hard 为空**（占 40.8%），分布在 **43 条谱**；这 73 个**全部在 admissible 列表里**（100%）。
2. **其中 3 条谱的 `chosen` 本身就是 R@hi 的退化/边界解**，且 2 条是 state A（已采纳）：
   - `S117_p40_v6`：chosen `P-ads`，R2=1e7，state A
   - `G17_p48c`：chosen `P-3branch`，R2=1e7，state A
   - `MoO3-OER-0.9V`（真实）：chosen `P-2arc-LR`，R2=1e7，state C
   - 全语料 **BIC 最优（winner）** 无一例是 R@hi hard-empty；每谱 **最佳 P 族**（按 BIC）也无一例是 R@hi hard-empty → 漏放发生在「从通过门的候选里选 chosen」这一步，不是 winner 本身。
3. **家族/模型高度集中**：73 个 hard-empty 中 P 族 66、V 族 3、NA/T 族 4。P 族集中在 `P-arcLpar`(23)、`P-3branch`(16)、`P-ads`(12)、`P-arcRL-mix`(6)；参数几乎都是 R→1e7（模型上界）。`P-arcLpar` 的 R2@hi 等价于 `P-arcRL1`（同池且 rwp 完全相同；合成+gaps 20/20 例都有 `P-arcRL1` 可替代）。
4. **反事实（对 18 条关键谱加硬门）**：
   - **3 条 chosen 改变**（state 不变）：`G17` P-3branch→P-ads(A)、`S117` P-ads→P-arcRL(A)、`OER-0.9` P-2arc-LR→P-3branch(C)；
   - **3 条 state 改善 B→A**（chosen 不变）：`S065`、`S084`、`S113`（原先正是 R@hi 候选在当 |ΔBIC|<6 的等价候选，抬高歧义）；
   - 其余 12 条不变。没有 state 退化。
   - 新 chosen 的 Rwp 比原退化解高 0.06–0.26 pp（0.45→0.51、0.85→0.99、1.20→1.46%），即去掉边界解后选了更差一点但参数在内部的模型——符合「不许把贴界解当可辨识参数报告」的口径。
5. **建议**：把「R/Rs 贴有效上界」升为**硬门**（建议覆盖全部模型，不只 custom），而不是先做自动降维。该改动**不是零差异改动**（3 条 chosen 变化 + 3 条 B→A），落地需接受基线更新并重跑 112 项测试；旧 205 条零差异约束需评审豁免这一项。

## 2. 口径与方法

- **语料**：
  - `synth140`（140 条合成）+ `gaps20`（20 条缺口）用生产 `fit_engine.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)` 全量重跑（4 worker、单线程 BLAS，764 s，0 失败）；重跑结果与已发布 `route_auto_synth140_p9.json` / `route_auto_gaps20_p9.json` 的 chosen+state **160/160 完全一致**。
  - `real23` 取 `staged_d6_pool_rc_x_eval.json` 的 auto 臂（生产 p9 池；与 `route_auto_real22_p9.json` 22/22 chosen+state 一致；D6 23 条 = real22 + MoO3-OER-0.7V），参数为 12-23 评估时落盘结果；有效 bounds 按每条谱的 w、z 重新求值（V 族为 callable bounds）。
- **R@hi 判据**：参数名匹配 `R\d+` 或 `Rs`，且 `v ≥ hi·(1−1e−3)`（`hi` 为有效上界；V 族动态上界 `min(1e7, 10·|Z|max)`，实测 456–685 Ω）。同时记录 `at_hi/at_lo` 与 `hard/warn`（生产 `dec.gates`）。
- **“已漏放”**：存在 R/Rs@hi 且 `hard == []`（即仍通过硬门、进入 admissible）；“选中”= 该模型等于 `dec.chosen`。
- **反事实探针**：在探针进程内 monkeypatch `fit_decide.decide`，对 custom 模型任一 R/Rs@hi 的拟合标 `skipped=True`、`skip_reason='{nm} 贴上界（该支路开路/失效）'`（走 decide 现有 `skipped→hard` 通道），跑同一生产 AUTO 路径；与基线比较 chosen/state/admissible。仅对「有 hard-empty R@hi 且 rank≤1 / |ΔBIC|<6 / 本身是 chosen」的 12 条合成/缺口谱 + 6 条有 hard-empty 的真实谱（18 条）运行。

## 3. 普查结果（生产 AUTO，183 条谱）

| 语料 | 谱数 | 含任一 R@hi 拟合的谱 | 含 hard-empty R@hi 的谱 | R@hi 拟合数（任一 / hard-empty） | hard-empty 中 admissible | hard-empty 中 chosen（state） | 与 chosen 的 \|ΔBIC\|<6 | BIC 优于 chosen |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| synth140 | 140 | 51 | 30 | 110 / 54 | 54/54 | 1（P-ads，A） | 4 | 0 |
| gaps20 | 20 | 12 | 7 | 26 / 12 | 12/12 | 1（P-3branch，A） | 1 | 0 |
| real23（D6 auto） | 23 | 15 | 6 | 43 / 7 | 7/7 | 1（P-2arc-LR，C） | 1 | 0 |
| **合计** | **183** | **78** | **43** | **179 / 73** | **73/73** | **3** | **6** | **0** |

- **73 个 hard-empty 的构成**：custom=True 69、custom=False 4；按家族 P 66 / V 3 / NA 4；按模型 `P-arcLpar` 23、`P-3branch` 16、`P-ads` 12、`P-arcRL-mix` 6、`P-arcRL` 3、`P-3arcRL` 2、`P-arcRL1` 2、`V-K2-ZARC` 2、`V-K1-ZARC` 1、`P-2arc-LR` 1、`P-4branch` 1、`T17_bmdrt_nested1` 1、`T16_bmdrt_nested2` 1、`N-nested2-R` 1、`N-nested1-W` 1。
- **另 106 个 R@hi 拟合**已被现有其它硬门（CPE 指数贴界、Q 贴界、Rs 贴下界、R 标准误、弧尾外推等）拦下，不在漏洞内。
- **这些解长什么样**：R 被推到模型上界 1e7（V 族为 `10·|Z|max`），属于参数空间的边界点而非内部最优；典型伴随告警：`条件数 5e7–1e8`、`95% CI 越界：R2`、`R2↔L1 ρ≈0.99`。含义随拓扑不同：串联支路的 R→∞ 使支路断/只剩电抗；并联支路的 R→∞ 使该元件退化为纯 CPE 或纯电感：
  - `P-arcLpar`（R+(Q|(R+(L|R)))）R2@hi ≡ `P-arcRL1`（R+(Q|(R+L))）：同谱同池 rwp 完全相同（合成+gaps 20 例全部有 `P-arcRL1` 可替代）；
  - `P-3branch`（R+(Q|(R+(Q|R))|(R+L))）R2@hi：内层 (Q2|R2) → 纯 Q2；
  - `P-ads`（R+(Q|(R+(Q|R|(R+L))))）R2@hi：(Q2|R2|(R3+L)) → (Q2|(R3+L))；
  - 其余同理，都是「某个电阻被推到开路极限」的边界拟合。
- **现有门控的不对称**：`arc_at_lo` / `rs_at_lo` 对 R 贴**下界**（短路退化）已经是硬门；R 贴**上界**却只在 custom 分支写 warn（`fit_decide.py` 约 1162–1176 行），非 custom 模型连 warn 都没有。这是本轮普查发现的明确口径缺口。

### 3.1 两个 state A 的 chosen 退化实例

| 谱 | 真值电路 | chosen（基线） | Rwp / BIC | 关键参数 | 告警 |
|---|---|---|---|---|---|
| `S117_p40_v6` | P40：R+(Q\|(R+(R∥L)+(C∥R))) | `P-ads`（state A） | 0.846% / −1205.9 | R2=9.99999999e6（hi=1e7）；Rs 23.46、R1 65.99、R3 133.32、L1 0.483 | R2 贴上界、cond 5.4e7、CI 越界 R2 |
| `G17_p48c` | P48c：R+(Q\|R)+(Q\|(R∥(R+L))) | `P-3branch`（state A） | 0.450% / −1359.8 | R2=9.99999999e6（hi=1e7）；Rs 9.98、R1 158.6、R3 252.3、L1 2.001 | R2 贴上界、cond 1.0e8、CI 越界 R2、R2↔L1 ρ=0.992 |

两条的 winner（全池 BIC 最优 `P-arcRL-mix`）另因 `R2 贴下界` / `R2 标准误 ±109%` 被硬剔，于是「唯一过门」的退化解被选中并判 A。

## 4. 反事实：把 custom 的 R@hi 升为硬门会怎样（18 条关键谱）

方法见 §2；下表为全部变化项，其余 12 条（G01_p18b、G06_p39、G12_p28_1、S007_K1_v6、S048_RW_v7、S066_arcRL_v5、S082_nested1_v1、MoO3-OER-0.7V、2EMC1-1_200mA、2EMC1-1_5mA、2EMC1-1_500mA、2EMC1-1_750mA）chosen/state 均不变。

| 谱 | 基线 chosen / state | 加门后 chosen / state | 变化 | 被新剔的 R@hi 候选 |
|---|---|---|---|---|
| S117_p40_v6 | P-ads / **A** | P-arcRL / **A** | chosen 变 | P-ads（原 chosen） |
| G17_p48c | P-3branch / **A** | P-ads / **A** | chosen 变 | P-3branch（原 chosen）、P-arcLpar、（P-4branch 未入池） |
| MoO3-OER-0.9V | P-2arc-LR / C | P-3branch / C | chosen 变 | P-2arc-LR（原 chosen）、P-arcRL、V-K2-ZARC |
| S065_arcRL_v4 | P-arcRL / **B** | P-arcRL / **A** | **state 改善** | P-3branch、P-arcLpar |
| S084_nested1_v3 | P-arcRL1 / **B** | P-arcRL1 / **A** | **state 改善** | P-arcLpar |
| S113_p40_v2 | P-arcRL / **B** | P-arcRL / **A** | **state 改善** | P-ads |

- 新 chosen 的 Rwp：S117 0.846→0.989%（Δ+0.14 pp）、G17 0.450→0.510%（+0.06 pp）、OER-0.9 1.201→1.463%（+0.26 pp）。
- 18 条探针中 admissible 总数净减 23（均值 1.3/条，最多 3 条）；全量 73 个 hard-empty 全部会被移出 admissible（其中 6 个在 |ΔBIC|<6 的等价集合里，对应 3 条 B→A）。
- **无 state 变差**；B→A 的 3 条说明 R@hi 候选此前在冒充「与 chosen 等价的备选」，移除后结论更干净。

## 5. 方案评估：硬门 vs 降维判定

**推荐：先把 R/Rs 贴有效上界升为硬门（低成本、与 `arc_at_lo` 对称、立即生效）。**

- 改动点：`app/panel/fit_decide.py` 逐候选门控循环（约 1160–1215 行）——当前 `if md_.get('custom') ... hits` 只 `warn.extend(hits[:3])`；改为对命中上界的 `R\d+` / `Rs` 直接 `hard.append(f'{nm} 贴上界（该支路电阻退化为开路/纯电抗，参数不可辨识）')`（文案建议不用「该支路近乎开路/失效」，因为并联 R‖Q、R‖L 情形实际是留下纯 CPE/电感）。同时建议把检查提到 `custom` 分支之外，覆盖 `N-nested*`/`T*` 等非 custom 模型（本轮 4 个 non-custom 漏放）。
- 理由：
  1. 边界解 R 不在参数空间内部，SE/CI/参数值均不可用；已有 `arc_at_lo` 对下界做硬门的先例，上下界应一致；
  2. 23/73 个 hard-empty 属于 `P-arcLpar`（合成+gaps 20 例 + 真实 3 例），其中合成+gaps 20/20 在池内有等价的 `P-arcRL1`（rwp 完全相同、BIC 更优），删掉不损失这些谱的任何拟合；
  3. 其余命中在 |ΔBIC|<6 或 chosen 里的只有 6 例（3 chosen + 3 state B→A），影响可控且方向正确。
- **代价/门槛**：这是**非零差异改动**——160 条合成/缺口里 2 条 chosen 变化（S117、G17，state 仍 A）+ 3 条 state B→A；real22 里 OER-0.9 chosen 变化（state 仍 C）。若维持「205 条 AUTO 0 差异」的旧冻结口径，需评审明确豁免这 3 条 chosen + 3 条 state 变化，更新基线后重跑 `tests/run_all.py --api`。
- **降维判定（不建议现在做）**：这些 R@hi 解本质是「拓扑退化成更简电路」。正确做法是把退化后的简化拓扑作为独立模型加入库（`P-arcLpar→P-arcRL1` 已有；`P-3branch R2@hi → R+(Q1|(R1+Q2)|(R3+L))`、`P-ads R2@hi → R+(Q1|(R1+(Q2|(R3+L))))` 等目前池中没有），按正常 BIC 竞争；在库外自动改拓扑/降维会引入新的优化与验收面，风险大于收益。
- **不建议只“降级为告警/文案修正”**：那只是把已知漏放留成可采纳候选，S117/G17 的 state A 退化解仍会被当作可用答案输出。

## 6. 复现与验证

- 生产一致性：160/160（synth140+gaps20）chosen+state 与已发布路由 JSON 一致；D6 auto 与 real22_p9 22/22 一致。
- 探针仅在进程内 monkeypatch，不改生产代码；`custom_bound_gate_probe.json` 记录 18 条基线/加门后的 chosen/state/admissible。
- 本轮**未改生产代码**，无需重跑测试；若评审通过 §5 改动，需补回归与基线更新。

## 7. 局限

- 真实谱用 D6 12-23 的 auto 臂结果（非 12-25 重跑）；D6 23 条已覆盖 real22 与 OER-0.7，且与已发布 real22_p9 一致，但未单独重跑 real45 全部 45 条。
- 探针 monkeypatch 通过 `skipped` 通道触发既有硬门，未逐行复制拟议门控；G17 加门后路由批二候选集与基线略异（多出 N-nested1-Wo、T15），但新 chosen P-ads 在基线 fits/admissible 中已存在，结论不依赖该差异。
- 仅统计 R/Rs 上界；Q/n/L 贴界等其他边界仍未纳入本轮（CPE n 贴界已有硬门、L1=0 无门，可另普查）。


## 8. 205 补全（2026-12-25 落地轮）

本报告 §3 的 183 条（synth140 + gaps20 + D6 real23）随后补齐 real45 中 `real_eis_new` 22 条：
新增 R@hi 拟合 77 个、hard-empty 9 个（7 条谱，全部 admissible，0 chosen，0 个 |ΔBIC|<6）。
205 条合计：256 个 R@hi 拟合、82 个 hard-empty（50 条谱，82/82 admissible）、3 条 chosen、6 个 |ΔBIC|<6。
硬门已落地并通过最小验收，详见 `research/reports/CUSTOM_R_BOUND_GATE_LANDING_2026-12-25.md`。
