# P9 修改前后 commit SHA

## 修改前（生产基线）

| 项 | 值 |
|---|---|
| commit | `8400856efbcb9d335bfb2320bae3097fdf0f7194`（短 `8400856`） |
| 作者 / 日期 | blwsh-1 / 2026-12-21 18:34:08 +0800 |
| message | `feat(route): replace full-family escalation with screened tier-2 pool (P family + V/NA core, 21-26 models); drop W-dependent P models on blocked signature; keep 0.95 noise threshold` |
| 状态 | 该 commit 之前 `fit_route.py` 无 `noise_est_local` / `resid_structure` / `veto_reason` / `need_escalate` / `escalation_batches` / `early_stop_check`；`fit_pipeline.py` 的 `_detect_L` 仍带 `ls_kk.lin_kk` 回退；无 `fit_cache.py` |

## 修改后（P9 冻结）

| 项 | 值 |
|---|---|
| commit | `a356c73b49d32404881164cc1b500fb7ca8b3da1`（短 `a356c73`） |
| 作者 / 日期 | blwsh-1 / 2026-12-22 13:35:59 +0800 |
| message | `feat(route): P9 evidence-driven model scheduling (p9_v1) with residual veto, split batches, early stop, and fit cache` |
| 范围 | 86 文件，+144309 / −88（3 个 app 文件 + 31 个 delivery 文件 + 30 个 research 文件 + 22 个 tests 文件） |
| 分支 / 远端 | `main` → `https://github.com/blwsh-1/LS-EIS.git` |

## 修改文件清单（代码）

| 文件 | 状态 | 说明 |
|---|---|---|
| `app/panel/fit_route.py` | M | 917 行；P9 全部调度逻辑（阈值 / 噪声 / 残差 / 决策 / 分批 / 早停） |
| `app/panel/fit_pipeline.py` | M | `_detect_L` 两判据化、删 Lin-KK 回退；`fit_spectrum` 加 `prefit` / `seed_basis`；`fit_counts` 返回 |
| `app/panel/fit_cache.py` | A | 统一拟合缓存（189 行） |
| `tests/test_route.py` | A | 21 项路由断言 |
| `tests/*` | A | 其余 21 个测试文件一并入库（此前 tests/ 未跟踪） |

## 复现 SHA

```bash
git rev-parse HEAD                 # a356c73b49d32404881164cc1b500fb7ca8b3da1
git show --stat HEAD | head -20
git diff 8400856 a356c73 --stat -- app/panel/fit_route.py app/panel/fit_pipeline.py
```

## 回滚

```bash
# 运行时回滚（不改代码）：退回 fingerprint_v3（0.95 乘子 / 无否决 / 单池整池重拟）
set BMDRT_ROUTE_P9=0
# 代码级回滚
git revert a356c73
```
