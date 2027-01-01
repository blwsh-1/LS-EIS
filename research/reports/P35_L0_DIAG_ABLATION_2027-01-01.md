# P35：L0 diag 成本消融（额外工程项 #1，2027-01-01）

## 问题

`fit_sched.l0_one()` 以 `diag=True` 调 `fit_one_cached`，`pre_gate` 的注释写
「k 次差分，耗时 <1%」——这句从未实测。`pre_gate` 产出的 `pre_hard` 只是
L0 的排序证据（不作前置硬拒绝），所以需要知道：diag 到底多贵、能不能关。

## 方法（`research/tools/l0_diag_ablation.py`）

- 范围：real22（22）、moo3（14）、synth 每真值电路取首条（14）共 **50 条谱**；
- 每条谱做两次**完整 L0 遍历**（`l0_screen(models=U0)`，76 个规范模型，
  `budget_s=0` 不截断，`params()` 生产默认含按族起点 NA=4/P=8），一次 diag=True、
  一次 diag=False（monkeypatch `fit_cache.fit_one_cached` 强制 diag 值）；
- 口径：无磁盘缓存（`BMDRT_FIT_CACHE_DIR=''`）、每次运行前 `fit_cache.reset()`、
  奇偶谱交替顺序（T→F / F→T）抵消漂移；6 workers，总墙钟 376.4 s；
- 正确性对照：逐模型比较两次的 `rwp_w / bic / status / at_bound` 是否逐位一致。

## 结果

| 数据集 | n | t_diag 均值 s | t_nodiag 均值 s | Δ均值 s | Δ中位 s | 占 L0 比 | 字段差异 |
|---|---:|---:|---:|---:|---:|---:|---:|
| real22 | 22 | 21.64 | 21.03 | +0.61 | +0.48 | 2.8% | 0 |
| moo3 | 14 | 23.64 | 23.27 | +0.37 | +0.46 | 1.6% | 0 |
| synth（14 电路） | 14 | 20.96 | 20.39 | +0.57 | +0.23 | 2.7% | 0 |

- 50 谱逐谱配对：Δ 均值 **+0.52 s/谱**、中位 **+0.24 s/谱**；单谱 Δ 范围
  −6.1 ~ +6.7 s（墙钟噪声远大于效应），结论靠 50 谱配对均值。
- 逐模型（50 谱平均，`per_model_top20`）：最贵的是 X 族 / K4：
  `X-QSER-K3-ZARC-W` +0.034 s（1.13×）、`X-PALL-K3-ZARC-Ws` +0.038 s（1.11×）、
  `V-K4-ZARC-W` +0.030 s（1.07×）；其余模型大多落在噪声内。
- **结果逐位不变**：50 谱 × 76 模型 `rwp_w/bic/status/at_bound` 差异 = 0
  （diag 只往结果里加 `rel_se/corr/cond_number/q_bound/arc_at_lo/frac_best` 等字段）。

## 结论

1. 「<1%」低估约 2–3 倍：实测 **2–3%**（+0.4~0.6 s / 次全池 L0，均值约 20 s）。
   量级上仍远小于 L0 本身，不是主成本，但不能再写 <1%。
2. **diag 不能关**：`pre_gate → candidate_gate` 需要 `rel_se / frac_best /
   cond_number` 才能给 `pre_hard` 标记（关掉后这些字段缺失，标记失效）。
   因此保留 `diag=True`，只把注释改成实测值。
3. 对时间闸的影响：全池 L0 每谱多 0.5 s；与早停快路径（2.9 s）比，开 diag 的
   全池 L0 约 20 s 中占比 2.5%，不是「指纹 vs 全池」决策的主要变量。

## 产物

- 脚本：`research/tools/l0_diag_ablation.py`
- 数据：`research/synth_bank/l0_diag_ablation.json`（summary / per_model_top20 /
  per_model_bottom5 / 50 条逐谱记录）
- `app/panel/fit_sched.py`：`pre_gate` docstring 的「<1%」改为实测 2–3%（仅注释）
