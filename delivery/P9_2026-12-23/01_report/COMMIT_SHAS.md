# P9 / Stage B / P3 / Stage C 修改前后 commit SHA

## 修改前（生产基线）

| 项 | 值 |
|---|---|
| commit | `8400856efbcb9d335bfb2320bae3097fdf0f7194`（短 `8400856`） |
| 作者 / 日期 | blwsh-1 / 2026-12-21 18:34:08 +0800 |
| message | `feat(route): replace full-family escalation with screened tier-2 pool (P family + V/NA core, 21-26 models); drop W-dependent P models on blocked signature; keep 0.95 noise threshold` |
| 状态 | 该 commit 之前 `fit_route.py` 无 `noise_est_local` / `resid_structure` / `veto_reason` / `need_escalate` / `escalation_batches` / `early_stop_check`；`fit_pipeline.py` 的 `_detect_L` 仍带 `ls_kk.lin_kk` 回退；无 `fit_cache.py` |

## 提交链（`main`）

| 阶段 | commit | 日期 | 内容 |
|---|---|---|---|
| P9 冻结 | `a356c73b49d32404881164cc1b500fb7ca8b3da1` | 2026-12-22 13:35:59 | P9 证据驱动模型调度（`p9_v1`）：残差否决、拆批、早停、拟合缓存 |
| P9 文档 | `5245c41510081e382159876428658ea79818763a` → `a4535589de344b286c84644a2c828ec716ab3a6c` | 2026-12-22 13:37 | 填 `a356c73` SHA、COMMIT_SHAS、MANIFEST 排除自身 |
| Stage A | `8964b5bbc50a7327a296046be89ad65a4001c256` | 2026-12-22 17:11:33 | 缓存键绝对尺度 + 模型/环境签名 + 完整 `BMDRT_ROUTE_P9` 回滚 |
| **Stage B** | `d66d6c49979fe7a68be7eec4839aff205c962ffb` | 2026-12-23 00:28:25 | 早停保护升级：3 哨兵进批一、计算早停 vs 搜索完成、首轮 `seed_basis` 统一 |
| **P3** | `e456eb78b0f91872009c3289fee3c5bab87eda52` | 2026-12-23 03:21:41 | 指纹软证据（8° 冻结）+ 80 条扩充真实谱评估 |
| **Stage C（本交付）** | 见本节下方「Stage C 交付提交」 | 2026-12-23 | 旧名归档重生成、101 基线刷新、LF 规范化 MANIFEST、交付文档与 SHA 对齐 |

**生产代码确认**：`git diff --stat e456eb7 -- app tests` 为空 —— Stage C 未修改任何生产代码或测试，只更新交付材料、研究归档与报告。因此本交付的生产行为完全由 `e456eb7` 冻结。

## 修改文件清单（代码，相对 `8400856`）

| 文件 | 状态 | 说明 |
|---|---|---|
| `app/panel/fit_route.py` | M | 1242 行；P9 调度 + Stage A 缓存/回滚修复 + Stage B 哨兵/竞争报告/搜索边界 + P3 软证据分级 |
| `app/panel/fit_pipeline.py` | M | `_detect_L` 两判据化（删 Lin-KK 回退）、`prefit` / `seed_basis`、`fit_counts`、P3 `_hf_trigger()` 单一阈值源 |
| `app/panel/fit_cache.py` | A | 统一拟合缓存（280 行） |
| `tests/test_route.py` | A | 32 项路由断言（含 S066/S097/G04 真实端到端、P3 软证据、回滚完整性） |
| `tests/fixtures/*.json` | A | 3 个真实谱固件（`s066_arcRL_v5.json`、`s097_p03_v6.json`、`g04_p44a.json`） |
| `tests/*` | A | 其余测试文件一并入库（此前 `tests/` 未跟踪） |

## Stage C 交付提交

> 打包时不能自引用尚未产生的 SHA；交付提交完成后回填实际 SHA 并重算 MANIFEST，
> 以保证「配置报告与 SHA 一致」。

- Stage C 交付提交：`d46938e36c2facc4562565b44bf37f493ebe57e2`（短 `d46938e`；65 文件，含本交付 36 文件）
- SHA 回填提交：即包含本段文字的提交（SHA 见 `git log -1 --format=%H`；只改 `COMMIT_SHAS.md` 与 `MANIFEST.json`，生产代码与数据零改动）

## 复现 SHA

```bash
git rev-parse HEAD                 # 最终提交 SHA
git log --oneline 8400856..HEAD    # 完整提交链
git diff --stat e456eb7 -- app tests   # 应为空（Stage C 零生产代码改动）
git diff 8400856 e456eb7 --stat -- app/panel/fit_route.py app/panel/fit_pipeline.py
```

## 回滚

```bash
# 运行时回滚（不改代码）：退回 fingerprint_v3（0.95 乘子 / 无否决 / 单池整池重拟）
set BMDRT_ROUTE_P9=0
# 代码级回滚（P9 整体）
git revert a356c73
# 仅回滚 Stage B / P3（按需挑 commit）
git revert e456eb7 d66d6c4
```
