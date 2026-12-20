# -*- coding: utf-8 -*-
"""LS 拟合绿色版入口（单进程面板服务，仅最小二乘）。

    bmdrt_fit.exe              起服务 + 开独立窗口（端口 8766，被占自动 +1）
    bmdrt_fit.exe --port 8800  指定端口
    bmdrt_fit.exe --no-browser 只起服务（调试/被别的壳调用）
    bmdrt_fit.exe --default-browser  不用 Edge/Chrome 的 --app 窗口，走默认浏览器
    bmdrt_fit.exe --version

与源码运行的差别只有三件事：路径根、日志、单实例。拟合逻辑一行不改。

依赖 P0 补丁（见 docs/PACKAGING_PLAN.md §2）：panel/server.py 的 WS / SNAP_DIR
和 panel/fit_engine.py 的 outdir 必须读 BMDRT_FIT_HOME，否则会往只读的
_MEIPASS 里写。本文件负责设置该变量。
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

APP_NAME = "ls_fit"
VERSION = "0.1.0"
DEFAULT_PORT = 8766
SNAP_PREFIX = "session_"
MIGRATED_MARK = ".migrated_from_localappdata"


# ---------------------------------------------------------------- 路径

def resource_root() -> Path:
    """只读资源根（panel.html 等）。

    三种形态：
      frozen        → _MEIPASS（PyInstaller）
      sidecar 分发  → launcher.py 与 panel/ 同级（app/），资源根就是 app/
      仓库内运行    → packaging/ 的上一级（仓库根，panel/ 在根下）
    """
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    here = Path(__file__).resolve().parent
    if (here / "panel" / "server.py").exists():
        return here
    return here.parent


def data_root() -> Path:
    """可写数据根：workspace / results / figures / logs。"""
    env = os.environ.get("BMDRT_FIT_HOME")
    if env:
        return Path(env).expanduser()
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if (exe_dir / "portable.flag").exists():
            return exe_dir / "data"
        base = os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    here = Path(__file__).resolve().parent
    # sidecar 版：<root>/app/launcher.py + <root>/runtime/python.exe
    # 2026-12-15：绿色版与安装版统一把数据放 <root>/data（workspace 状态、
    # results、figures、logs）；会话快照在 <root>/app/results（与旧版
    # D:/EIS/LSFit/app/results 同一位置），见 session_dir()。不再写
    # %LOCALAPPDATA%\ls_fit；只有老安装目录（只有 installed.flag、没有
    # runtime）才回落到 LOCALAPPDATA。
    root = here.parent
    if (root / "runtime" / "python.exe").exists():
        return root / "data"
    if (root / "installed.flag").exists():
        base = os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    return root


def legacy_home() -> Path | None:
    """旧版安装的数据根 %LOCALAPPDATA%\\ls_fit（仅当当前数据根不是它时返回）。"""
    base = os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
    old = Path(base) / APP_NAME
    try:
        if old.resolve() == data_root().resolve():
            return None
    except OSError:
        pass
    return old if old.is_dir() else None


def migrate_legacy(old: Path, home: Path, root: Path | None = None) -> list[str]:
    """把旧版 %LOCALAPPDATA%\\ls_fit 的状态/快照/图片拷进 home。

    只在 home 里还没有 state.json 时做（不覆盖新数据）；只复制不删除，
    旧目录原样保留。返回迁移了什么（写进日志）。"""
    notes = []
    if not old.is_dir():
        return notes
    try:
        if (old.resolve() == home.resolve()):
            return notes
    except OSError:
        return notes
    if (home / "workspace" / "state.json").exists():
        return notes
    import shutil                      # 局部导入：data_root() 被打包脚本单独导入
    old_state = old / "workspace" / "state.json"
    dst_state = home / "workspace" / "state.json"
    if (old_state.exists()
            and (not dst_state.exists()
                 or old_state.stat().st_size > dst_state.stat().st_size)):
        shutil.copy2(old_state, dst_state)
        notes.append(f"state.json ← {old_state}")
    # 快照：旧版在 <old>\results\，新版在 session_dir(home, root)
    dst_snap = session_dir(home, root)
    for src_dir in (old / "results",):
        if src_dir.is_dir():
            for src in sorted(src_dir.glob("session_*.json")):
                if src.is_file() and not (dst_snap / src.name).exists():
                    shutil.copy2(src, dst_snap / src.name)
                    notes.append(f"app/results/{src.name} ← {src}")
    src_dir = old / "figures"
    if src_dir.is_dir():
        for src in sorted(src_dir.glob("*")):
            if src.is_file() and not (home / "figures" / src.name).exists():
                shutil.copy2(src, home / "figures" / src.name)
                notes.append(f"figures/{src.name} ← {src}")
    return notes


def migrate_from_root(old_root: Path, home: Path, root: Path | None = None) -> list[str]:
    """把同一安装目录里旧版留下的数据（<root>/app/results 快照、
    <root>/app/panel/workspace/state.json）拷进 <root>/data。只拷不删、
    不覆盖已有文件。"""
    notes = []
    if not old_root.is_dir() or old_root.resolve() == home.resolve():
        return notes
    import shutil
    dst = session_dir(home, root or old_root)
    src_snap = old_root / "app" / "results"
    if src_snap.is_dir():
        for src in sorted(src_snap.glob("session_*.json")):
            if src.is_file() and not (dst / src.name).exists():
                shutil.copy2(src, dst / src.name)
                notes.append(f"app/results/{src.name} ← {src}")
    for cand in (old_root / "app" / "panel" / "workspace" / "state.json",
                 old_root / "workspace" / "state.json"):
        if cand.exists():
            dst_state = home / "workspace" / "state.json"
            if (not dst_state.exists()
                    or cand.stat().st_size > dst_state.stat().st_size):
                shutil.copy2(cand, dst_state)
                notes.append(f"state.json ← {cand}")
            break
    return notes


def app_root(home: Path) -> Path:
    """安装目录（= launcher.py 所在 app/ 的上一级）。"""
    return Path(__file__).resolve().parent.parent


def session_dir(home: Path, root: Path | None = None) -> Path:
    """会话快照目录：安装版 <安装目录>/app/results，绿色版 <绿色版目录>/data/results。

    2026-12-15 用户的期望：“像旧版 D:/EIS/LSFit/app/results 一样有个 results
    文件夹”。能拿到 app/ 的真实位置时直接用它上一级 + app/results
    （D:/LSFit/app/results、绿色版/数据目录 results）；拿不到（被测试直接
    调）就退化为 <数据根>/results。
    """
    if root is None:
        root = app_root(home)
    try:
        if (root / "app").is_dir():
            return root / "app" / "results"
    except OSError:
        pass
    return home / "results"


def prepare_home(home: Path, root: Path | None = None) -> None:
    for sub in ("workspace", "workspace/results", "results", "figures", "logs"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    session_dir(home, root).mkdir(parents=True, exist_ok=True)


def setup_logging(home: Path) -> None:
    """窗口模式 sys.stdout 是 None，print 会抛 AttributeError。"""
    log = home / "logs" / "panel.log"
    try:
        f = open(log, "a", encoding="utf-8", buffering=1)
    except OSError:
        return
    if sys.stdout is None:
        sys.stdout = f
    if sys.stderr is None:
        sys.stderr = f
    print(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} start =====", flush=True)


def fatal(msg: str) -> None:
    """无控制台时用户看不到 traceback，弹个框。"""
    print(msg, flush=True)
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, msg[:2000], APP_NAME, 0x10)
        except Exception:
            pass


# ---------------------------------------------------------------- 控制台

def hide_own_console() -> None:
    """双击启动时藏控制台；从已有 cmd 启动时不动。"""
    if not getattr(sys, "frozen", False) or os.name != "nt":
        return
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        if k32.GetConsoleProcessList((ctypes.c_uint * 2)(), 2) <= 1:
            ctypes.windll.user32.ShowWindow(k32.GetConsoleWindow(), 0)
    except Exception:
        pass


# ---------------------------------------------------------------- 端口

def _serving(port: int, timeout: float = 0.6) -> bool:
    """该端口上已经有本面板在跑吗（判 /api/health 的服务标记，不只看 200：
    别的程序恰好占这个端口也返回 200 时，不能误判成「本面板已在运行」）。"""
    try:
        with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/health", timeout=timeout) as r:
            if r.status != 200:
                return False
            try:
                info = json.loads(r.read(4096).decode("utf-8", "replace"))
            except Exception:
                return False
            return isinstance(info, dict) and info.get("service") == "eis-batch-panel"
    except Exception:
        return False


def _running_panel_port(preferred: int, span: int = 20):
    """在 preferred..preferred+span 范围内找已在运行的本面板。

    上一实例可能因 preferred 端口被占而漂移到 +1/+2；只查 preferred 会在
    「旧实例漂走了」时再起一个新进程，两个进程共享同一 data/workspace/state.json，
    互相覆盖对方的保存。"""
    for p in range(preferred, preferred + span):
        if 1 <= p <= 65535 and _serving(p, 0.25):
            return p
    return None


def free_port(preferred: int, span: int = 20) -> int:
    for p in range(preferred, preferred + span):
        if not (1 <= p <= 65535):
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", p))
                return p
            except (OSError, OverflowError):
                continue
    raise SystemExit(f"[{APP_NAME}] {preferred}..{preferred + span} 全被占用")


# ---------------------------------------------------------------- 原生窗口壳
WINDOW_TITLE = "EIS批量拟合"


def _webview_module():
    """pywebview 可用时用它做原生壳（WebView2），否则退回 Edge --app。"""
    try:
        import webview
        return webview
    except Exception:
        return None


def _native_hwnd():
    if os.name != "nt":
        return 0
    import ctypes
    return ctypes.windll.user32.FindWindowW(None, WINDOW_TITLE)


class WindowApi:
    """暴露给网页 window.pywebview.api：标题栏按钮调这里操作真实窗口。"""

    def minimize(self):
        h = _native_hwnd()
        if h:
            import ctypes
            ctypes.windll.user32.ShowWindow(h, 6)      # SW_MINIMIZE

    def toggleMaximize(self):
        h = _native_hwnd()
        if not h:
            return
        import ctypes
        u = ctypes.windll.user32
        u.ShowWindow(h, 9 if u.IsZoomed(h) else 3)     # SW_RESTORE / SW_MAXIMIZE

    def maximize(self):
        self.toggleMaximize()

    def close(self):
        h = _native_hwnd()
        if h:
            import ctypes
            ctypes.windll.user32.PostMessageW(h, 0x0010, 0, 0)  # WM_CLOSE


def open_pywebview(url: str) -> bool:
    """无边框原生窗口，标题栏由 panel.html 自己画。阻塞到窗口关闭。"""
    webview = _webview_module()
    if webview is None:
        return False
    webview.create_window(WINDOW_TITLE, url, width=1280, height=820,
                          frameless=True, resizable=True,
                          js_api=WindowApi())
    webview.start()
    return True


def _open_app_window(url: str) -> bool:
    """用 Edge/Chrome 的 --app 模式开独立窗口，失败返回 False。

    只是换一种打开方式，不经过任何拟合代码，对速度没有影响。
    """
    if os.name != "nt":
        return False
    roots = [os.environ.get("ProgramFiles(x86)"),
             os.environ.get("ProgramFiles"),
             os.environ.get("LOCALAPPDATA")]
    rels = [("Microsoft", "Edge", "Application", "msedge.exe"),
            ("Google", "Chrome", "Application", "chrome.exe")]
    for root in roots:
        if not root:
            continue
        for rel in rels:
            exe = Path(root).joinpath(*rel)
            if not exe.exists():
                continue
            try:
                subprocess.Popen(
                    [str(exe), f"--app={url}"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=0x08000000)          # CREATE_NO_WINDOW
                return True
            except OSError:
                continue
    return False


def open_when_ready(port: int, timeout_s: float = 90.0,
                    app_window: bool = True) -> None:
    """等端口真的能连上再开窗口。

    轮询粒度从 0.3 s 收到 0.08 s：服务端就绪本身只要 ~1.2 s，0.3 s 的粒度
    意味着平均白等 0.15 s、最坏 0.3 s，占启动时间的 1/4。
    """
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                url = f"http://127.0.0.1:{port}"
                if app_window and _open_app_window(url):
                    return
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.08)


# ---------------------------------------------------------------- 主流程

def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    # 先落日志再 print：窗口模式下 sys.stdout 是 None，先 print 会崩。
    home = data_root()
    root = app_root(home)
    snaps = session_dir(home, root)
    os.environ["BMDRT_FIT_HOME"] = str(home)
    os.environ["BMDRT_FIT_RESULTS"] = str(snaps)
    prepare_home(home, root)
    setup_logging(home)
    # 旧安装版数据在 %LOCALAPPDATA%\ls_fit：只在此 home 还没有状态时
    # 拷一份过来（不删旧目录），免得升级后 15 条谱和快照"凭空消失"。
    # 同目录旧版（<root>/app/results、<root>/app/panel/workspace）→ <root>/data
    try:
        moved_same = migrate_from_root(root, home, root)
    except Exception as exc:                         # noqa: BLE001
        moved_same = []
        print(f"[ls_fit] 迁移同目录旧数据失败：{exc!r}", flush=True)
    for m in moved_same:
        print(f"[ls_fit] 迁移旧数据：{m}", flush=True)
    old = legacy_home()
    if old is not None and not (home / MIGRATED_MARK).exists():
        try:
            moved = migrate_legacy(old, home, root)
            for m in moved:
                print(f"[ls_fit] 迁移旧数据：{m}", flush=True)
            # 迁移完成（含"旧目录没有可迁的"）后落一个标记：以后旧目录里哪怕
            # 又被别的东西写了新快照，也不会再自动拷进来。
            (home / MIGRATED_MARK).write_text(f"from={old}\n" + "\n".join(moved),
                                              encoding="utf-8")
        except Exception as exc:                     # noqa: BLE001
            print(f"[ls_fit] 迁移旧数据失败：{exc!r}", flush=True)

    if argv and argv[0] in ("--version", "-V"):
        print(f"{APP_NAME} {VERSION}")
        return 0

    want_browser = "--no-browser" not in argv
    app_window = "--default-browser" not in argv and "--edge-app" not in argv
    use_webview = want_browser and app_window and _webview_module() is not None
    port = DEFAULT_PORT
    if "--port" in argv:
        try:
            port = int(argv[argv.index("--port") + 1])
        except (IndexError, ValueError):
            print(f"[{APP_NAME}] --port 需要一个整数")
            return 2
        if not (1 <= port <= 65535):
            print(f"[{APP_NAME}] --port 需在 1..65535 之间（收到 {port}）")
            return 2

    os.chdir(home)                                  # 兜底：仍用相对路径的旧代码
    sys.path.insert(0, str(resource_root()))
    sys.path.insert(0, str(resource_root() / "panel"))
    hide_own_console()

    # 单实例：已经在跑就只开一个窗口，不重复起服务。
    # 端口可能已从 preferred 漂移，整个候选区间都要找（见 _running_panel_port）。
    run_port = _running_panel_port(port)
    if run_port is not None:
        print(f"[{APP_NAME}] 已在运行：http://127.0.0.1:{run_port}", flush=True)
        if want_browser:
            url = f"http://127.0.0.1:{run_port}"
            if use_webview:
                open_pywebview(url)
            elif not (app_window and _open_app_window(url)):
                webbrowser.open(url)
        return 0

    port = free_port(port)
    os.environ["EIS_PANEL_PORT"] = str(port)
    print(f"[{APP_NAME}] home={home} port={port}", flush=True)
    print(f"[{APP_NAME}] results={snaps} "
          f"({len(list(snaps.glob(SNAP_PREFIX + '*.json')))} 份快照)",
          flush=True)

    try:
        import server                                # panel/server.py
    except Exception as exc:                         # noqa: BLE001
        fatal(f"加载 panel/server.py 失败：{exc!r}")
        return 1

    if use_webview:
        # webview.start() 必须在主线程；服务丢到后台线程后等端口就绪。
        threading.Thread(target=server.main, daemon=True).start()
        deadline = time.time() + 30
        while time.time() < deadline and not _serving(port, 0.3):
            time.sleep(0.05)
        open_pywebview(f"http://127.0.0.1:{port}")
        return 0

    if want_browser:
        threading.Thread(target=open_when_ready, args=(port,),
                         kwargs={"app_window": app_window}, daemon=True).start()

    try:
        server.main()
    except Exception as exc:                         # noqa: BLE001
        import traceback
        fatal("面板服务异常退出：\n\n" + traceback.format_exc())
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        import traceback
        fatal("启动失败：\n\n" + traceback.format_exc())
        sys.exit(1)
