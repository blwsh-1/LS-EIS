# 弧尾外推硬门补齐理想 C 弧（`_slow_tau` 的 C/R 配对）：修改、回归与受影响谱

- 日期：2026-12-23
- 触发：MoO3 14 条 P 族 vs V 族核查发现 `MoO3-环氧化-0.7V` 的 `P-par2-W` 以理想 C 弧
  `(C|R)` 构成的 3 段 RC 逃过「弧尾外推」硬门（`_slow_tau` 只认 `Q{i}/R{i}/n{i}` 与
  `taus/taud`，不认 `C{i}/R{i}`），而同谱的 V-K1-ZARC-W 因 τ 超窗被同一道门剔掉。
- 改动文件：`app/panel/fit_decide.py`（`_rc_pairs()` 新增 + `_slow_tau()` 增补 C 弧分支）；
  `tests/test_result_state.py`（新增 `test_rc_arc_slow_tau`）。

## 1. 改了什么

1. `_rc_pairs(model)`：按模型电路串（`MODELS[m]['spec'] / ['circuit']`）解析同一括号组里
   **恰好一个 C 与一个 R 直接并联**的 `(C|R)` / `(R|C)` 组；参数编号按元件在串中出现顺序
   （首个 R 为 `Rs`，与 `build_circuit` 一致；`ARC` 展开占一个 R 编号）。裸露 C
   （P-4branch 外层 `C1`）与纯串联 C（T12_RQ_C）不配对；配对结果仅在名字都在
   `param_names` 时采信，带缓存。
2. `_slow_tau(params, model)`：除原有 Q 弧 `(R·Q)^(1/n)` 与 `taus/taud` 外，新增 C 弧
   `τ = R·C`（用 `_rc_pairs` 的配对）。硬门阈值、文案、语义一律未动。

配对实测：

| 模型 | 电路 | 配对 | 备注 |
|---|---|---|---|
| P-par2-W | `R+((C|R)|(C|R))+(C|R)+W` | C1→R1, C2→R2, C3→R3 | 三段理想 RC |
| P-4branch | `R+(C|((C|R)+R)|(R+L)|(R+L))` | C2→R1 | 外层裸露 C1 不配对 |
| T14_RQ_RC | `R + ARC + (R|C)` | C1→R2 | 先占 R1 的是 ARC |
| V-K1-RC / V-K2-RC | `R+(R|C)` / 两段 | C1→R1 / C1→R1,C2→R2 | |
| T12_RQ_C | `R + ARC + C` | 无 | 串联 C 非 Debye 弧 |
| P-RW / V-K1-ZARC-W / N-nested1-Ws / X-QSER-K1-ZARC-W | 无 C | 无 | 不受影响 |

## 2. 回归验证

| 语料 | 数量 | 结果 |
|---|---|---|
| `tests/run_all.py --api` | 92 项（含新增 `test_rc_arc_slow_tau`） | **92 通过 / 0 失败**（91.8 s） |
| synth140（Stage C 归档对照） | 140 | **0 差异**（chosen/state/rwp_w/搜索边界） |
| gaps20（Stage C 归档对照） | 20 | **0 差异** |
| real22（Stage C 归档对照） | 22 | **1 条**：`MoO3-环氧化-0.7V` chosen 变（state 不变） |
| 45 条 shadow（旧 23 真谱 + 新 `real_eis` 子集 22，AUTO 与 AUTO_REAL 各跑一遍） | 45×2 | AUTO 与 AUTO_REAL 始终一致；**3 条**记录的 admissible 集变化，其中 **1 条** chosen 变 |

（回归脚本：`research/tools/route_prod_eval.py --gaps/--synth`、`route_real_eval.py`、
`research/tools/staged_d6_slowtau_shadow.py`；产物在 `research/reports/_slowtau_*.json`、
`research/synth_bank/staged_d6_slowtau_shadow.json`。）

## 3. 受影响谱（全部）

| 谱 | 改前 | 改后 | 门槛依据（新 `_slow_tau`） |
|---|---|---|---|
| **MoO3-环氧化-0.7V**（real22 / moo3_14 / D4 补测对象） | chosen `P-par2-W` / **C** / Rwp 4.105%；admissible 5：`P-par2-W, N-nested1-Ws, T15_bmdrt_adr, P-4branch, P-RW` | chosen **`T15_bmdrt_adr`** / **C** / Rwp 5.103%；admissible 3：`N-nested1-Ws, T15_bmdrt_adr, P-RW` | P-par2-W 最慢 C 弧 C2-R2 τ=5.756 s → 0.0277 Hz < f_min/2=0.05 Hz；P-4branch C2-R1 τ=13.66 s → 0.0116 Hz 同被剔 |
| MoO3-OER-1.3V | chosen `N-nested1-Ws` / A / Rwp 2.192%（不变）；admissible 5 | admissible 4（少 `P-4branch`） | P-4branch C2-R1 τ=13.04 s → 0.0122 Hz < 0.05 Hz；其 P-par2-W 三段 τ 都在 95–5679 Hz 窗内，保留 |
| 新谱 `z3633835:EIS_state_IV_35C02__first`（f_min=0.02 Hz，arc_closed=False） | chosen `P-par2-W` / C / Rwp 2.802%（不变）；admissible 8 | admissible 7（少 `P-4branch`） | P-4branch C2-R1 τ=9963 s → 1.6e-5 Hz < 0.01 Hz；P-par2-W τ=0.0030 s（53 Hz）在窗内，保留 |

其余 44 条 shadow 谱、synth140 与 gaps20 全部 0 差异。

### 3.1 MoO3-环氧化-0.7V 改判细节

- P-par2-W 新硬门：`弧尾外推（最慢过程峰位 0.0277 Hz < f_min/2=0.05 Hz）`；P-4branch：
  `弧尾外推（最慢过程峰位 0.0116 Hz < f_min/2=0.05 Hz）`。
- 剩余通过门者：`N-nested1-Ws`（BIC −781.88，diffusion=Ws）、`T15_bmdrt_adr`（BIC −781.74，
  diffusion=None）、`P-RW`。BIC 近优（ΔBIC=0.1<6）内简约优先（同 K、无扩散档）→ 选
  `T15_bmdrt_adr`；其 Rwp 5.103% 是全池最优 2.144%（`P-3arcRL`）的 2.38×，采纳门槛不过
  → **状态仍 C**（"拟合最优但不可采纳"），`Rct/τ` 仍不可引用；`diagnostics` 不变
  （`window_insufficient=True`、`tail_extrapolation_rejected=True`、band 证据）。
- 这与 D4 的方向一致：该谱弧尾在窗外，本就不该由逃门的 8 参 `/ 3 段理想 RC` 给出可采纳结果；
  真正的判据仍是 D4 的 ~0.003 Hz 低频补测。
- QSER-W shadow（AUTO_REAL 的 `route['shadow']`）：X-QSER-K1-W 仍为 Rwp 4.392 / C、仍
  `would_change_chosen=True`，`shadow_state` 仍 C；只是相对主选的 ΔBIC 从 +2.1 变为 −41.4
  （主选 BIC 从 −825.2 移到 −781.7），shadow admissible 少了 P-par2-W/P-4branch，影子结论不变。

### 3.2 没有受影响的"看起来应该受影响"的对照

- `gaps20` 的 `G04_p44a`（真值就是 `R+((C|R)|(C|R))+(C|R)+W`，P-par2-W 仍 chosen / A）：
  三段真 RC 峰位在 10 / 500 / 3000 Hz，窗内闭合，`arc_closed=True`，门不触发——**没有把
  C 弧模型的正确命中误杀**。
- `gaps20` 的 `G02_p32`、`G19_p50e`（V-K1-RC / B）：拟合的 RC 峰位在窗内，未触发门，0 差异。
- `MoO3-环氧化-0.8V` / `-1V` 等：P-par2-W 的拟合 τ 在窗内或 `arc_closed`，admissible 未变。

## 4. 影响与保留

- 只补齐「已声明的硬门」对一类模型的漏检，未改阈值、未改打分、未新增模型；`AUTO` 与
  `AUTO_REAL` 同步生效（同一 `decide`）。
- `Stage C` 冻结快照 `delivery/P9_2026-12-23/` 未改动；本修正使生产 AUTO 在 182 条 Stage C
  语料里 1 条（`MoO3-环氧化-0.7V`）的 chosen/权重 Rwp 与旧归档不同、**state 不变**，如需重新
  冻结归档可另开一次 refresh。
- `P-par2-W` 在低窗谱上不再以「低 Rwp」充当可采纳候选；它是否仍适合留在二档池——建议保留
  （高窗/宽频 C 弧真值如 G04 仍需要它），只是不再能通过逃门拿 chosen。
- 仍未做/未变：Ws 入池（需 seed 稳定映射）、D7 真实谱早停、D4 低频补测；`fit_auto_real.py`
  的 QSER-W shadow 逻辑未改。

## 5. 复现

```bash
python tests/run_all.py --api          # 92 passed
# Stage C 182 条 AUTO 回归（需单线程 BLAS）
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
  python research/tools/route_prod_eval.py --gaps --workers 5 --out research/reports/_slowtau_gaps20.json
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
  python research/tools/route_prod_eval.py --synth --workers 5 --out research/reports/_slowtau_synth140.json
python research/tools/route_real_eval.py --workers 5 --out research/reports/_slowtau_real22.json
# 45 条（旧 23 + 新 22）AUTO vs AUTO_REAL
python research/tools/staged_d6_slowtau_shadow.py --workers 4 --fresh
```
