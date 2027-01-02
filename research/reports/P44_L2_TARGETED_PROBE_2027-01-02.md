# P44：L2 定向补起点探针 v1（Q15 漏优盆地靶标）

日期：2027-01-02
代码：`app/panel/fit_sched.py`（`l2_probe_one` / `l2_rescue` / `fit_spectrum_sched` 接入），
`app/panel/fit_coverage.py`（`promoted_by` 增 `l2_probe`），`app/panel/fit_route.py`（`sched_summary` 记 L2）
开关：默认开；回滚 `BMDRT_SCHED_L2=0`（或 `SCHED_L2=0`）
入口默认不变：生产 `BMDRT_SCHED=off` 仍不经过调度器；本改动只影响 `BMDRT_SCHED=shadow/on`、`AUTO_SCHED/AUTO_SHADOW` 与评估工具。

## 1. 目标与根因

Q15 回放（P42）中最大的两条调度退化均为 **L0→L1 晋级漏优盆地**（P 族 9 参多盆地模型）：

| 谱 | prod 的 chosen（全过门） | L0 粗拟合结果 | shadow 旧结果 |
|---|---|---|---|
| `ID0059` | `P-2arc-Win` BIC −6714.145 A | `P-2arc-Win` L0 −5496.3（rwp 0.625%，`frac_best=0.25`，软门 Rs SE 285%）→ 未晋级 | `P-arcRL1` −6341.17 A（+372.98） |
| `ID0350` | `P-2arc-LR` −6376.197 A | `P-2arc-LR` L0 −6354.1（软门 Rs SE 332%、R3 SE 169%）→ 未晋级 | `P-arcRL1` −6112.30 A（+263.90） |
| `ID0875` | `P-ads` −6712.805 B | `P-ads` L0 −5531.7（`pre_hard=[]`，`frac_best=0.25`）→ 排名靠后未晋级 | `X-QSER-K2-ZARC-W` −6668.16 B（+44.65） |
| `ID0991` | `P-3branch` −6516.679 B | `P-3branch` L0 −4129.0（clean 但坏盆地）→ 未晋级 | `X-RSER-K2-ZARC-W` −6479.48 B（+37.20） |

机制核实：
- P 族无 DRT 结构化初值，且 L0 用 `tol=1e-3 / max_nfev=80`；L1 全质量拟合（tol 1e-9）在同样模型上能稳定回到好盆地
  （`P-2arc-Win` −6714.01、`P-ads` −6712.80、`P-2arc-LR` −6376.20、`P-3branch` −6516.68）。
- 单纯加大 L0 起点数无效：`fit_core` 早停在前 4 个起点同盆地即触发（坏盆地 rwp 0.22%–0.63% 仍低于
  `EARLY_STOP_RWP=3%`），实测 `P-2arc-Win`/`P-2arc-LR` 把 n_starts 从 8 加到 24，BIC 逐位不变
  （−5496.33 / −6575.61）。
- 只把 L0 容差降一点也不够（`P-ads` tol=1e-5/nfev=300 仅 −6371.6，仍进不了 P 族前二）；因此需要
  **全质量容差 + 独立初值** 的定向探针，而不是继续堆 L0 起点。

## 2. 实现（`l2_probe_v1`）

1. **触发对象**：初始 `promote()` 后未进 L1 池的退火探针族候选（默认 `SCHED_L2_PROBE_FAMILIES=P`；
   P 族 13 个模型含 `T15_bmdrt_adr`），按 L0 BIC 升序逐个探测；跳过 `timeout/error/not_run`。
2. **探针 `l2_probe_one`**：`fit_one_cached(n_starts=1, seed=model_seed(m)+50037, tol=默认 1e-9,
   max_nfev=300, diag=True)`——独立 seed、全质量容差、单起点（模型自身 init）。`max_nfev=300` 实测与无上限
   同解（`P-2arc-Win`/`P-ads`/`P-3branch` 均逐位相同），把 P-3branch/P-arcRL-mix 这类重候选成本压到 ≈1/4。
3. **只改晋级排序证据**：探针结果按 `_l2_rec_better` 更新晋级用记录（**clean 优先于更低 BIC 的 dirty**，同级取低 BIC）；
   不写入 `fits/ranking/chosen`，仍由随后 L1 正式多起点拟合 + 硬门判决。
4. **L2 只增不减**：保留原 `promote()` 池全部成员，仅把探针改判后新晋级者**追加**进 L1 池，
   `promoted_by` 记 `l2_probe`。不重新 promote 后整体替换，避免新候选挤掉原池成员。
   （反例：非加性实现曾使 `ID0117` 新晋级 `P-3branch` 挤掉 `P-2arc-LR`，chosen 从 −8382.977 退到 −8317.908，
   +65 BIC；改为加性后该谱逐位恢复。）
5. **帽与记账**：`SCHED_L2_EXTRA_STARTS_CAP=16`、`SCHED_L2_TIME_S=15`（本批所有评估 `l2_truncated=0`，
   实测最大 8.87 s）；超限写 `l2_truncated` + `remaining`。L2 跑过时 coverage `stage='l0+l1+l2'`，
   写 `l2_policy / l2_truncated / l2_truncated_models / l2_probed_models / l2_promoted`；
   `sched['l2']` 记 `probed / improved / promoted_new / starts_used / elapsed_s / probe_max_nfev /
   pool_n_before / pool_n_after`；`sched_summary`（shadow_sched）同步携带。
6. **开关**：`BMDRT_SCHED_L2=0`（或 `SCHED_L2=0`）关闭时 `l2_policy='off'`、不探针、`stage='l0+l1'`，与旧行为一致。

**未实现（如实保留）**：规格 §8 的规则 1/2（L1 后近优/不确定候选加起点重拟合）与规则 3（注册表 1-hop 邻域补查）
本轮未做（首批 Q15 靶标均为 P 族晋级漏，P 无注册表邻边）；DE 复核仍走既有 `_de_check_top`，未上完整 DE。

## 3. 验证：Q15 全 107 条真实谱复评

对 Q15 回放样本全部 **107 条** 用 `fit_spectrum_sched`（`l0_budget_s=300`, `BMDRT_SEED_MODE=model`）
逐条重跑，与旧 shadow 逐字段对比（工具 `research/tools/l2_probe_eval.py`，`--subset changed27|rest67`）：

- **仅 4 条改判，全部是漏优盆地靶标；其余 103 条 chosen/state 逐条不变**（含无 state-only 变化）：

| 谱 | 旧 shadow | 新 L2 | prod | 新 vs prod ΔBIC | L2 新晋级 |
|---|---|---|---|---|---:|---|
| `ID0059` | `P-arcRL1` −6341.17 A | **`P-2arc-Win` −6714.145 A** | `P-2arc-Win` −6714.145 A | 0.00 | P-2arc-Win |
| `ID0350` | `P-arcRL1` −6112.30 A | **`P-2arc-LR` −6376.197 A** | `P-2arc-LR` −6376.197 A | 0.00 | P-2arc-LR |
| `ID0875` | `X-QSER-K2-ZARC-W` −6668.16 B | **`P-ads` −6712.805 B** | `P-ads` −6712.805 B | 0.00 | P-ads |
| `ID0991` | `X-RSER-K2-ZARC-W` −6479.48 B | **`P-ads` −6515.869 B** | `P-3branch` −6516.679 B | +0.81 | P-ads, P-arcRL-mix, P-arcRL1 |

- 107 条汇总：L2 探针耗时均值 **2.91 s/谱**、最大 8.87 s、`truncated=0`；**106/107 条**探针找到比 L0 更低 BIC
  的 P 族解，**60/107 条**因此有 P 候选新晋级进 L1 池，但仅上述 4 条改变 chosen（其余新晋级候选在 L1 正式拟合后
  不改变判决）。
- 相对 prod 的尾部（按 BIC 差）：新调度比 prod 差 **6 条**，最大 **+6.02**（`EIS_state_IX_25C05__first`，旧 shadow
  同样 +6.02；状态 B 优于 prod 的 C）；`ID0991` 为 +0.81；其余 4 条为 +0.37～+0.63。旧 shadow 相对 prod 的
  最大 +372.98（`ID0059`）与 +263.90（`ID0350`）已消除；比 prod 好的 18 条不变。

## 4. 验证：main42 无缓存配对计时与判定（L2 关闭 vs 默认开）

同机 `cache_dir=''`、6 workers、`sched_eval --tasks sched` 与 L2 前无缓存基线逐谱配对
（旧表 `research/synth_bank/sched_eval_{ds}_uncached.json`，新表 `l2_main42_*_uncached.json`）：

| 数据集 | n | 旧 sched 均墙钟 | 新 sched 均墙钟 | Δ均墙钟 | L2 均/最大 | 新晋级谱数 | chosen/state/BIC 变化 |
|---|---:|---:|---:|---:|---:|---:|---|
| moo3 | 14 | 58.06 s | 63.63 s | +5.57 s | 3.09 / 5.77 s | 5 | **0** |
| real22 | 22 | 48.94 s | 53.31 s | +4.37 s | 2.03 / 4.11 s | 13 | **0** |
| stress | 6 | 63.18 s | 68.82 s | +5.64 s | 1.75 / 3.34 s | 4 | **0** |
| **42 合计** | **42** | **54.01 s** | **58.96 s** | **+4.95 s** | **2.35 / 5.77 s** | 22 | **0** |

- 42 条门禁指标全部保持：`silent_miss=0`、`admissible_recall=1.000`、`regret_bic` 中位 0 / 最大 5.93、
  `l0_false_kill_band=1`；均值 **58.96 s** 仍 ≤60 s 且为 prod 无缓存均值 71.08 s 的 **0.83×**（≤1.1×）。
- L2 净开销 = 探针均 2.35 s + 因加性池平均多 0.36–0.83 个 L1 拟合（约 +2.6 s）；无截断。
- 加性池不会挤出原池成员，因此 main42 chosen/state/BIC 零变化；主表旧基线结论继续成立。

## 5. 产物与测试

| 类型 | 路径 |
|---|---|
| 代码 | `app/panel/fit_sched.py`、`app/panel/fit_route.py`、`app/panel/fit_coverage.py` |
| 新增测试 | `tests/test_l2_probe.py`（4 项，已注册 `tests/run_all.py`） |
| 评估工具 | `research/tools/l2_probe_eval.py`、`research/tools/sched_eval.py`（补记 `l2/l2_elapsed_s`） |
| 结果 | `research/synth_bank/l2_main42_{moo3,real22,stress}_uncached.json`、`l2_main42_summary.json`、`l2_probe_eval_primary.json`、`l2_probe_eval_changed27.json`、`l2_probe_eval_rest67.json`、`l2_probe_eval_107_summary.json` |
| 文档 | `docs/候选覆盖与调度规格_2026-12-30.md` §8、`docs/优化计划.md` |

核心测试套件 **227 通过 / 0 失败**（见提交前日志）。回滚：`set BMDRT_SCHED_L2=0`。

## 6. 结论与后续

- **采纳 `l2_probe_v1` 为调度器默认 L2（晋级前 P 族定向补起点探针）**：Q15 全 107 复评只改判 4 条靶标且
  全部与 prod 持平/更优，main42 判定零回退，门禁指标全部保持，无缓存均墙钟 +4.95 s（58.96 s 仍达标）。
- 仍不切生产 `BMDRT_SCHED=off` 默认（Q17 线上自然新增观察期未满足；完整 L2 规则 1–3 与 DE 未做）。
- 后续候选：L2 规则 1/2（近优/不确定 L1 候选的独立补起点重拟合）与规则 3（邻域补查）；P 族 `frac_best` 在
  早停下的置信度标定；以及 Q17 真实流量观察期。
