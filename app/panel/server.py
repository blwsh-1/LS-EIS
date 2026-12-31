# -*- coding: utf-8 -*-
"""批量 EIS 拟合面板（独立服务，端口 8766）。

启动：D:/dmdrt/env/Scripts/python.exe D:/bmdrt/panel/server.py
浏览器：http://127.0.0.1:8766

端点：
  GET  /                    面板
  GET  /api/health          握手：服务端 revision、能力位、数据/快照目录
  GET  /api/models          可选电路（含 V/NA 族级候选）
  POST /api/import          批量导入（base64 文件列表，复用 spectrum_io.parse）
  GET  /api/spectra         已导入谱列表
  POST /api/fit             批量拟合（后台线程，返回 job id；models 可填 V/NA）
  GET  /api/job?id=         进度
  POST /api/job/cancel {id} 取消 job：不再开始下一条谱，已完成的结果保留
                            （单条谱内部不可中断，state 置 cancelled）
  GET  /api/results         结果表（参数 + 门判据）
  GET  /api/candidates?id=  候选模型页：全池候选 + AICc/Δ + 可辨识性判定
  GET  /api/plot?kind=&ids=&data=&fit=&order=
                            出图：fit / compare / bode（数据点+拟合可选）
                                  candall（一条谱的全部候选叠一张图）
                                  drt（DRTtools 同款 Gaussian-RBF，λ 自动/手动）
                                  rpol（模型无关 Rpol）/ rct（采纳模型 Rct/R1）
                                  特征对比
  GET  /api/drtpeaks?ids=&drtlambda=&drtgrid=&drtlmode=&order=&drtL=
                            DRT 逐峰表：积分电阻/λ 敏感性/窗口边缘/内部峰
  GET  /api/drtpersist?ids=&nmc=&noise=&rel=&dex=&drtlmode=...
                            MC 峰持久性：噪声重采样下每个峰的再现率 +
                            τ 的 2.5–97.5% 区间 + 峰数分布 + 多出的峰数
                            （只读，不改结果；persistence 是条件概率，
                             必须连同 noise_model / noise_rel 一起解读）
  GET  /api/export?ids=&what=&fmt=&header=&fitall=&model=
                            导出：ids=all|a|b（| 分隔）；what=summary,params,
                            nyquist,bode,resid,drt,peaks,kk,rpol；fmt=xlsx|zip|csv；
                            header=1|0；fitall=1 连全部候选曲线一起导；
                            model=名字 只导该拟合线（不可采纳时默认改用 winner）
  GET  /api/session/list      列出 results/ 下的 JSON 会话快照
  GET  /api/trash             回收站条目元信息（谱名/点数/是否有结果/损坏标记）
  POST /api/session/save      保存快照到 results/（谱+结果，JSON）
  POST /api/session/load      从 results/ 或上传的 JSON 恢复快照
  POST /api/restore {id}      撤销上一次谱删除（谱和结果一起放回）
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import re
import shutil
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

import numpy as np
import matplotlib
matplotlib.use('Agg')
from matplotlib.lines import Line2D
from matplotlib.transforms import Bbox

PANEL = Path(__file__).resolve().parent
ROOT = PANEL.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(PANEL))

import spectrum_io
import figstyle as FS
plt = FS.plt        # 惰性 pyplot 代理（见 figstyle）：第一次真正画图才导入
from circuit_builder import build_circuit
from fit_engine import (fit_spectrum, MODEL_NAMES, MODEL_DESC, MODELS,
                        FAMILY_MODELS, FAMILY_LABELS, FAMILY_VISIBLE,
                        expand_models, adopt_note, mid_flank_note)

# 出图样式全部交给 figstyle：这里只留"用哪套主题"的默认值。
# 原来这行是 plt.rcParams.update(font.family='Microsoft YaHei', size=10, dpi=130)，
# 等于把一套样式钉死成全局常量，想换只能改代码。现在换成主题表，运行时可选。
FS.set_theme('screen')

_SERVER = None       # main() 里赋给 ThreadingHTTPServer，供关窗口时优雅停止
# 状态、锁与持久化已拆到 panel_state.py（P1-1 第 1 步，只搬不改）。
# 显式导入保持 server.* 命名空间与拆分前一致；导入 panel_state 时已执行 _load_state()。
from panel_state import (
    _HOME, WS, SNAP_DIR, SNAP_PREFIX, SNAP_RE,
    STATE, LOCK, TRASH_MAX,
    _STATE_FILE, _BAK_FILE, _STATE_SCHEMA,
    _backup_state_file, _save_state, _save_warn,
    _spec_hash, _spectrum_arrays_ok, _spec_stats, _snap_check_spectra,
    _normalize_diffusion_bmd, _rebase_bic_weighted,
    _slim_sig_list, _slim_plot_curves, _finite,
    _strip_plot_curves, _rebuild_plot_curves,
    _data_rev, _bump_data_rev,
)
# 结果元数据/候选/adopt/DRT 参数清洗等纯逻辑已拆到 panel_meta.py（P1-1 第 2 步）。
from panel_meta import (
    _canon_cond, _infer_cond_pot, _infer_current,
    _rpol_01hz, _rct_of, _drt_gauss_curve, _drt_sanitize,
    _result, _adopt_of, _ADOPT_MEMO, _ADOPT_MEMO_MAX,
    _adopt_memo_key, _adopt_of_memo,
    _CAND_META, _CAND_PARAM_RE, _n_free_params,
    _band_resid_rows, _cand_rows, _kk_analyze,
    _alarm, _derive_ranking,
    _effective_model, _picked_model, _fit_model,
)
# 出图与样式辅助（matplotlib）已拆到 panel_plot.py（P1-1 第 3 步）。
from panel_plot import (
    PLOT_LOCK, AUTO_MARKERS, AUTO_LS, FIGSIZE, KIND_FIG,
    _FIGSIZE_OVERRIDE, _alt_ls, _series_style, _resid_ylim, _legend,
    _mm_opt, _nice_upper, _nyquist_limit, _fig, _axes_rect,
    _legend_rect, _shrink_legend, _shrink_title, _finish,
    _model_z_on, _style_str, _style, _legend_label, _data_arrays,
    _z_pair, _plot_data, _make_plot, _default_opts, _source_rec, _draw,
)
# 上传解析与后台拟合任务已拆到 panel_fitjob.py（P1-1 第 4 步）。
from panel_fitjob import (
    CUSTOM_LOCK, SAFE, _round_sig, _safe_name,
    _parse_upload, _run_fit, _run_fit_inner,
)
#: 请求体上限。导入是 base64 后的 xlsx，单个 12 MB 的文件 base64 后约 16 MB；
#: 一次拖三个已到极限。64 MB 足够，超出在读之前就拒（T15）。
MAX_BODY = 64 * 1024 * 1024

# HTTP 端点处理函数与快照/回收站辅助已拆到 panel_routes.py（P1-1 第 4 步：路由表化）。
# 显式导入保持 server.* 可见名字；路由表只做 URL -> handler 映射。
from panel_routes import (
    set_server,
    _panel_page, _panel_asset,
    _api_health, _api_models, _api_spectra, _api_points, _api_trash,
    _api_session_list, _api_job, _api_results, _api_candidates, _api_kk,
    _api_plot, _api_drtpeaks, _api_drtpersist, _api_export,
    _api_shutdown, _api_import, _api_custom_check, _api_fit, _api_derive,
    _api_mask, _api_job_cancel, _api_set_points, _api_set_condition,
    _api_set_meta,
    _api_dedup, _api_remove, _api_restore, _api_clear,
    _api_session_save, _api_session_load,
    _snapshot_payload, _snap_name, _snap_dirs, _snap_rows,
    _prune_jobs, _trash_put, _restore_one,
    _server_rev, _code_mtime, _file_rev, _is_stale, _snap_name_ok,
    _SNAP_LOCK, MAX_JOBS, _JOB_LIVE, _BOOT_TS,
)

_GET_ROUTES = {
    '/': _panel_page,
    '/index.html': _panel_page,
    '/panel.css': _panel_asset,
    '/panel.js': _panel_asset,
    '/api/health': _api_health,
    '/api/models': _api_models,
    '/api/spectra': _api_spectra,
    '/api/points': _api_points,
    '/api/trash': _api_trash,
    '/api/session/list': _api_session_list,
    '/api/job': _api_job,
    '/api/results': _api_results,
    '/api/candidates': _api_candidates,
    '/api/kk': _api_kk,
    '/api/plot': _api_plot,
    '/api/drtpeaks': _api_drtpeaks,
    '/api/drtpersist': _api_drtpersist,
    '/api/export': _api_export,
}

_POST_ROUTES = {
    '/api/shutdown': _api_shutdown,
    '/api/import': _api_import,
    '/api/custom/check': _api_custom_check,
    '/api/fit': _api_fit,
    '/api/derive': _api_derive,
    '/api/mask': _api_mask,
    '/api/job/cancel': _api_job_cancel,
    '/api/set_points': _api_set_points,
    '/api/set_condition': _api_set_condition,
    '/api/set_meta': _api_set_meta,
    '/api/dedup': _api_dedup,
    '/api/remove': _api_remove,
    '/api/restore': _api_restore,
    '/api/clear': _api_clear,
    '/api/session/save': _api_session_save,
    '/api/session/load': _api_session_load,
}
# /api/shutdown 必须不读请求体就返回（原实现先于长度校验），单独早退。
_POST_EARLY = frozenset(('/api/shutdown',))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, data, ctype='application/json; charset=utf-8', code=200,
              extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200, extra=None):
        self._send(json.dumps(_finite(obj), ensure_ascii=False,
                              default=str).encode('utf-8'), code=code,
                   extra=extra)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        handler = _GET_ROUTES.get(u.path)
        if handler is None:
            return self._json({'error': '未知端点'}, 404)
        return handler(self, u, q, None)

    def do_POST(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        # 关掉面板窗口时前端发 sendBeacon 到这里，连带结束后台 Python 服务。
        # shutdown() 不能从 serve_forever 所在线程直接调，另起线程延迟执行。
        if u.path in _POST_EARLY:
            return _POST_ROUTES[u.path](self, u, q, None)
        # T15：先看长度再决定读不读。以前无条件 read(n)，30 MB 非法体也整包进内存
        # 才回 400；现在超限直接 413 并关连接，body 一个字节都不读。
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except (TypeError, ValueError):
            self.close_connection = True
            return self._json({'ok': False, 'error': 'Content-Length 不是整数'},
                              400, extra={'Connection': 'close'})
        if n < 0:
            self.close_connection = True
            return self._json({'ok': False, 'error': 'Content-Length 为负'},
                              400, extra={'Connection': 'close'})
        if n > MAX_BODY:
            self.close_connection = True
            return self._json(
                {'ok': False,
                 'error': f'请求体 {n / 1048576:.1f} MB 超过上限 '
                          f'{MAX_BODY // 1048576} MB；请分批导入'},
                413, extra={'Connection': 'close'})
        raw = self.rfile.read(n)
        handler = _POST_ROUTES.get(u.path)
        if handler is None:
            return self._json({'error': '未知端点'}, 404)
        return handler(self, u, q, raw)


def main():
    global _SERVER
    import os
    port = int(os.environ.get('EIS_PANEL_PORT', 8766))
    srv = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    _SERVER = srv
    set_server(srv)
    print(f'[panel] results={SNAP_DIR} ({len(list(SNAP_DIR.glob(SNAP_PREFIX + "*.json")))} 份快照) '
          f'state={_STATE_FILE}', flush=True)
    print(f'EIS 批量拟合面板：http://127.0.0.1:{port}', flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        _SERVER = None
        set_server(None)


if __name__ == '__main__':
    main()
