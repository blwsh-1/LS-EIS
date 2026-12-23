# MoO3 14 条序列：直接跑 V 族 vs 自动决策（AUTO）A/B（2026-12-23）

- 数据：`state.json` 中 OER 0.7–1.3V（7 档）+ 环氧化 0.7–1.3V（7 档），共 14 条（不含 `_clean` 重复），与 `MOO3_SERIES_CONSENSUS_2026-12-21.md` 同一语料
- 代码：`e456eb7`（`policy=p9_v1`），生产代码零改动
- 路径 A：`fe.fit_spectrum(f, zre, zim, models=['V'], auto=True)` → V 族 18 模型（VK_SCAN）+ `auto_L` 按需补 `-L`，C4 剪枝
- 路径 B：`fe.fit_spectrum(f, zre, zim, models=['AUTO'], auto=True)` → 指纹首轮 + 二档池 20 核心拆批（16+4）+ P3/P9 软证据与竞争早停
- 执行：6 workers、每 worker 单线程 BLAS、worker 内对同一谱成对顺序跑两路径；wall 177.1 s
- 结果：`research/synth_bank/moo3_vs_auto_ab.json`，脚本 `research/tools/moo3_vs_auto_ab.py`

## 1. 一句话结论

**自动决策（AUTO）用时多得多：累计 740.6 s vs V 族 160.5 s（4.61×，多 580.1 s，均值 52.9 s vs 11.5 s）**；但结果并非单边占优：**AUTO 在 6 条上 Rwp 明显更好（最大 8.38×，环氧化-0.7V 34.39%→4.10%），V 族在 3 条上更好（最大 OER-0.7V 2.018% A vs AUTO 2.974% C）**，5 条完全相同。14 条里 AUTO 的 C 态更多（8 vs 6），与旧共识报告「无单一拓扑共识」一致。

## 2. 用时对比

| 指标 | V 族 | AUTO | 倍数 |
|---|---|---|---|
| 累计 fitted secs | **160.5 s** | **740.6 s** | **4.61×** |
| 均值 / 中位 | 11.5 s / 10.0 s | 52.9 s / 54.5 s | 4.61× / 5.45× |
| 范围 | 5.86–22.96 s | 29.91–68.90 s | — |
| 实际拟合调用数 | 161（另 C4 剪枝跳过 91） | 316（另 `prefit` 复用 264） | 1.96× |
| 单次拟合均耗时 | 1.00 s | 2.34 s | 2.34× |
| 早停 / 扩池 | — | **0 / 14**（全 `full_pool`） | — |

**为什么 AUTO 慢 4.6×**：① 14 条真实谱 Rwp 1–34% 远高于噪声估计 `max(1.40·noise, 0.5)`，全部扩池且 **0 早停**（`stopped_by` state 8 / conditions 6），批二必跑；② 候选池从 V 族 18 个扩到 21–23 个（含 P/NA 多支路模型），实际调用 316 vs 161；③ P/NA 模型本身单次拟合更贵（多起点、参数多、常见病态条件数），单次均耗时 2.34 s vs 1.00 s。`prefit` 复用 264 次已避免了首轮/批一重复计算，否则更慢。

## 3. 结果对比（14 条逐条）

| 谱 | V 族 chosen / state / Rwp / secs | AUTO chosen / state / Rwp / secs | Rwp 比（V/AUTO） |
|---|---|---|---|
| MoO3-OER-0.7V | `V-K2-ZARC-W` A 2.0181 / 7.6 s | `V-K1-ZARC-W` C 2.9738 / 55.8 s | **0.679（V 更优）** |
| MoO3-OER-0.8V | `V-K1-ZARC-W` C 2.6597 / 12.3 s | `P-arcRL-mix` A **1.0180** / 64.9 s | **2.613（AUTO 更优）** |
| MoO3-OER-0.9V | `V-K1-ZARC-Ws` C 2.2243 / 13.1 s | `P-2arc-LR` C **1.2007** / 68.9 s | **1.853** |
| MoO3-OER-1.0V | `V-K1-ZARC-W` C 3.2045 / 14.4 s | `P-arcLpar` C **2.7335** / 49.1 s | **1.172** |
| MoO3-OER-1.1V | `V-K1-ZARC-W` C 1.6229 / 7.3 s | `V-K1-ZARC-W` C 1.6229 / 59.6 s | 1.000 |
| MoO3-OER-1.2V | `V-K2-ZARC` A 1.3316 / 23.0 s | `V-K2-ZARC` B 1.3316 / 54.6 s | 1.000（state A→B） |
| MoO3-OER-1.3V | `V-K1-ZARC-W` A 2.3113 / 19.7 s | `N-nested1-Ws` A **2.1922** / 45.9 s | 1.054 |
| MoO3-环氧化-0.7V | `V-K1-RC` C **34.3919** / 9.8 s | `P-par2-W` C **4.1047** / 47.7 s | **8.379（AUTO 更优）** |
| MoO3-环氧化-0.8V | `V-K1-ZARC-Ws` A **1.7066** / 10.1 s | `V-K1-ZARC-W` C 2.1196 / 65.4 s | **0.805（V 更优）** |
| MoO3-环氧化-0.9V | `V-K2-ZARC` B 2.2787 / 7.3 s | `V-K2-ZARC` B 2.2787 / 48.6 s | 1.000 |
| MoO3-环氧化-1V | `V-K1-ZARC-Ws` A **3.2067** / 5.9 s | `P-arcLpar` C 3.3475 / 58.7 s | **0.958（V 更优）** |
| MoO3-环氧化-1.1V | `V-K1-ZARC-W` C 1.9735 / 6.7 s | `V-K1-ZARC-W` C 1.9735 / 54.5 s | 1.000 |
| MoO3-环氧化-1.2V | `V-K2-ZARC` A 1.3335 / 6.3 s | `P-3branch` B **1.2267** / 37.0 s | 1.087 |
| MoO3-环氧化-1.3V | `V-K1-ZARC-W` A 1.7799 / 16.9 s | `V-K1-ZARC-W` B 1.7799 / 29.9 s | 1.000（state A→B） |

**汇总**：chosen 相同 5/14、state 相同 7/14、Rwp 相同 5/14；AUTO Rwp 更优 6 条、V 更优 3 条。均值 Rwp V 4.432% vs AUTO 2.136%（被环氧化-0.7V 的 V-K1-RC 34.39% 严重拉高）；中位 2.121% vs 2.047%（接近）。状态分布：V A7/B1/C6，AUTO A2/B4/C8。平均可采纳候选数：V 3.6，AUTO 9.6。

## 4. 关键解释

1. **AUTO 的大胜来自跨族候选**：环氧化-0.7V 在 V 族里只有 `V-K1-RC` 勉强过数值门（34.39%），AUTO 扩到 P/NA 后 `P-par2-W` 把 Rwp 降到 4.10%；OER-0.8V 由 V 族 2.66% C 变为 `P-arcRL-mix` 1.018% A；OER-0.9V 由 2.22% 降到 1.20%。
2. **V 族反超的 3 条是 AUTO 二档池的覆盖缺口**：AUTO 二档池 20 核心中 V 族只含 `V-K1-ZARC-W`，**不含 `V-K2-ZARC-W`、`V-K1-ZARC-Ws` 等 V 弧组合**；OER-0.7V 的 `V-K2-ZARC-W` 2.0181% A、环氧化-0.8V/1V 的 `V-K1-ZARC-Ws` 1.7066%/3.2067% A 都没进 AUTO 候选池，所以 AUTO 只能退而选 `V-K1-ZARC-W` 或 P 族并判 C 态。这与 `MOO3_SERIES_CONSENSUS_2026-12-21.md` 中「V-K1-ZARC-W 只是可用兜底、无单一拓扑共识」的结论一致。
3. **AUTO 的 C 态更多（8/14）**：扩池后 P/NA 候选把「全池最优」压低，而唯一过数值门的候选仍达不到 `1.5×` 与 `+0.8pp` 采纳门槛 → 判 C（不可采纳，参数不要引用）。V 族池小，更容易出现 A 态，但可能只是「在小池里最优」。
4. **取舍**：只要快速看 V 族连续谱趋势，直接跑 V 族约 11.5 s/条、A 态偏乐观；要比较 P/NA 并给出诚实的不可采纳声明，必须用 AUTO（~53 s/条），且当前 14 条 MoO3 不支持唯一拓扑结论，应优先做数据质量/跨条件不变量分析而非继续加模型。

## 5. 复现

```bash
cd "D:/bmdrt_fit/LS拟合绿色版"
python research/tools/moo3_vs_auto_ab.py --workers 6
```
