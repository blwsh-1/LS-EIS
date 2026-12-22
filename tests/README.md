# 测试说明

统一入口（只用标准库，无需 pytest）：

```bat
runtime\python.exe tests\run_all.py            :: 阶段单元测试 + 状态安全
runtime\python.exe tests\run_all.py --api      :: + 服务接口回归（临时服务 + 随机端口）
runtime\python.exe tests\run_all.py --fuzz     :: + 全接口畸形请求 fuzz
runtime\python.exe tests\run_all.py --real     :: + 真实 data/workspace/state.json 拷贝回归
runtime\python.exe tests\run_all.py --e2e      :: + 前端交互回归（需 node + Edge）
runtime\python.exe tests\run_all.py --all      :: 以上全部
```

约定：

- 所有测试用临时 `BMDRT_FIT_HOME`（或真实 state 的临时拷贝），**不写真实 `data/`**。
- 路径全部相对仓库根自动定位，不依赖本机其它目录。
- 每个 `test_*.py` 可单独运行：`runtime\python.exe tests\test_rwp_of_cost.py`。
- `test_real_state.py` / `e2e_ui.js` 需要本机存在 `data/workspace/state.json`，缺失会 SKIP。
- `--e2e` 需要 node（内置 WebSocket）与 Edge；可用环境变量 `EDGE_PATH` 指定浏览器路径。

文件：

| 文件 | 内容 |
|---|---|
| `test_close_empty.py` | `decide()` 对 NaN BIC 的过滤 |
| `test_rwp_of_cost.py` | `_rwp_of_cost` 分母与早停门 |
| `test_adopt_filter.py` | 未收敛候选不参与 adopt 基准 |
| `test_best_convergence.py` | `fit_one` 优先收敛解 |
| `test_state_safety.py` | 曲线瘦身/落盘剥离与重建、坏档保留/回退、自动备份、schema、单实例端口扫描 |
| `test_result_state.py` | 结果四态 A/B/C/D 纯函数、未采样族、`fit_spectrum` 附着四态、导出 `state/state_note/rel_se` 与声明 |
| `test_rs_gate.py` | `_detect_L` 独立版回退（ls_kk）；高频感抗端 Rs 偏差门降级为告警、容抗端仍硬剔 |
| `test_cache.py` | 缓存 LRU 上限/淘汰、出图缓存命中与换参失效、写状态清缓存、DRT/KK 缓存与版本失效 |
| `test_server_api.py` | 导入/拟合/出图/掩码/DRT/导出/回收站/会话快照接口回归 |
| `test_fuzz_api.py` | 14 个 POST × 33 种畸形 body + 25 个 GET 异常参数，不得断连或 5xx |
| `test_real_state.py` | 真实 state 拷贝：剥离保存 + 8 种图 + 3 种导出 + 重启重建曲线 |
| `e2e_ui.js` | Edge 无头前端：Rct 出图、空选保持隐藏、相位单位上传、刷新同步 |
| `snapshot_api.py` | 工具（不被 run_all 自动执行）：固定 44 项请求生成接口响应快照，`--cmp` 对比重构前后 |

重构对比用法：

```bat
runtime\python.exe tests\snapshot_api.py --out D:\Temp\snap_before.json
:: ...改动后...
runtime\python.exe tests\snapshot_api.py --out D:\Temp\snap_after.json
runtime\python.exe tests\snapshot_api.py --cmp D:\Temp\snap_before.json D:\Temp\snap_after.json
```
