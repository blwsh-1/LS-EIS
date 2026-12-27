# AUTO 候选池对等与窗口门控对称化 — 发布审计报告（2026-12-27）

> 面向用户与发布评审的**可见报告**。本轮只做判据冻结、结果语义澄清与发布审计：
> **未扩大模型池、未新增硬门、未改生产默认开关、未改生产快照、未提交 git。**
> 依据：`STAGE_AB_SHADOW_2026-12-27.md`、`STAGE_D_INDEPENDENT_AUDIT_2026-12-27.md` 及审查意见（19s 思考稿）。

---

## 1. 决策状态总览

| 项目 | 当前状态 | 说明 |
|---|---|---|
| `BMDRT_POOL_PARITY` | **批准进入生产评审；默认仍关闭** | 候选覆盖公平、旧候选零漂移、回归稳定；是否设为默认开启待最终签字 |
| `BMDRT_WINDOW_GATE_SHADOW` | **批准进入生产评审；默认仍关闭** | 门控对称性修复有效、28 次新增硬门未见误杀；默认开启需明确接受环氧化-0.7V 的保守回退 |
| 环氧化-0.7V 回退 T15 | 待确认 | V/X 同时触发窗口门，Rwp 4.392%→5.103%，两态均为 C |
| 环氧化-1V X-QSER-K1-ZARC-W | 保留 B | 持续拟合优势，但 n1=1.0 活跃约束 + 采纳裕量 1.49× 封顶 |
| 两条 A 态升级 | 接受数值判决；**第一条须附 Q1 不可定量警示** | 见第 2 节 |
| 生产快照 / git | **冻结不改** | tracked `auto_real_gate_recheck.json` 保持旧基线；HEAD `79d360116852ca39ebf4a634d9b4eb33c69eba86` |

**两开关默认行为核对**：`BMDRT_POOL_PARITY=False`、`BMDRT_WINDOW_GATE_SHADOW=False`；默认 AUTO 池 22 个模型。

---

## 2. 用户可见的参数可信度警示（不隐藏在 JSON 中）

### 2.1 A 态语义边界

**A 态 =「在现有搜索范围与硬门下，存在唯一满足采纳条件的候选」**，并**不等于**「该电路与全部参数均已被数据充分支持」。整体状态标签不得替代逐参数可辨识性判断。

### 2.2 必须显式标注的谱

| 维度 | `z3633835:EIS_state_III_25C01__last`（旧 C → 新 A） |
|---|---|
| 拟合采纳状态 | **A** |
| 拓扑竞争状态 | `V-K2-ZARC-W` 为当前候选唯一通过采纳门（与次优可用 `V-K1-ZARC-W` ΔBIC=10.6；3 seed 稳定） |
| Rwp / BIC | 11.122% → 10.022% / −596.979 |
| **Q1 定量可信度** | **不可辨识**：`Q1` 相对标准误 **126.3%**（1.2633）、`identifiable[Q1]=False`、95% CI 越界（Q1/n1/n2，Q1 区间下界为负） |
| **Q1 是否可用于趋势分析** | **不建议**；不得将 Q1 当作可靠定量参数引用 |
| 其他参数 | R1 ±43.2%、R2 ±28.0%、Q2 ±29.3%、n1 ±25.9%、n2 ±13.7%、sigma1 ±12.6%、Rs ±5.1%（分别报告，R1/R2 已有告警） |
| 独立频段证据 | 低频端弧未闭合（`-Im Z` 峰贴 `f_min`），`window_insufficient=True`（band 证据），建议扩展低频测量范围 |

**为什么用户可见界面没有直接写出「Q1 标准误 126%」**：现有 `fit_decide` 的 `rel_se>50%` 硬门只检查 R 类参数（电阻），Q 类参数不进该门；`reason` 中仅显示「R1 标准误 ±43%；R2 标准误 ±28%；95% CI 越界：Q1/n1/n2（区间不可靠）」，`state_note` 只写「唯一可采纳」。因此本条警示**必须在发布报告与用户可见说明中单独列出**，不可仅依赖 JSON 的 `identifiable` 数组。

另一条 A 态升级 `z3633835:EIS_state_I_25C08__first`（B→A，3.781%→3.365%）：全部参数 `identifiable=True`，仅 n2 95% CI 越界 warn；维持 A，保留参数级警告即可。

---

## 3. 搜索覆盖语义（条件池，不是全注册池）

| 名称 | 含义 |
|---|---|
| `search_scope` | 本轮实际竞争范围：`first_only` / `batch1_only` / `full_pool` |
| `search_complete`（= `plan_complete`） | **本轮条件计划池已全部运行完毕，且 `unrun_models=[]`** |
| `registered_pool_complete` | 整个注册模型池均已运行 —— **本字段当前不输出，也不由 `search_complete` 推断** |

- **`search_complete=true` 不意味着完整注册池全部运行。**
- 205 条影子回放中：67 条 `search_complete=True`（升 batch2 的样本，新增 parity 候选 `V-K2-ZARC-W` 全部实跑）；138 条 `search_complete=False`（早停/未升 batch2，仅在 `unrun_models` 多记 `V-K2-ZARC-W`）。0 条出现 `search_complete=True` 却漏跑 parity 模型；AUTO 与 AUTO_REAL 覆盖语义一致。
- 比较不同版本 AUTO 时，必须连同 `search_scope` / `unrun_models` 一起比较，不能把不同搜索范围当成同等完整的竞争。

---

## 4. 快照 SHA、开关状态与回归结果

### 4.1 快照指纹（SHA-256）

| 角色 | 文件 | SHA-256 | 开关状态 |
|---|---|---|---|
| 旧生产快照（AUTO 205） | `research/synth_bank/x_integrated_eval.json` | `b40e80e1155f0c828448dc1078d2f4d90d5005b120721373600ce81117b252fe` | `POOL_PARITY=0`, `WINDOW_GATE_SHADOW=0` |
| 新版本快照（AUTO 205 影子） | `research/synth_bank/stage_ab_shadow_205.json` | `f97212c74bd0c67cfae097a4fd5c81eb5e94a1c3f40326ad8b970b1d01c17bc0` | `POOL_PARITY=1`, `WINDOW_GATE_SHADOW=1` |
| 旧生产快照（AUTO_REAL 45） | `research/synth_bank/auto_real_gate_recheck_xint_20261227.json` | `e8f3dc366480a5514f5d2eef2680318589cf909d4e062e63fa6c385287257511` | 两开关关 |
| 新版本快照（AUTO_REAL 45 影子） | `research/synth_bank/stage_ab_auto_real_shadow.json` | `8a1bd94232fea326428fc6bdb351ce8a9986b06d1c0441be63843aa8fcee6956` | 两开关开 |
| 回归差异汇总 | `research/synth_bank/stage_ab_shadow_diff.json` | `a625f0eef6b4d8db87f5d465f8d2b137b63ebbcc0fb185011e2fa9bea46c28a5` | 新旧对照 |
| 四条 MoO3 三路对照 | `research/synth_bank/stage_ab_shadow_four.json` | `85e8fb6e2b32564baf62f28e598408c56213c4fedaa2a130e51d29e78eeb7ccf` | 基线 / A / B / AB |
| 合成 V-only 基线 | `research/synth_bank/v_family_synth140_eval.json` | `d95f5185f7552e87af295f7c2fde197127d1683dab452aadcdd9a5118138d5f8` | 只读基线 |
| D1 逐条硬门明细 | `research/synth_bank/stage_d_d1_hard_gates.json` | `1dc665c4b9e63c838a9bf15e3e5338f8119a99644921f3f98397509517740b05` | 只读审计 |
| 跟踪基线（未改动） | `research/synth_bank/auto_real_gate_recheck.json` | `f980078433c9d148174119eb2e243dd0bb20decbccfd8fd6f0743e1c5e899d74` | 旧基线，冻结 |

Git HEAD：`79d360116852ca39ebf4a634d9b4eb33c69eba86`（工作区有未提交改动，未执行提交/推送）。

### 4.2 测试计数与回归结果

- **测试**：`python tests/run_all.py` → **139 通过，0 失败**（新增 `tests/test_pool_parity_window_shadow.py` 6 项；此前 X 接入基线为 133 项）。
- **205 条 AUTO 回归**（旧 → 新影子）：
  - `chosen` 变 **8 条**（全在 real45：7 条改为 `V-K2-ZARC-W`、1 条回退 `T15_bmdrt_adr`）；`state` 变 **2 条**（`C→A` 1、`B→A` 1）；`admissible` 变 18 条。
  - **既有候选 Rwp / BIC 逐位漂移 0**；`search_complete` / `early_stop` 205/205 一致；`shadow_errors=0`。
  - Stage B 在 24 条谱给 X 新增 **28 次硬门**（19 弧尾外推 + 9 τ 间距）：26 次与既有硬门重叠，仅 2 次决定性；16 个边界案例 3-seed 反事实重拟合未见误杀。
- **45 条 AUTO_REAL 回归**：相对当前生产 AUTO_REAL 的变化与 AUTO 影子**逐条一致**（8 chosen / 2 state / 10 admissible），无额外变化。
- **140 条合成谱回归**：`strict` 85/140（60.7%）、`family` 111/140（79.3%）、`oracle_tol` 139/140（99.3%）、`valid` 121/122（99.2%）、状态 A98/B42/C0/D0 —— **新旧完全相同，零变化**。
- **开关关闭抽检**：8/8 代表谱与当前生产基线逐位一致。

---

## 5. 冻结判据与后续动作

1. 不再扩大模型池，不再发明新的硬门。`V-K2-ZARC-W` 与 `X-QSER-K2-ZARC-W` 作为长期配对候选维护，不得只保留其中一个。
2. 本报告的 Q1 不可辨识警示与第 3 节搜索覆盖语义，同步写入 `docs/软件使用指南.md`。
3. 生产默认开关保持关闭，等待对「环氧化-0.7V 保守回退」与「两条 A 态升级（含 Q1 警示）」的最终确认；确认后再决定基线冻结与提交。

---

## 6. 提交后溯源补记（2026-12-27）

> 本节为**提交后补记**，不改写上文审计时的历史状态。第 1–5 节记录的是审计冻结时的工作区快照，其时间状态截至父提交 `79d360116852ca39ebf4a634d9b4eb33c69eba86`。

| 项目 | 提交后实际状态 |
|---|---|
| 分支 | `d7-v2-shadow` |
| 父提交 | `79d360116852ca39ebf4a634d9b4eb33c69eba86` |
| 功能入库提交 | `232663f0e8ac07dc6102644efb8b02d3a4d64baf`（`feat(auto): V/X pool parity and window-gate symmetry shadow, Q1 credibility & release audit`） |
| 变更规模 | 2137 个文件（2128 新增 + 9 修改，0 删除），35.35 MB |
| 远端同步 | 已推送至 `origin/d7-v2-shadow`；推送后本地与远端 HEAD 一致 |
| 影子开关 | `BMDRT_POOL_PARITY=False`、`BMDRT_WINDOW_GATE_SHADOW=False`，**仍默认关闭** |
| 本地排除项 | 44 项原始二进制、缓存、`partial`、`.sheet-materials`、`output` 等未纳入提交 |

### 6.1 默认生效代码逻辑（不受两开关控制）

关闭两个影子开关**不等于**回到父提交 `79d36011...` 的行为。以下默认生效逻辑已随提交入库，并有对应专项测试：

1. **V/K ZARC Q 包络下界修正**（`tau_lo**0.3/r_max` → `tau_lo/r_max`）及 X 族同步，修复 V→P 误判（`tests/test_v_q_bound.py`）；
2. **P/X 替代拟合保护**与 P surrogate guard，避免 P 族以更差拟合替代 V（`tests/test_p_surrogate_guard.py`）；
3. **X 的 A 态封顶**（`x_state_cap_reasons`、采纳比 1.4×）与同族 `simple_rank_key` 排序，防止跨族 `_simp` 误升 A 态（`tests/test_x_state_guard.py`、`tests/test_stage_a_hygiene.py`）；
4. **X-RSER-K1 别名归一**到 `N-nested1`，避免重复计数；`search_complete=plan_complete` 条件计划池语义与 Q1 不可辨识警示写入 `docs/软件使用指南.md` §9.4。

### 6.2 提交后收尾（不回滚、不重开科学判据）

- 72 个阶段 `.log` / `.out` 文件归档至 `research/archive/run_logs_20261227/`，保持原相对路径；逐行敏感扫描未见凭据、邮箱、UNC 路径或公司数据，仅含本机项目/测试路径与测试函数名，详见该目录 `README.md`。正式报告、快照与代码未改动。
- `docs/软件使用指南.md` 版本日期更新为 `2026-12-27`；§3.1 X 族描述更正为「特殊连接结构（PALL/QSER/RSER），含 W/Ws/Wo 变体；扩散耦合为数学阻抗结构描述，不应解释为独立物理扩散过程」。
- `app/panel/panel.js` AUTO 说明同步更正过时的「X 族不在路由范围内」，写明二档池含 `X-QSER-K1/K2-ZARC-W` 与 parity 开关下的 `V-K2-ZARC-W`。
- 未新增模型池、硬门或大规模拟合实验；Stage A–D 判据与回归结论保持不变。

### 6.3 面板 AUTO 令牌校验修复（提交后补丁）

- 现象：面板勾选「指纹路由」提交批量拟合时报错 `未知电路 ['AUTO']；用 /api/models 查可用列表`。
- 根因：`/api/models` 将 `AUTO` 作为伪模型令牌暴露给前端，但 `/api/fit` 的电路名白名单只认固定电路 `MODELS`，未包含 `AUTO` 令牌；下游 `fit_spectrum` 本就会在展开前拦截 `AUTO` 进入 `fit_route`。与发布收尾文案改动无关。
- 修复：`panel_routes.py` 白名单在 `AUTO in FAMILY_MODELS` 时纳入 `AUTO`；新增接口回归 `tests/test_api_auto_token.py`（注册于 `tests/run_all.py --api`），覆盖 AUTO 受理并完成拟合、非法电路名仍拒绝。
- 验证：`python tests/run_all.py --api` → **141 通过，0 失败**（核心 139 + 接口 2）。需重启面板进程后生效。
