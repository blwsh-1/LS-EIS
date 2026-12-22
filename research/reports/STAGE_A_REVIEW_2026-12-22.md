# 阶段 A 独立审查报告（P9 缓存正确性 / 回滚完整性 / 交付一致性）

- 基准提交：`a4535589de344b286c84644a2c828ec716ab3a6c`（`LS-EIS` 仓库 main）
- 审查日期：2026-12-22
- 审查范围：`a356c73`（P9 主体）+ `5245c41` + `a453558`（两个后续小提交）
- 审查原则：只审查与修阻断项，**不动已冻结阈值与判决层**（`K_MULT=1.40`、`VETO_*`、`EARLY_STOP_*`、`AUTO_REAL` 未开发）
- 审查结论：**P9 主体验收通过（21/21 checks）；但"回滚恢复旧版行为"与"无错误缓存复用"两条未达标，Stage A 已修并补测；交付 MANIFEST 的 sha1 一致性问题已定位（待随 Stage C 重刷）**

---

## 0. 三层结论（以 `a453558` 为基准）

| 层 | 对象 | 结论 |
|---|---|---|
| L1 | P9 主体（`a356c73`，3 个代码文件） | 通过：`fit_cache.py`/`fit_pipeline.py`/`fit_route.py` 与 140+20+22 验收数据一致（21/21 checks） |
| L2 | `5245c41`（SHA 回填）与 `a453558`（MANIFEST 排除自身） | 只改文档/MANIFEST，不影响代码；但 MANIFEST 的 22/31 条 sha1 与 git blob 不一致（CRLF→LF，见 §4） |
| L3 | 回滚开关（`BMDRT_ROUTE_P9=0`） | **不完整**：`_detect_L` 未受门控（0.7V 池少 `V-K1-ZARC-L`）；route 字段/reason 文案仍带 P9 结构；Stage A 已修 |
| L3 | 缓存键（P0） | **存在尺度碰撞**（f×10 / Z×100 同键并静默复用错解）；`cfg`/参数约束/算法开关未进键；Stage A 已修 |
| L3 | seed 一致性 | 首轮非 V 模型 seed 与批一/整池口径错位（22 条/42 槽位）；chosen 22/22 不变；已如实记录，修法在 §3 |
| L3 | 测试覆盖 | `test_p9_rollback_switch` 只测 `need_escalate` 阈值；缓存测试缺 6 项；Stage A 补 2 个测试函数（共 +8 断言组） |

---

## 1. P0 缓存键碰撞（已实证，已修）

### 1.1 问题

`fit_cache._q(a)` 按**数组自身** max 归一化后再 `round(...,12)`，`fit_cache_key` 只把归一化后的字节写进哈希，**没有把绝对尺度写进键**：

```python
def _q(a):
    scale = max(float(np.max(np.abs(a))) if a.size else 0.0, 1e-300)
    return np.round(a / scale, 12)
```

后果：同一形状、仅整体缩放的谱（f×10、Z×100）得到**同一个缓存键**。实证（修改前）：

- `fit_cache_key(f, z, 'V-K1-ZARC', n_starts=8, seed=101) == fit_cache_key(f*10, z, ...)` → `True`
- 同 z、`z*100` → `True`；改顺序 → `False`（顺序进哈希，未碰撞）
- 端到端：`fit_one_cached(w, z)` 后 `fit_one_cached(w*10, z)` 返回 `cache_hit=True`、`bic=-269.74`、`p=[3.188, 53.58, 0, 0.7455]`；真实拟合 f×10 为 `bic=-239.76`、`p=[2.393, 54.98, 0, 0.6668]`；`z*100` 同样静默命中并复用未缩放参数（真解 p[0]=318.81/5357.8 vs 复用的 3.188/53.58）
- 面板是同一进程 `ThreadingHTTPServer` + 模块级 LRU，`fit_cache.reset()` 无任何生产调用 → **跨谱/跨 job 可命中**，不仅测试环境
- 140 合成：同 `V-K1-ZARC`、`n_starts=4,seed=101` 生成键 **0 组碰撞** → 现有回归 `cache_hits=0` 不能证明安全

### 1.2 其他键缺口

| 项 | 现状（修改前） | 影响 |
|---|---|---|
| `cfg` | `fit_pipeline.py:317` 调 `fit_one_cached` **不传 `cfg`**；`fit_one` 也无 `cfg` 形参 | 当前 LS 路径没有"不同 cfg 共享键"的实例，但调用方传 `cfg` 才进键的设计未生产化 |
| 算法开关 | 只靠 `ALGO_VERSION` 手工升版；`BMDRT_FIT_LOGSPACE/EXPLICIT_JAC/DE_CHECK` 切换不换键 | 环境变量切换后静默复用旧解 |
| 模型约束 | 只靠 `MODEL_VERSION` 手工升版 | bounds/自定义电路串改动不换键 |
| CUSTOM | 生产 `panel_fitjob` 临时注册 `MODELS['CUSTOM']`，键里只有模型名 `'CUSTOM'` | 同一谱换电路串会撞键（虽有 `CUSTOM_LOCK` 串行 + `pop`，键未含 spec） |
| 绝对尺度 | 未进键 | 见 §1.1 |

### 1.3 Stage A 修法（已实施）

`app/panel/fit_cache.py`（`ALGO_VERSION='p9_algo2'`，键语义变化 → 旧缓存整批失效）：

1. `_arr_digest(a)`：对实部/虚部各自把**绝对尺度** `amax`（`%.12e` 字符串）与归一化量化值（`round(a/amax,12)`，`<f8`）一起哈希，并把 `shape` 进哈希。f×10 的 `amax` 变、Z×100 的 `amax` 变 → 键必变；顺序变 → 键变；1e-15 级浮点噪声不变键。
2. `_cfg_sig` 增加 `env=_algo_switches()`（运行时读 `fit_core.LOGSPACE_FIT/EXPLICIT_JAC/DE_GLOBAL_CHECK/EARLY_STOP_TOL/JAC_REL_STEP/WEIGHT_FLOOR_REL`）与 `model_sig=_model_sig(model)`。
3. `_model_sig(model)`：运行时读 `fit_models.MODELS[model]` 的 `spec/circuit/param_names/nparam/with_L/diffusion`，并把 `bounds`（静态序列直接取数值摘要；callable 在固定探针 `(w,z)` 上求值）也摘要进键 → **改 bounds/约束/自定义电路串（CUSTOM spec/n_max）自动换键**，不再只靠手工升 `MODEL_VERSION`。
4. 保留 `_q()` 供调试/对照，但键不再用它。

### 1.4 验证（修改后）

- `f×10` / `z×100` / `f[::-1]` / `z[::-1]` / `seed=102` → 键全部不同；同输入重复 → 同键
- 端到端：`fit_one_cached(w,z)` → `hit=False`；`(w*10,z)` → `hit=False`；`(w,z*100)` → `hit=False`；`stats()` = hits 0 / misses 3 / size 3；再 `(w,z)` → `hit=True`
- `CUSTOM`：`R + ARC` vs `R + ARC + W` 键不同；`n_max=1.0` vs `1.5` 键不同
- 修改 bounds / `fcore.LOGSPACE_FIT` 取反 / `PREP_VERSION` bump → 键全部不同；恢复后键复原
- 回归：P9 模式抽 3 条合成谱（S046/S075/S042）复跑 → chosen/state/rwp **与归档 P9 结果逐一相同**（缓存键改动不改变拟合数值）

---

## 2. 回滚完整性（已实证，已修）

### 2.1 问题

`grep BMDRT_ROUTE_P9` 修改前只在 `fit_route.py`；`fit_pipeline._detect_L` **没有门控**，回滚后仍走 P9 两判据（Im>0 过半 或 hf_phase>8°），旧版 `bm_real.detect_L → ls_kk L_fit≥2%|Z|` 无法恢复。

实证（修改前，`route_auto_real22_p9_rollback_ab.json` vs 基线 `route_auto_real22.json`）：

| 项 | 结果 |
|---|---|
| chosen / state | 22/22 一致 |
| rwp max diff | 0.0 |
| 模型集合 | 21/22 一致；**`MoO3-环氧化-0.7V`：基线 22 个（含 `V-K1-ZARC-L`）vs 回滚 21 个（不含）** |
| 该条 `route` | 基线 `esc_pool_n=21`、`first_pool=['V-K1-ZARC']`、`first_state=C`、`first_rwp=None`；回滚同（一致） |
| 逐模型 bic | 仅 0.7V 有 6 个模型 bic 不同（其余 21 条逐模型 bic 全同） → 差异来自 0.7V 的 `-L` 候选缺失导致的池/seed 差异 |
| route 字段集 | 回滚版带 `noise_d2/noise_est_est/decide_why/veto/resid_struct/actual_fits/cache_hits/early_stop*/selected_from/final_selected`；`flags` 多 `confidence`；`esc_reason` 9 条与基线文案不同（少 "Rwp ... > ..." 一条） |
| 测试 | `test_p9_rollback_switch` 只断言 `need_escalate` 返回 0.855、`why='rwp'`、`veto=[]`、`ft['noise_est']==ft['noise_d2']`；不覆盖 `_detect_L`、池顺序、`fit_counts`、整条 `fit_spectrum_auto` |

### 2.2 Stage A 修法（已实施）

- `fit_pipeline.py`：新增 `_p9_enabled_pipeline()`（与 `fit_route._p9_enabled` 同口径）与 `_detect_L_legacy(f,z)`（逐字恢复 8400856 的 `bm_real.detect_L → ls_kk lin_kk L_fit` 回退）；`_detect_L` 在 `BMDRT_ROUTE_P9=0` 时转 `_detect_L_legacy`。
- `fit_pipeline.py`：`auto_L` 的 `auto_L_why` / `kk_diag` / `auto_L` reason 文案改为门控 —— 回滚写回旧文案 `；detect_L 判含感抗，候选已补 V-K*-L`、**不写** `kk_diag`、`auto_L_why`。
- `fit_route.py`：
  - `route_models`：仅 P9 写 `flags['confidence']`（回滚 `flags` 与旧版一致）。
  - `escalation_pool`：回滚走**旧版 core 顺序**（`P-3branch` 起、extra 追加在后；旧版顺序影响非 V 模型 seed 与 warm-start 次序，必须逐位一致而不只集合相同）。
  - `need_escalate`：回滚的 `why` 列表恢复旧版两条独立 `if` 语义（C 态+超阈值同时列两条）、返回 `veto=[]`/`resid=None`。
  - `fit_spectrum_auto`：回滚时 `route` 字段集 = 旧版 12 键（`token/policy/flags/first_pool/first_n/why/noise_est/threshold/first_state/first_rwp/escalated/esc_reason`）；`reason` 文案逐字恢复 8400856（`…状态 %s、Rwp %s%%，无需扩池。`；不写 `final_selected`/`esc_chosen`/`esc_state`）。

### 2.3 验证（修改后）

- `BMDRT_ROUTE_P9=0` 端到端 0.7V：chosen `P-par2-W`、state C、rwp 4.1047（与基线同）、`V-K1-ZARC-L` 在 fits 中（22 模型）、`route` 12 键、`flags` 无 confidence → **恢复旧版候选池与行为**
- P9 模式 0.7V：21 模型、无 `-L`、route 37 键、`policy=p9_v1` → 不受影响
- 回滚 `_detect_L`：`zl`（V-K1-ZARC-L）True；纯容抗 `z0` 走 Lin-KK 回退（旧行为，P9 下为 False）
- 回滚池顺序：`pool[0] == 'P-3branch'`、`V-K1-ZARC` 在 `N-nested2-R` 之后；与 P9 池集合相同、顺序不同
- 完整测试套件：**65 通过 / 0 失败**（`python tests/run_all.py --api`，35.2 s；含新增 2 个测试函数）

### 2.4 仍保留的差异（如实记录，不掩盖）

- 回滚结果里 `MoO3-环氧化-0.7V` 的 6 个模型 bic 与基线 0.7V 记录不同（`P-ads -927.42` vs 基线 `-931.25` 等）：差距来自**随机起点序列**（回滚池顺序恢复后 seed 仍按"首轮无 seed_basis 的 100+seq.index"与"整池重拟位置"分别编号；这是 8400856 旧版自身的行为，旧版整池重拟的 seed 也按 `sorted(pool)` 下标）。结论（chosen/state/rwp）一致。
- 逐位一致无法从归档 JSON 验证（归档只存 4 位 `rwp_w`/2 位 `bic`）；如需逐位证明，应在 Stage C 用临时 worktree 检出 `8400856` 与当前回滚跑同谱对比（建议列为 Stage C 的可选验收项，不在 Stage A 改动内）。

---

## 3. seed 稳定性（新发现，未改代码，已量化）

- **现象**：首轮 `fit_spectrum(f,zre,zim,models=sel)` 无 `seed_basis`，首轮池内**非 V 模型**（P-RW / T16 / N-* 等）seed 回退 `100+seq.index(m)`；批一/整池用 `seed_basis=pool` 给它们整池下标 `100+i`。两者不同。
- **规模**：140 条中 22 条扩池样本（S042/S046/S048/S049/S050/S057/S058/S075/S077/S080/S102/S103/S104/S107/S108/S110/S112/S120/S123/S124/S125/S131）存在错位，涉及 42 个模型槽位；`fit_one` 直接对比 **31 个 bic 数值不同**（多数 1e-13–1e-8 级；S075 的 `T16_bmdrt_nested2` −404.17 vs −349.63 为大差）。
- **影响**：首轮这些模型经 `prefit` 复用进批一，最终结果用的是"首轮 seed"的拟合值，与"整池一次跑"不逐位同口径；对 22 条用 `fit_spectrum(models=pool, seed_basis=pool)` 整池重算 → **chosen 22/22 相同、state 22/22 相同、rwp 差四舍五入后全 0**（`research/synth_bank/p9_seed_basis_check.json`，最大未舍入差 4.9e-5，均 <1e-4）。
- **结论**：有错位、**无判决变化**；`prefit` 复用本身正确（S042 首轮/批一/整池 rwp 与 p 全同）。
- **建议修法（Stage B 与早停保护一起做，不单独改）**：首轮也传 `seed_basis=sel`，或整体统一"任何池都用整池/固定模型顺序 seed"；修后重跑 140 回归确认 `chosen` 不变。当前**未改**，列入待办。

---

## 4. 交付一致性（`a453558` 层）

- `MANIFEST.json`（`generated 2026-12-22 13:37:35`，31 条，1,465,982 B）：**工作区字节 sha1 全部对得上（0 条不一致）**；但其中 **22/31 条与 `git show HEAD:…` 的 blob sha1 不一致** —— 这 22 个文件是拷贝自 `research/` 的 CRLF 文件，MANIFEST 在提交前按工作区 CRLF 字节算 sha1，入库后 `gitattributes`（`* text=auto eol=lf`）把 blob 归一成 LF。`README.md` 等 9 个本来就是 LF 的一致。
- 影响：任何人按 `git clone` 得到的文件校验 MANIFEST 会 22/31 不符 → 交付可复现性受损。
- 处理：Stage A **未改已提交的 `delivery/`**（保持 `a453558` 快照不动）；已在 Stage A 工作区演练"LF 规范化 + 重算 MANIFEST"并验证可一致，但为不污染审查基线已 `git checkout -- delivery/` 还原。**建议 Stage C 冻结时统一按 LF 重算 MANIFEST 并随报告/MANIFEST 一起提交**。
- 另：`test_real22` 归档 `delivery_metrics.json` 的 21/21 复核仍 PASS（重跑 `p9_delivery_audit.py` 会重写该文件；Stage A 未重跑，避免脏工作区）。

---

## 5. 用户核实四项 + 两仓库问题（答复）

| 核实项 | 结论 |
|---|---|
| ① P9 最终报告与配置 | 已有：`delivery/P9_2026-12-21/01_report/` 5 份（`P9_TASK_BOOK`、`P9_ACCEPTANCE`、`P9_FINAL_REVIEW`、`P9_PRODUCTION_CONFIG_AND_THRESHOLDS`、`COMMIT_SHAS`） |
| ② 140+20+22 逐谱 JSON | 已有且完整：`delivery/.../02_regression_data/` 的 `route_auto_synth140{,_p9}.json`（140）、`route_auto_gaps20{,_p9}.json`（20）、`route_auto_real22{,_p9,_p9_rollback_ab}.json`（22）；`research/synth_bank/` 另有同源副本 |
| ③ 缓存与早停源码在生产路径 | 已有：`fit_cache.py` 被 `fit_pipeline.py:317` 调用（`fit_one_cached`）；早停 `early_stop_check` 仅在 P9 分批分支（`fit_spectrum_auto`）。**但发现**：`fit_pipeline:317` 未传 `cfg`（`fit_one` 也无 `cfg` 形参）→ 非"不同 cfg 共享键"实例，真正风险是 env 开关/模型约束未进键（已修）；回滚不完整（已修） |
| ④ 101 条基线完整原始结果 | 存在：`research/reports/bench_101_baseline.json`（64,705 B，`{summary, results[101]}`）、`bench_101_gatefix.json`（67,158 B）、`bench_101_full.py`、`bench_101_baseline_report.md`（2026-12-12，commit `1a6fc0b`）。按约定**等 P9 最终冻结后再刷新** |
| ⑤ `a453558` 是否同时代表两个仓库 | **否**：`a453558` 只是 `LS-EIS`（`D:/bmdrt_fit/LS拟合绿色版/.git`）的 main HEAD；`bmdrt_fit` 父仓库 HEAD 仍为 `c15c29e`（2026-12-15），本次未提交任何内容，其 `panel/` 无路由/缓存代码。两仓库独立，无混用 |

---

## 6. 其他技术债（不改行为，登记）

- `research/tools/p9_counterfactual.py` 复制旧阈值（`VETO_ACF=0.60/VETO_BMR=2.2/VETO_RUN=0.25`）并自写 `veto()`；`p9_first_round_struct._metrics` 是 `resid_structure` 的第二份实现（docstring 自述同口径）。生产重放脚本 `p9_early_stop_replay.py` 已改用生产函数；历史工具保留仅作对照 → 标为技术债，Stage B 若要复跑反事实应改为 import 生产函数。
- 早停保护边界（Stage B 待办，未改）：`early_stop_check` 第 4 条只与批内 `admissible` 比；批二 7 个未拟合模型结构上无法被排除；无"哨兵模型"概念（`escalation_batches` batch1 13 个固定）。现有重放 51 条证明 0 条批二更优可采纳、0 条 |ΔBIC|<6。
- `tests/run_all.py` 无 `--workers` 参数（历史口径笔误）；正确命令 `python tests/run_all.py --api`。

---

## 7. Stage A 改动清单（待提交）

| 文件 | 改动 | 行数 |
|---|---|---|
| `app/panel/fit_cache.py` | `_arr_digest`（绝对尺度进键）、`_algo_switches`、`_model_sig`（bounds/spec 运行时签名）、`ALGO_VERSION='p9_algo2'` | +151/−38 |
| `app/panel/fit_pipeline.py` | `_p9_enabled_pipeline`、`_detect_L_legacy`、`_detect_L` 回滚分支；`auto_L_why`/`kk_diag`/reason 回滚门控 | +62/−10 |
| `app/panel/fit_route.py` | 回滚：旧池顺序、旧 `need_escalate` why 语义、旧 route 12 键、旧 reason 文案、`flags['confidence']` 仅 P9 | +117/−20 |
| `tests/test_route.py` | 新增 `test_fit_cache_key_absolute_scale_and_constraints`、`test_p9_rollback_full_behavior`（+137 行） | +137 |

验收：`python tests/run_all.py --api` → **65 通过 / 0 失败（35.2 s）**。
未改：`K_MULT/VETO_*/EARLY_STOP_*` 阈值、`need_escalate` P9 分支语义、`early_stop_check`、`fit_decide` 判决层、`delivery/P9_2026-12-21/`（保持 `a453558` 快照）。

---

## 8. 下一步建议（与用户方案一致）

1. **提交 Stage A 修复**（`fit_cache` 键、回滚完整性、测试），提交信息标注 `fix(cache,route): Stage A ...`；**不推送**直到你确认（或直接推送由你定）。
2. Stage B：先做 22 条真实谱逐条贡献分析（首轮最佳/最终最佳/是否改拓扑/ΔBIC/Rwp/参数稳定性/新增候选贡献），再决定哨兵模型与"计算早停 vs 搜索完成"两概念；同时把"首轮 seed_basis"修法一起做，补 3 个人工构造测试（批一差距<10%、批二改善 10–20%、批二改变拓扑与可采纳状态）。
3. Stage C：140/20/22 回归重跑 + 101 基线刷新 + LF 规范化 MANIFEST + 配置/报告更新，最终审查与提交，SHA 一致。
4. P3 指纹软证据化与 6°/8°/10°/12° 扫描、`P-3branch` 可辨识性独立研究，按你的优先级在 B/C 之间排。
