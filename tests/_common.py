# -*- coding: utf-8 -*-
"""测试公共工具（只用标准库）：路径、临时数据目录、临时服务、断言收集。

约定：所有会写盘的测试都必须使用临时 BMDRT_FIT_HOME，禁止写真实 data/。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / 'runtime' / 'python.exe'
if not PY.exists():
    PY = Path(sys.executable)


def ensure_app_path():
    """把 app/panel 与 app 放到 sys.path 最前面（优先当前仓库源码）。"""
    for p in (str(ROOT / 'app' / 'panel'), str(ROOT / 'app')):
        if p in sys.path:
            sys.path.remove(p)
        sys.path.insert(0, p)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class Checker:
    """收集断言结果，最后统一报失败。"""

    def __init__(self, name=''):
        self.name = name
        self.fails = []

    def check(self, cond, msg, info=None):
        if cond:
            return True
        self.fails.append(msg if info is None else f'{msg}: {info}')
        return False

    def finish(self):
        if self.fails:
            raise AssertionError(
                f'{len(self.fails)} 项失败:\n  ' + '\n  '.join(self.fails))


class TempHome:
    """临时 BMDRT_FIT_HOME（含 workspace/），用完自动清理。"""

    def __init__(self, prefix='eis_test_'):
        self.path = tempfile.mkdtemp(prefix=prefix)
        self.workspace = os.path.join(self.path, 'workspace')
        os.makedirs(self.workspace, exist_ok=True)

    def env(self, **extra):
        e = dict(os.environ, BMDRT_FIT_HOME=self.path, PYTHONIOENCODING='utf-8')
        e.update({k: str(v) for k, v in extra.items()})
        return e

    def cleanup(self):
        shutil.rmtree(self.path, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.cleanup()


class ServerProc:
    """在临时 home 上起一个真实面板服务（子进程），等 /api/health 就绪。"""

    def __init__(self, home: TempHome, timeout=30.0):
        self.home = home
        self.port = free_port()
        self.log_path = os.path.join(home.path, 'srv.log')
        self._log = open(self.log_path, 'w', encoding='utf-8')
        self.proc = subprocess.Popen(
            [str(PY), str(ROOT / 'app' / 'panel' / 'server.py')],
            env=home.env(EIS_PANEL_PORT=self.port),
            stdout=self._log, stderr=subprocess.STDOUT)
        self.base = f'http://127.0.0.1:{self.port}'
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                st, _, _ = self.req('GET', '/api/health', timeout=1)
                if st == 200:
                    return
            except Exception:
                pass
            if self.proc.poll() is not None:
                raise RuntimeError('服务启动即退出：\n' + self.log_tail())
            time.sleep(0.1)
        self.stop()
        raise RuntimeError('服务未就绪：' + self.log_tail())

    def req(self, method, path, body=None, raw=None, timeout=60):
        data = raw if raw is not None else (
            json.dumps(body).encode() if body is not None else None)
        r = urllib.request.Request(
            self.base + path, data=data, method=method,
            headers={'Content-Type': 'application/json'} if data is not None else {})
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                return resp.status, resp.read(), dict(resp.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def reqj(self, method, path, body=None, raw=None, timeout=60):
        code, data, hdr = self.req(method, path, body, raw, timeout)
        try:
            return code, json.loads(data.decode('utf-8')), hdr
        except Exception:
            return code, {'_raw': data[:200]}, hdr

    def log_tail(self, n=3000):
        try:
            return open(self.log_path, encoding='utf-8', errors='replace').read()[-n:]
        except OSError:
            return ''

    def stop(self):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        try:
            self._log.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stop()
