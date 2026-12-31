# P29：S2 分类实验——adopt「全池最优」参考按硬门原因分类（2026-12-31）

## 1. 实验做法

工具：`research/tools/adopt_ref_classify.py`；素材：三张 `sched_eval_*.json`（40 条有 chosen 的 sched 结果）+ `oracle_policy.models[m].hard`（每模型最多前 3 条、60 字截断）。输出 `research/synth_bank/adopt_ref_classify.json`。

- 先校验口径：sched L1 与 oracle_policy 对同模型 Rwp 一致 **793/796**（3 条差异来自 warm-start/C4 上下文，<0.4%），硬门原因可直接借用。
- 硬门原因细类：`unstable`（多起点不稳）/ `noconv`（未收敛）/ `rsdev`（Rs 偏差）/ `bound`（各种贴界）/ `se`（R 标准误）/ `tail`（弧尾外推）/ `tau`（τ 间距）/ `diff`（扩散项顶替）/ `other`。
  - **A 类（数值无效/退化）**＝unstable|noconv|rsdev|bound；**B 类（不可辨识/结构/窗口）**＝其余。
- 对每条结果复算 adopt 第一道门 `cur ≤ max(1.5×ref, ref+0.8)`：`old_ref` = 非 skipped 最小 rwp；`new_ref` = 按规则排除某些参考后的最小 rwp。中段侧翼第二道门无法离线复算（未模拟）。

## 2. 现状参考的分类（40 条）

| 旧参考（best_all）硬门类别 | 条数 | 细类计数（前 3 条截断，下限） |
|---|---:|---|
| 仅 A | 10 | bound 22、unstable 5、rsdev 3、noconv 1 |
| A+B | 15 | se 23、tail 8、other 5 |
| 仅 B | 14 | |
| 无硬门（参考就是可用候选） | 1 | |

→ **25/40** 条的「全池最优」参考本身带数值无效/退化类硬门。

## 3. 各候选规则的实测影响

| 规则（参考池排除） | adopt fail→pass 条数 | 新参考 = chosen 的条数 | 评价 |
|---|---:|---:|---|
| **broad**（A 全类：unstable/noconv/rsdev/bound） | **12/40**（moo3 2 / real22 6 / stress 4） | 12/12 | **否决**：门被架空，且会放行明显欠拟合的结果 |
| **bound 仅**（各种贴界） | 9/40 | 9/9 | **否决**（同上） |
| **unstable_noconv**（多起点不稳/未收敛） | **1/40** | 0/1 | **推荐**：只动 `MoO3-OER-0.8V`，新参考仍是 B 类真候选 |
| unstable_rsdev（再含 Rs 偏差） | 1/40 | 0/1 | 与上等价；Rs 偏差属物理合理性检查，不必动 |

为什么 broad 不行（两个反例，都来自表内数字）：

- `EDLC-0.30V`：chosen `V-K1-ZARC-Wo` rwp **16.22%**；旧参考 `V-K3-ZARC-L` rwp **1.05%**（R1/R3 贴上界 + 标准误 39480%，它退化成低阶等价模型，仍在参考里说明「数据可被更好解释」）。broad 规则下新参考变成 `P-arcRL-mix` 15.01%（弧尾外推，B 类），adopt 在 `16.22 ≤ 1.5×15.01` 下通过——把一个 **16% Rwp** 的欠拟合结果放成可采纳，显然错误。
- `ID1275` / `bio-ID1275`：chosen `P-RW` 16.54%，旧参考 `P-4branch` 7.93%（R1/R2 贴上界 + Rs 贴下界）；broad 规则下新参考直接回落到 chosen 自己（16.54%），adopt 恒过。

而 `MoO3-OER-0.8V` 的情形不同：

| | 模型 | rwp | 硬门原因 |
|---|---|---:|---|
| 旧参考 | `T18_bmdrt_nested3` | 0.73% | Rs 偏差 −100% + **多起点不稳（最优起点占比 0.25）** |
| 新参考 | `P-3branch` | 1.49% | 弧尾外推（结构/窗口，B 类，保留） |
| chosen | `V-K2-ZARC-Wo` | 1.58% | 通过硬门；与 `N-nested2-R`（1.64）ΔBIC 0.64 |

`T18` 的最优解只占 25% 起点，属「优化结果不可信」，拿它的 0.73% 当「缺结构」证据不成立；剔掉它后 chosen 1.58% 与 B 类参考 1.49% 只差 0.09pp，adopt 通过。预期 state **C→B**（不是 A：与 `N-nested2-R` 的 ΔBIC 0.64<6，落入等价集）。chosen 本身不变（V-K2-ZARC-Wo），BIC/召回指标不变。

## 4. 局限

- 表中 `hard` 只存前 3 条（`_oracle_summary` 的 `hard[:3]`），而「多起点不稳」在硬门顺序里排在贴界/SE 之后：40 条旧参考中 **20 条前 3 条不含 unstable/noconv**（可能被截断隐藏）。所以 **1/40 是下限**；真实影响需读线上完整 `diag[m]['hard']` 重跑确认。
- 未模拟中段侧翼第二道门（`adopt_gate` 的 mid_flank）与 `result_state` 的等价集/代理项；最终状态需真实重跑。
- 3/796 条 Rwp 与 oracle_policy 有微小差异（warm-start/C4 上下文），可能导致个别分类边界偏差。

## 5. 建议落法（待拍板）

在 `fit_decide.decide` 的 `adopt_pool` 上排除**优化结果不可信**的候选（硬门含 `多起点不稳` / `未收敛`），保留贴界/SE/弧尾等：

```python
# 示意：只剔除「优化器结果不可信」的参考（不改硬门、不改 chosen）
adopt_pool = [m for m in order
              if not (fits[m].get('params') or {}).get('unconverged')
              and not any(('多起点不稳' in str(h) or '未收敛' in str(h))
                          for h in (diag.get(m) or {}).get('hard') or [])]
```

验证清单：单测（`adopt_gate`/`decide` 固定桩）+ 三张 `sched_eval` 表（chosen/BIC 不应变，只 OER-0.8V 的 state/adopt 变）+ route pilot 42 条重跑（看 `on` 状态列，预期仅 OER-0.8V C→B）+ `run_all` 全套。若验证通过可作为默认；否则保留 `BMDRT_ADOPT_REF=legacy` 回滚开关。

## 6. 测试

新增 `tests/test_adopt_ref_classify.py`（`classify` 细类/规则口径，1 项），core 注册；`research/tools/adopt_ref_classify.py` 可重复产出 `adopt_ref_classify.json`。

- `runtime/python.exe tests/run_all.py`（core）＝ **187 通过，0 失败**（146.5 s）。本实验未改生产代码（`fit_decide` / `adopt_gate` 均未动）。
