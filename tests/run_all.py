# -*- coding: utf-8 -*-
"""统一测试入口（只用标准库，无需 pytest）。

在仓库根目录运行：
    runtime/python.exe tests/run_all.py              # 默认：阶段单元测试 + 状态安全
    runtime/python.exe tests/run_all.py --api         # + 服务接口回归（起临时服务）
    runtime/python.exe tests/run_all.py --fuzz        # + 全接口畸形请求 fuzz
    runtime/python.exe tests/run_all.py --real        # + 真实 state 拷贝回归（有 data/state.json 时）
    runtime/python.exe tests/run_all.py --e2e         # + 前端交互回归（需 node + Edge）
    runtime/python.exe tests/run_all.py --all         # 全部

约定：全部测试用临时 BMDRT_FIT_HOME / 临时数据拷贝，不写真实 data/。
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
sys.path.insert(0, str(TESTS))

SUITES = {
    'core': [                       # 默认套件（快）
        'test_close_empty.py',
        'test_rwp_of_cost.py',
        'test_adopt_filter.py',
        'test_best_convergence.py',
        'test_state_safety.py',
        'test_result_state.py',
        'test_decide_gates.py',
        'test_joint_fit.py',
        'test_rs_gate.py',
        'test_r_bound_gate.py',
        'test_v_q_bound.py',
        'test_p_surrogate_guard.py',
        'test_stage_a_hygiene.py',
        'test_x_state_guard.py',
        'test_pool_parity_window_shadow.py',
        'test_cache.py',
        'test_route.py',
        'test_coverage.py',
        'test_model_registry.py',
        'test_fit_sched.py',
        'test_sched_eval.py',
        'test_sched_route.py',
        'test_sched_route_pilot.py',
        'test_c4_prune.py',
        'test_c4_holdout_probe.py',
        'test_equiv_audit.py',
        'test_real_fullpool_audit.py',
        'test_q5_q7.py',
        'test_gate_review.py',
        'test_q6_pool.py',
        'test_adopt_mid_ref.py',
        'test_q4_fp_prior.py',
        'test_q15_shadow_budget.py',
        'test_l2_probe.py',
        'test_shadow_scoreboard.py',
        'test_adopt_ref_classify.py',
        'test_complexity.py',
        'test_auto_real.py',
        'test_d7_v2.py',
    ],
    'api': ['test_server_api.py', 'test_api_auto_token.py'],
    'fuzz': ['test_fuzz_api.py'],
    'real': ['test_real_state.py'],
}


def _run_module(path: Path):
    ok = fail = 0
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:
        print(f'  FAIL  {path.stem} (import)', flush=True)
        print('       ' + traceback.format_exc().replace('\n', '\n       '), flush=True)
        return 0, 1
    funcs = [(n, v) for n, v in mod.__dict__.items()
             if n.startswith('test_') and callable(v)]
    if not funcs:
        print(f'  [WARN] {path.name}: 没有 test_* 函数')
        return 0, 0
    for name, fn in funcs:
        t0 = time.time()
        try:
            fn()
            print(f'  PASS  {path.stem}.{name}  ({time.time() - t0:.2f}s)', flush=True)
            ok += 1
        except Exception:
            print(f'  FAIL  {path.stem}.{name}  ({time.time() - t0:.2f}s)', flush=True)
            print('       ' + traceback.format_exc().replace('\n', '\n       '),
                  flush=True)
            fail += 1
    return ok, fail


def main(argv=None):
    ap = argparse.ArgumentParser(description='EIS panel test runner')
    ap.add_argument('--api', action='store_true', help='服务接口回归')
    ap.add_argument('--fuzz', action='store_true', help='全接口畸形请求 fuzz')
    ap.add_argument('--real', action='store_true', help='真实 state 拷贝回归')
    ap.add_argument('--e2e', action='store_true',
                    help='Edge 无头前端回归（需 node + Edge）')
    ap.add_argument('--all', action='store_true', help='全部套件')
    args = ap.parse_args(argv)

    # 测试隔离（task 5）：磁盘拟合缓存默认开启后，同一进程/多次测试运行之间
    # 复用缓存会让「真实拟合次数」「首次必须 miss」这类断言随上一次运行结果
    # 漂移。测试套件统一关闭磁盘缓存；需要验证默认开启行为的用例在子进程里
    # 显式去掉该 env 并用临时 BMDRT_FIT_HOME（见 test_cache.py）。
    os.environ.setdefault('BMDRT_FIT_CACHE_DIR', '')

    suites = ['core']
    if args.all or args.api:
        suites.append('api')
    if args.all or args.fuzz:
        suites.append('fuzz')
    if args.all or args.real:
        suites.append('real')

    total_ok = total_fail = 0
    t_all = time.time()
    for suite in suites:
        print(f'== suite: {suite} ==', flush=True)
        for fname in SUITES[suite]:
            p = TESTS / fname
            if not p.exists():
                print(f'  [WARN] 缺少 {fname}')
                continue
            ok, fail = _run_module(p)
            total_ok += ok
            total_fail += fail

    if args.e2e or args.all:
        print('== suite: e2e (node + Edge headless) ==', flush=True)
        node = shutil.which('node')
        js = TESTS / 'e2e_ui.js'
        if not node:
            print('  SKIP: 未找到 node')
        elif not js.exists():
            print('  SKIP: 缺少 e2e_ui.js')
        else:
            t0 = time.time()
            r = subprocess.run([node, str(js)], cwd=str(ROOT))
            if r.returncode == 0:
                print(f'  PASS  e2e_ui.js  ({time.time() - t0:.1f}s)', flush=True)
                total_ok += 1
            else:
                print(f'  FAIL  e2e_ui.js  ({time.time() - t0:.1f}s)', flush=True)
                total_fail += 1

    print(f'\n== 合计：{total_ok} 通过，{total_fail} 失败（{time.time() - t_all:.1f}s）==')
    return 1 if total_fail else 0


if __name__ == '__main__':
    sys.exit(main())
