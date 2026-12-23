# Stage D7 尝试：感抗特征门（数据无感抗特征 → 二档池剔除含 L 的 P 拓扑）+ Bode 判别能力

- 日期：2026-12-23
- 性质：实验（**opt-in，默认关**）。`fit_route.py` 增加 `BMDRT_FEATURE_GATE=1` 开关；
  `AUTO` 默认行为与 Stage C 逐位不变（全量测试 92 通过）。
- 语料：45 条真实谱（旧 23 + 新 `real_eis` 子集 22）+ gaps20 + synth140，共 205 条。
- 脚本/数据：
  - 影子：`research/tools/staged_d7_feature_gate.py` → `research/synth_bank/staged_d7_feature_gate.json`
  - 分析：`research/tools/staged_d7_feature_gate_analyze.py` → `..._summary.json` / `..._analyze.out`
  - 基线：`staged_d6_slowtau_shadow.json`（real45）、`_slowtau_gaps20.json`、`_slowtau_synth140.json`

## 1. 规则（开关打开时）

`fit_route.py` 新增：

- `L_TOPOLOGY_P` = 9 个含 L 的 P 拓扑：`P-2arc-LR, P-3arcRL, P-3branch, P-4branch,
  P-ads, P-arcLpar, P-arcRL, P-arcRL-mix, P-arcRL1`；
- `inductive_evidence(ft)`：与 `route_models` 的 L 触发同口径（同阈值、同函数）——
  有界 Im>0 回环带（`loop_amp/loop_pts`）∪ 低频 Im>0 占比（`lf_im_frac/med`）∪
  串联 L 软证据（`series_l_evidence`：Bode 高频相位 >8° 或最高 3 点 Im>0 过半）；
- `escalation_batches()`（以及非 P9 的 `escalation_pool`）在门开且**无感抗证据**时，
  从二档池 b1/b2 删掉 `L_TOPOLOGY_P`；不带 L 的 P（P-RW/P-2arc-Win/P-par2-W）与
  V/NA 核心不动。

## 2. Bode 图能不能用来判断？

**能，但只能当"特征是否出现/残差结构"的判据，不能替代可辨识性判断。**

`inductive_evidence` 里三项其实都是 Bode/相位量（`hf_phase` 是 top-20% 点的相位中位，
`top3_im_pos` 是相位过零，`lf_im_frac` 是低频相位正占比）。实测相位判别非常干净：

| 组 | 数据正 Im 点数 | Bode 高频相位 `hf_phase` | 相位最大值 | 相位最小/形态 |
|---|---|---|---|---|
| MoO3 14 条（OER/环氧化） | 0（全 61 点） | **−3.7 ~ −4.6°** | −2.0 ~ −3.8° | 全程容性；−8.5°~−64.6° |
| 2EMC 9 条（有真实电感环） | 15–22 | **+28.5 ~ +33.3°** | +63.8° | 高频回环可见 |
| 21700 `z15422339` 6 条 | 7–8 | **+9.1 ~ +9.6°** | +22.1° | 感抗尾可见 |
| 新 LCO `z3633835` 多数组 | 1–8 | −10.2 ~ −3.5° | 低 | 部分只有 1 点（如 state_I） |

- **判断感抗**：Bode 相位在任意频段 >0（或高频趋于正）→ 有电感特征；MoO3 14 条全部
  没有任何相位正区，失败得非常明确；2EMC/21700 的相位抬升一眼可分。
- **比 Nyquist 灵敏**：Nyquist 上高频 10 Ω 级的小结构被压在原点上，而 Bode 是相对量。
  例：`MoO3-OER-0.8V`，`P-arcRL-mix` 的相位残差 RMS 0.37°（>1 kHz 0.42°），
  池内最优 V `V-K1-ZARC-W` 是 1.29°（>1 kHz 1.76°）——差异肉眼在 Nyquist 看不到，
  在 Bode 相位上清楚可见，这就是它 BIC 赢 215 的原因。
- **但 Bode 救不了"图很简单却选复杂电路"**：5 条 P-chosen 的 Bode 相位都是平滑下降
  （单压扁弧 + 低频抬升），没有任何额外的相位谷/回环；其中 **4 条**（OER-0.9/1.0、
  环氧化-1.2/1V）的 Bode 相位残差反而是被硬门剔掉的 V-K3-ZARC 更小
  （0.46 vs 0.62°、0.92 vs 1.43°、0.33 vs 0.56°、1.21 vs 1.68°），P 只是"唯一过门者"。
- 结论：Bode 相位可作为**特征存在性/残差结构**的好判据（lock 进证据层），
  但 Bode 上看不出额外形状时，复杂拓扑只能靠"可辨识性 + 必要性"而不是 Bode 来裁决。

## 3. 影子结果（门开 vs 门关）

| 语料 | 门开/关 | chosen 变 | Rwp 变好/差 | 状态变化 | 备注 |
|---|---|---|---|---|---|
| real45 | 28 / 17 | **7**（全在门关组） | 1 / 6 | 2 | 5 MoO3 P-chosen + ID0001(C) + state_I(A→C)；另有 epox-0.9 B→A（仅状态） |
| gaps20 | 4 / 16 | **6** | 1 / 4 | 4 | G09/G10/G14/G17 退化明显 |
| synth140 | 36 / 104 | **36** | 0 / 34 | 17 | 真值命中 32→17；门关的 34 条 L 真值 15→0 |

**真实谱变化（全是门关组）**：

| 谱 | 改前 chosen/state/Rwp | 改后 chosen/state/Rwp | 退化比 |
|---|---|---|---|
| MoO3-OER-0.8V | P-arcRL-mix / A / 1.018 | N-nested2-R / A / 1.640 | 1.61× |
| MoO3-OER-0.9V | P-2arc-LR / C / 1.201 | N-nested2-R / C / 1.981 | 1.65× |
| MoO3-OER-1.0V | P-arcLpar / C / 2.734 | V-K1-ZARC-W / C / 3.205 | 1.17× |
| MoO3-环氧化-1.2V | P-3branch / B / 1.227 | V-K2-ZARC / B / 1.334 | 1.09× |
| MoO3-环氧化-1V | P-arcLpar / C / 3.348 | V-K1-ZARC / C / 4.354 | 1.30× |
| z15795175:ID0001 | P-arcRL1 / C / 1.465 | P-par2-W / C / 1.428 | 0.97× |
| z3633835:state_I (1 正 Im 点) | P-arcRL / A / 3.781 | V-K2-ZARC / C / 4.738 | 1.25×（A→C） |
| MoO3-环氧化-0.9V（仅状态） | V-K2-ZARC / B | V-K2-ZARC / A | 只是把 P-L 竞争剔掉后变"唯一可采纳" |

**合成谱代价（说明硬门太粗）**：

- gaps20：G09 `P-arcRL-mix B 0.370 → N-nested2-R B 3.521`（9.5×，真值电路含 L）；
  G10 `P-arcLpar A 0.383 → P-2arc-Win A 0.899`（2.35×，真值 p45a 含 L）；
  G14 1.49×；G17 1.31×；G03/G20 ≈1.0×。
- synth140：36/140 chosen 变，中位 Rwp ×1.52，17/41 ≥2×，最大 S063 0.401→8.745（21.8×）、
  S075 0.860→13.171（15.3×）。真值命中 32→17：**门关的 34 条 L 真值全部丢命中（15→0）**，
  门开的 16 条 L 真值 7→7 不变，无 L 谱（90 条）10→10 不变。

## 4. 为什么不能直接启用：隐藏 L 真值

这些反例（G09/G10/大量 synth L 真值）的数据里总相位从未转正，但电路里 L 是真的——
原因是 L 在并行 Q 的掩盖下只改变局部相位/曲率（`ωL~R` 的感抗峰被容性弧压住），
总 Im(Z) 仍为负。**"数据没有正 Im" ≠ "数据里没有 L"**，特征不可见只说明
"该谱单靠数据无法区分有无 L"，不是"可以据此把 L 模型剔掉"。
因此本实验门**只保留为默认关的开关**，不启用。

## 5. 下一步建议（v2，待 shadow）

1. 改"硬剔池"为"**降级+证据标注**"：L 模型仍在池内；若 chosen 含 L 但
   `inductive_evidence=False` → 证据层加 `structure_unverified_L`，**禁止 A 态**；
   保留低残差解供查看（不再牺牲 G09/G10 这类拟合），但不再给"干净结论"。
2. **优势门槛**：门关时须同时满足「非 severe 可辨识（frac_best≥0.5、rel_se_R≤0.5、
   无近优多解）」+「相对最优非 L 可采纳候选 Rwp 优 ≥1.8×（或 ΔBIC 等效门槛）」才准选；
   否则回退非 L 最优。按本次数据，5 条 MoO3 的退化比 1.09–1.65× 全部落在门槛内会被回退，
   synth 的大优势真值（G10 2.35×、S063 21.8×、S072 9.18× 等）可保留。
3. **门口径对齐**：`custom=True` 的 P/V 现在 `frac_best<0.5` 只告警不硬剔
   （`fit_decide.py` 1208–1224，注释解释了怕误杀 V-K3 的 0.433%），至少应对
   `frac_best<0.5` 禁止 A/B 或与 D6 证据层硬标记联动；`rel_se>0.5` 的硬门目前只看
   `R*`，Q/n 的 65% 误差（如 OER-0.8 的 Q1）也要进证据。
4. **V 最优被硬门剔的路径单列**：CPE 贴界/Q 贴界/R1 ±97% 时先试 RC 对应体
   （V-K?-RC / C 弧形式），而不是让 8–9 参 P-L 成为"唯一过门者"；该情况目前无标记。
5. Bode：把 `hf_phase`、正相位点数/幅值、相位分段残差放进 `evidence`（D6 层），
   既用于感抗特征也存在性说明，但不作为硬分类器。

## 6. 复现

```bash
# 门开 shadow（205 条，6 workers，约 14 min）
python research/tools/staged_d7_feature_gate.py --workers 6 --fresh
python research/tools/staged_d7_feature_gate_analyze.py
# 默认（门关）全量测试
python tests/run_all.py --api     # 92 passed / 0 failed
```
