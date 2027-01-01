# P38：Q5 早停判据重写 + Q7 彻底/影子模式（2027-01-01）

## 1. Q5：早停判据重写（`STOP_POLICY = q5_v1`）

文件：`app/panel/fit_route.py`
- 0.5% 绝对下限 **不再单独拍板**：Rwp 阈值仍是 `max(K·ne, 0.5)`（`need_escalate` K=1.40，
  `early_stop_check` K=1.50），但要「停」还必须同时通过三项新证据（任一不满足即不停）：
  1. **结构覆盖** `missing_structures(ft, flags, fits)`：指纹/特征暗示的结构类
     （`series_L` 强/中、`loop`、`warb`、`blocked`、`lf_ind`、`nested`）在当前结果集里
     必须各有代表模型**被实跑**（未 skipped）；缺类 → 首轮扩池 / 批一继续批二。
  2. **低噪声区状态**：`ne < 0.5`（旧绝对底线覆盖区）时 B 态（候选不可区分）不足以停，
     须 A 态；`ne ≥ 0.5` 仍允许 A/B 停。
  3. **多起点稳定**：chosen 的 `frac_best < 0.50`（与 `candidate_gate` 同阈值；有该字段时才判）→ 不停。
- meta 新增字段：`policy / low_noise / structures_implied / structures_missing / frac_best`；
  route 新增 `stop_policy`；`early_stop_detail` 同步带 `policy / low_noise / structures_missing / frac_best`。
- 回滚开关：**`BMDRT_STOP_Q5=0`** → 回到 P9 原判据（低噪声 B 可停、不查结构覆盖/frac_best）；
  `BMDRT_ROUTE_P9=0` 旧指纹回滚路径逐位不变。

### 反例与验证
| 验证 | 结果 |
|---|---|
| S132_pads_v1（永久反例，fixture `tests/fixtures/s132_pads_v1.json`） | 首轮 ne=0.26、B 态、Rwp 0.4825%：旧判据 0.4825≤0.5 → 不扩池（chosen V-K1-ZARC **B** 0.4825%）；q5_v1 → 扩池（「低噪声区状态 B 不足以停」）→ 最终 **P-arcRL1 A 0.4428%** |
| G14/G15 缺口谱（`test_need_escalate_threshold_policy`） | 仍扩池（rwp > 1.40·ne），测试通过 |
| 140 合成首轮消融（`q5_firstround_probe.py`） | 旧扩 68 → 新扩 75；**new-only 7**（6×uncertain、1×unstable；p03×4、nested1×1、p3branch×1、pads×1），old-only 0 |
| 140 合成全量重跑（`route_auto_synth140_20270101_q5.json`） | 140 条 0 error，墙钟 587.8 s（旧 563.6 s，**+4.3% / +24.2 s**）；chosen/state 变化**仅 1 条**（S132：B→A）；状态 A99/B41（旧 A98/B42）；strict 83/140 不变、同族 110/140（+1）、oracle_best_topology 87/140（旧 88）、oracle_tol 139/140 不变 |

代价说明：7 条新增扩池里 6 条未改 chosen/state（保守换来的额外 24 s/140 谱）；
收益是 S132 这类低噪声 B 态 pad/嵌套谱不再被 0.5% 底线静默放过。
若后续要省，可把「低噪声 B」规则限制到更窄区间或按 env 回滚，不影响结构覆盖与稳定性两项。

## 2. Q7：`AUTO_FULL_SEARCH`（彻底模式）与 `AUTO_SHADOW`（影子令牌）

文件：`app/panel/fit_sched.py`、`app/panel/fit_route.py`、`app/panel/fit_pipeline.py`
- 令牌：`models=['AUTO']`（默认）/ `['AUTO_SHADOW']` / `['AUTO_FULL_SEARCH']`（另有研究入口 `AUTO_SCHED`）。
- **`AUTO_SHADOW`**：不看 `BMDRT_SCHED`，AUTO 照常跑完再追加调度影子，只写
  `dec['route']['shadow_sched']`（`mode='shadow'`、`token_forced=True`），不改 chosen/state。
- **`AUTO_FULL_SEARCH`**（`FULL_SEARCH_POLICY = full_search_v1`）：
  - L0 全覆盖 `U0`（76 模型），**不设墙钟预算截断**（`l0_budget_s=0`）；
  - L1 = 晋升池（`promote_cap=len(U0)` 不截断）∪ 指纹首轮；L1 中关闭 **C4 剪枝**
    与 **BIC 前瞻**（仅保留等价去重与生产硬门）；
  - 结果附 `res['search_stages']`：`l0{declared_n, evaluated_n, truncated, timeout_n, complete, elapsed_s}`、
    `l1{pool_n, ran_n, skipped_n, missing, failed, complete, elapsed_s}`、
    `heuristics{c4_prune:false, bic_lookahead:false}`、`complete`、
    `status = complete | incomplete_l0 | incomplete_l1`；route 同步 `search_scope='full_search'`、
    `search_complete=stages.complete`、`search_stages`。
- 测试（`tests/test_q5_q7.py`，9 项全过）：S132 首轮扩池；结构覆盖/低噪声/frac_best 三项；
  回滚开关；`_full_search_stages` 纯函数（complete / truncated / timeout / missing / error 五态）；
  两个令牌 token smoke（小全集）。
- `tests/test_route.py` 32/32 通过；核心全套 **206 通过 / 0 失败**（149.9 s）。

### Q7 实测（6 条「AUTO 声明池外干净胜出」真实谱，P36 选样）
`research/tools/q7_full_search_probe.py` → `q7_full_search_probe.json`（6 workers，144 s）：

| 谱 | AUTO（chosen/state/bic/wall） | AUTO_FULL_SEARCH | 改判 |
|---|---|---|---|
| real22 EIS_state_IV_35C02__first | V-K1-ZARC-W / C / −883.37 / 31.5 s | **X-RSER-K3-ZARC-W** / C / −946.71 / 41.6 s | −63.3 BIC |
| holdout EIS_state_III_25C02__last | V-K1-ZARC-W / C / −662.25 / 52.1 s | **V-K2-ZARC-W** / **A** / −685.15 / 44.2 s | −22.9，C→A |
| real22 EIS_state_IX_35C01__first | T16_bmdrt_nested2 / C / −801.87 / 85.0 s | **V-K2-ZARC-W** / C / −853.95 / 35.9 s | −52.1 |
| real22 EIS_state_I_25C08__first | P-arcRL / B / −830.92 / 87.5 s | **V-K4-ZARC-L** / **A** / −1440.96 / 45.4 s | −610.0，B→A |
| moo3 MoO3-环氧化-0.8V | X-QSER-K1-ZARC-W / C / −1021.66 / 75.6 s | **V-K1-ZARC-Ws** / **A** / −1048.98 / 59.9 s | −27.3，C→A |
| moo3 MoO3-OER-1.1V | P-3branch / C / −1095.50 / 50.0 s | **X-QSER-K2-ZARC-Ws** / B / −1337.24 / 93.5 s | −241.7，C→B |

- `expect_hit_auto = 0/6`，`expect_hit_full = 6/6`；6 条 `search_stages.status` 全为 `complete`
  （L0 76/76、L1 池 21–27 个全部完成）；
- 墙钟：FULL 均值 53.4 s vs 这批困难谱 AUTO 均值 63.6 s（AUTO 在这 6 条上本来就扩池；
  对能早停的干净谱 FULL 仍约 40–70 s / 谱，不能作默认）。

## 3. 产物
- 代码：`app/panel/fit_route.py`（Q5 + AUTO_SHADOW）、`app/panel/fit_sched.py`（AUTO_FULL_SEARCH）、
  `app/panel/fit_pipeline.py`（令牌分派）
- 测试：`tests/test_q5_q7.py`（新，9 项）、`tests/fixtures/s132_pads_v1.json`、`tests/test_route.py`（更新 1 项旧断言）、`tests/run_all.py`（注册）
- 工具/数据：`research/tools/q5_firstround_probe.py` → `q5_firstround_probe.json`；
  `research/tools/q7_full_search_probe.py` → `q7_full_search_probe.json`；
  `research/synth_bank/route_auto_synth140_20270101_q5.json`（140 全量新默认）
- 回滚：`BMDRT_STOP_Q5=0`（仅旧停判据）；`BMDRT_ROUTE_P9=0`（旧指纹口径，不变）
