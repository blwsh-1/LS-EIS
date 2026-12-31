# -*- coding: utf-8 -*-
"""面板状态层：STATE/LOCK、工作区与快照路径、state.json 读写、旧数据迁移与启动恢复。

从 server.py 拆出的第一步（P1-1 第 1 步，只搬不改）：
- 外部仍通过 server.STATE / server.LOCK / server._save_state … 访问（server 显式导入）；
- 导入本模块末尾会执行一次 _load_state() 恢复上次会话（与拆分前 server.py 一致）；
- 本模块不得 import server（避免循环导入）。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path

import numpy as np

PANEL = Path(__file__).resolve().parent
ROOT = PANEL.parent
# P0（打包）：冻结后 __file__ 在只读的 _MEIPASS 里，可写数据必须落 launcher
# 注入的 BMDRT_FIT_HOME（便携=exe 同级 data\，安装=%LOCALAPPDATA%\bmdrt_fit）。
# 不设该变量（直接 python panel/server.py）→ WS/SNAP_DIR 与改动前逐位一致。
_HOME = os.environ.get('BMDRT_FIT_HOME')
WS = (Path(_HOME) / 'workspace') if _HOME else PANEL / 'workspace'
WS.mkdir(parents=True, exist_ok=True)
# 会话快照目录：launcher 用 BMDRT_FIT_RESULTS 指定（安装版 <安装目录>/app/results，
# 绿色版 <绿色版目录>/data/results）；没设时沿用旧口径（数据根 results/，
# 再没有就 ROOT/results）。目录不存在时自动建。
_SNAP_ENV = os.environ.get('BMDRT_FIT_RESULTS')
if _SNAP_ENV:
    SNAP_DIR = Path(_SNAP_ENV)
elif _HOME:
    SNAP_DIR = Path(_HOME) / 'results'
else:
    SNAP_DIR = ROOT / 'results'
SNAP_DIR.mkdir(parents=True, exist_ok=True)
SNAP_PREFIX = 'session_'
SNAP_RE = re.compile(r'^session_(\d{8}_\d{6})_(\d+)sp_(\d+)res(?:_(.+))?\.json$')
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(PANEL))

import spectrum_io
import panel_store

# 结果载荷（内容寻址）目录：workspace/results/<hash>.json（task 3）。
# state.json 只存索引；详见 panel_store。
panel_store.configure(WS / 'results')

STATE = {'spectra': {}, 'jobs': {}, 'results': {}, 'trash': {},
         # 被上限挤掉的历史条数：累计值，用来在界面上说清「不是全都能放回」
         'trash_dropped': 0,
         # 数据版本：任何会改 spectra/results 的写入递增（见 _bump_data_rev）。
         # 派生结果缓存（出图/DRT/KK）的键带它，版本变了旧缓存整体失效。
         'data_rev': 0}
# RLock：_save_state 内部要对 STATE 做快照（with LOCK），而 /api/session/load
# 是在已持锁的情况下调 _save_warn 的——普通 Lock 会自锁死（2026-12-12 修）。
LOCK = threading.RLock()
#: 保存串行锁（task 3）：blob 写入 → state.json 替换 → 回收未引用 blob 必须
#: 原子成串，否则并发保存时后一次刚写的 blob 可能被前一次的回收删掉。
#: 只包住「快照拷贝之后」的段落，且在其内部不再取 LOCK，避免与调用方
#: 持 LOCK 再调 _save_warn 的路径形成锁序反转。
_SAVE_LOCK = threading.Lock()
#: 回收站上限。界面文案必须与它一致：超过就先丢最老的（T11）。
TRASH_MAX = 50

# --------------------------------------------------------------------------
# 持久化：谱与结果落盘 workspace/state.json，重启面板不再丢。
# 此前重启要重新导入 xlsx 并重跑拟合；jobs/plots 是过程态，不落盘。
# --------------------------------------------------------------------------
_STATE_FILE = WS / 'state.json'
# 上一版状态留档：每次成功保存前复制一份，state.json 万一损坏可回退。
_BAK_FILE = WS / 'state.prev.json'
# 状态文件格式版本：旧文件没有这个字段按 1 处理；后续结构迁移可据此分支。
# 3：落盘去掉派生绘图曲线 zfits_plot（加载时按模型参数/插值重建）。
# 4（task 3）：结果载荷移出 state.json，按内容哈希存到 workspace/results/
#   <hash>.json；state.json 的 results 只保留索引 {id, _ref, name, chosen,
#   state, stale}。schema<=3 的旧档仍按内联完整结果读入（向后兼容）。
_STATE_SCHEMA = 4


def _backup_state_file():
    """保存前保留上一版 state.json 到 state.prev.json（只留最近一版）。
    失败只记日志，不阻塞本次保存。"""
    try:
        if _STATE_FILE.exists():
            shutil.copy2(_STATE_FILE, _BAK_FILE)
    except OSError as e:
        print(f'[state] 备份上一版失败：{type(e).__name__}: {e}', flush=True)


def _refs_in_state_file(path):
    """读一个 state 文件里所有结果索引的 _ref（回收 blob 时保留上一版引用）。
    旧格式内联结果没有 _ref，返回空集；文件缺失/损坏时同样返回空集。"""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except Exception:
        return set()
    out = set()
    rs = data.get('results') if isinstance(data, dict) else None
    if isinstance(rs, dict):
        for v in rs.values():
            if isinstance(v, dict) and isinstance(v.get('_ref'), str):
                out.add(v['_ref'])
    return out


def _result_index_row(sid, rec, ref):
    """state.json 里的结果索引摘要（完整载荷在 blob 里，按 _ref 取）。"""
    return {'_ref': ref, 'id': rec.get('id', sid),
            'name': rec.get('name'), 'chosen': rec.get('chosen'),
            'state': rec.get('state'), 'stale': rec.get('stale')}


def _save_state():
    """落盘会话状态；T08：返回 (ok, err)，调用方必须把失败透出给前端，
    不能内存改了就当成功。原子替换保证失败时旧档完整。

    task 3（schema 4）：先快照拷贝（持 LOCK），再在 _SAVE_LOCK 内把每条结果
    载荷按内容哈希写入 workspace/results/<hash>.json，state.json 只写索引
    （_ref + 摘要）。内容没变的结果哈希不变、不重复写盘，state.json 从
    数百 KB–MB 级缩到索引量级；随后回收不再被当前/上一版引用的 blob。
    """
    tmp_ref = None
    try:
        # 2026-12-12：先在锁内做浅拷贝再序列化。json.dumps 会遍历字典，而本函数
        # 在作业线程（_save_warn）与 HTTP 线程里都会调，另一边可能正增删谱/结果
        # → RuntimeError: dictionary changed size during iteration，被 except 吞成
        # 「状态持久化失败（重启后会丢）」：用户看到假告警，而这次改动确实没落盘。
        # 浅拷贝足够：所有写操作都是整体替换 dict 的条目，不在原 dict 上原地改。
        with LOCK:
            spectra = dict(STATE['spectra'])
            results = dict(STATE['results'])
            trash = dict(STATE.get('trash') or {})
            trash_dropped = int(STATE.get('trash_dropped') or 0)
        with _SAVE_LOCK:
            payloads = _strip_plot_curves(results)
            index = {}
            for sid, rec in payloads.items():
                if not isinstance(rec, dict):
                    continue
                # 载荷单独做一次 _finite：blob 用 allow_nan=False 的规范化
                # JSON 落盘，NaN/Inf 必须在这里就转成 None，否则整次保存失败。
                h = panel_store.put(_finite(rec))
                index[sid] = _result_index_row(sid, rec, h)
            data = {'schema': _STATE_SCHEMA,
                    'spectra': spectra,
                    'results': index,
                    'trash': trash,
                    'trash_dropped': trash_dropped}
            tmp = _STATE_FILE.with_name(f'state.{uuid.uuid4().hex[:8]}.tmp')
            tmp_ref = tmp
            tmp.write_text(json.dumps(_finite(data), ensure_ascii=False),
                           encoding='utf-8')
            _backup_state_file()
            # Windows 上 replace 目标被别的句柄占用（并发保存/杀软扫描）会失败，
            # 短暂重试几次即可；失败也不影响旧档（原子替换）。
            last = None
            for i in range(5):
                try:
                    os.replace(tmp, _STATE_FILE)
                    tmp_ref = None
                    last = None
                    break
                except OSError as e:
                    last = e
                    time.sleep(0.05 * (i + 1))
            if last is not None:
                raise last
            # 回收：保留当前 state 与上一版 state.prev.json 引用的 blob，
            # 回退到备份时结果仍可读回。回收失败不影响保存成功。
            try:
                keep = {row['_ref'] for row in index.values() if row.get('_ref')}
                keep |= _refs_in_state_file(_BAK_FILE)
                panel_store.gc(keep)
            except Exception as e:
                print(f'[state] 结果载荷回收失败（不影响本次保存）：'
                      f'{type(e).__name__}: {e}', flush=True)
            return True, None
    except Exception as e:                # pragma: no cover
        print(f'[state] 保存失败：{type(e).__name__}: {e}', flush=True)
        if tmp_ref is not None:
            try:
                tmp_ref.unlink()
            except OSError:
                pass
        return False, f'{type(e).__name__}: {e}'


def _data_rev():
    """当前数据版本号（只读；缓存键用）。"""
    return int(STATE.get('data_rev') or 0)


def _bump_data_rev():
    """状态里的谱/结果发生任何变化后调用：版本 +1 并清空派生结果缓存。

    调用点：_save_warn()（所有会持久化的写操作都经过它）以及拟合线程每落
    一条结果时（不等整批作业结束，界面能立刻看到新结果对应的图/DRT）。
    只增内存版本号，不写进 state.json（_save_state 是显式字段集合）。
    """
    with LOCK:
        STATE['data_rev'] = int(STATE.get('data_rev') or 0) + 1
    try:
        from panel_cache import clear_all
        clear_all()
    except Exception:
        pass


def _save_warn():
    """调用 _save_state 并把失败转成响应字段（T08）：内存改了但没落盘，
    必须让前端知道——否则用户以为重启后还在，实际会丢。"""
    _bump_data_rev()
    ok, err = _save_state()
    return None if ok else err


def _spec_hash(f, zre, zim):
    """谱数据指纹：按 f 升序规范化后，三列 float64 连续字节取 MD5 前 16 位。

    导入、坏点派生、手改点表、快照校验、启动恢复统一走这一处：
    data_hash 只由最终三列数值决定（与文件/表的行序无关），同一份数据从
    不同入口、不同升降频顺序进来都必须得到同一个指纹。
    此前三个口径——导调用 float64 字节、/api/derive 用 json.dumps、手改谱
    直接写 None——互相认不出是同一份数据：
    - 手改谱 data_hash=None → 导入去重/去重按钮永远漏掉它；
    - 快照 merge 时 None == None 被当成「内容相同」直接静默覆盖；
    - derive 出来的谱与同数据的导入谱指纹不同，无法合并；
    - 降频导出文件（导入保持降序）与同数据手改保存（升序）指纹仍不同：
      因为 hash 吃行序，表里一个数没改、点一下「应用」指纹就变了。
    """
    f = np.asarray(f, dtype=np.float64).ravel()
    zre = np.asarray(zre, dtype=np.float64).ravel()
    zim = np.asarray(zim, dtype=np.float64).ravel()
    if f.size and f.size == zre.size == zim.size:
        o = np.argsort(f, kind='stable')
        f, zre, zim = f[o], zre[o], zim[o]
    return hashlib.md5(
        np.ascontiguousarray(f).tobytes()
        + np.ascontiguousarray(zre).tobytes()
        + np.ascontiguousarray(zim).tobytes()
    ).hexdigest()[:16]


def _spectrum_arrays_ok(rec):
    """恢复/清理回收站条目时的最小形状检查：f/zre/zim 是等长列表且 ≥4 点
    （与导入/快照/拟合下限同口径）。"""
    if not isinstance(rec, dict):
        return False
    f, zre, zim = rec.get('f'), rec.get('zre'), rec.get('zim')
    return (isinstance(f, list) and isinstance(zre, list)
            and isinstance(zim, list)
            and len(f) == len(zre) == len(zim) and len(f) >= 4)


def _spec_stats(rec):
    """按 rec 当前 f/zre/zim 重算派生元数据与 data_hash（原地改并返回）。

    点表被改写 / 剔除坏点 / 合并重复频点后，n、fmin/fmax、zmin/zmax、
    im_pos_frac、data_hash 必须跟最终三列数据同步，否则界面显示的点数
    和范围还是旧谱的。所有写三列数据的入口最后都调用这里。
    """
    f = np.asarray(rec.get('f') or [], dtype=np.float64)
    zre = np.asarray(rec.get('zre') or [], dtype=np.float64)
    zim = np.asarray(rec.get('zim') or [], dtype=np.float64)
    z = zre + 1j * zim
    rec.update(
        n=int(f.size),
        fmin=float(f.min()) if f.size else None,
        fmax=float(f.max()) if f.size else None,
        zmin=float(np.abs(z).min()) if f.size else None,
        zmax=float(np.abs(z).max()) if f.size else None,
        im_pos_frac=(round(float((zim > 0).mean()), 4) if f.size else 0.0),
        data_hash=_spec_hash(f, zre, zim),
    )
    # task 7：所有写谱数据的入口都经过这里，顺手把结构化实验条件 meta /
    # meta_src 补齐（旧记录在后加载时也由此获得默认结构，幂等）。
    _ensure_spec_meta(rec)
    return rec


# ---------------------------------------------------------------------------
# 结构化实验条件（task 7）：把「备注里的实验信息」升级成可机读字段，
# 供多谱联合分析分组、筛选和防止把电极老化/加料顺序混进参数趋势。
#
#   meta     ：用户填写/待填的实验条件字段，缺省值为 None（不是空串）。
#   meta_src ：每个字段的来源标记，同时覆盖谱记录上已有的推断字段：
#                inferred = 从文件名/导入规则推断（如 potential_V）
#                user     = 用户显式设置
#                missing  = 没有值
#   频率窗口/点数（fmin/fmax/n）、data_hash 是测量数据的直接统计，不重复存；
#   电位/电流/条件名仍在 rec 顶层（potential_V / current_mA / condition），
#   meta_src 里同时记录它们的来源。
# ---------------------------------------------------------------------------
SPEC_META_FIELDS = ('electrode', 'batch', 'electrolyte', 'temperature_C',
                    'pH', 'reactant', 'reactant_conc', 'test_order',
                    'tested_at')
#: 数值型实验条件字段：写入时转 float（其余字段为 ≤80 字符字符串）
SPEC_META_NUMERIC = ('temperature_C', 'pH', 'reactant_conc')
#: 推断字段 + meta 字段（meta_src 的完整键集）
SPEC_SRC_FIELDS = ('condition', 'potential_V', 'current_mA') + SPEC_META_FIELDS
_META_SRC_VALUES = ('inferred', 'user', 'missing')


def _ensure_spec_meta(rec):
    """补齐 rec 的 meta / meta_src（task 7）。幂等；不改已有值/来源。"""
    m = rec.get('meta')
    m = m if isinstance(m, dict) else {}
    m2 = {}
    for k in SPEC_META_FIELDS:
        v = m.get(k)
        if v is None or (isinstance(v, str) and not v.strip()):
            v = None
        m2[k] = v
    src = rec.get('meta_src')
    src = src if isinstance(src, dict) else {}
    src2 = {}
    for k in SPEC_SRC_FIELDS:
        if k in m2:
            v = m2.get(k)
        else:
            v = rec.get(k)
        if v is None or (isinstance(v, str) and not v.strip()):
            src2[k] = 'missing'
            if k in m2:
                m2[k] = None
            continue
        sv = src.get(k)
        if sv not in _META_SRC_VALUES or sv == 'missing':
            # 旧记录没有来源标记：有值即视为推断/既有内容，不冒充用户填写
            sv = 'inferred' if k in SPEC_SRC_FIELDS[:3] else 'user'
        src2[k] = sv
    rec['meta'] = m2
    rec['meta_src'] = src2
    return rec


def _snap_check_spectra(sp):
    """T09：快照谱图结构校验。逐条查：f/zre/zim 是等长数组、≥4 点、
    全有限、f>0、mask 下标合法。返回 (clean, errors)，errors 非空时
    调用方必须整体拒绝——replace 是破坏性操作，坏数据绝不能先清状态
    再灌进来。面板自己导出的快照恒通过。"""
    clean, errs = {}, []

    def _fin(x):
        """有限实数？超大整数（JSON 可解析出 10**400）math.isfinite 会
        OverflowError，这里按非法值处理，别让快照校验把连接炸掉。"""
        if not isinstance(x, (int, float)) or isinstance(x, bool):
            return False
        try:
            return math.isfinite(x)
        except (OverflowError, ValueError):
            return False

    for k, v in sp.items():
        if not isinstance(k, str) or not k or len(k) > 80:
            errs.append(f'谱 ID 非法：{str(k)[:30]!r}')
            continue
        if not isinstance(v, dict):
            errs.append(f'{k}: 不是对象')
            continue
        f, zre, zim = v.get('f'), v.get('zre'), v.get('zim')
        if not all(isinstance(a, list) for a in (f, zre, zim)):
            errs.append(f'{k}: f/zre/zim 必须都是数组')
            continue
        if not (len(f) == len(zre) == len(zim)):
            errs.append(f'{k}: 数组长度不一致（f={len(f)} zre={len(zre)} '
                        f'zim={len(zim)}）')
            continue
        if len(f) < 4:
            errs.append(f'{k}: 频点不足 4 个')
            continue
        bad = False
        for x in f:
            if not _fin(x) or x <= 0:
                bad = True
                break
        if bad:
            errs.append(f'{k}: 频率含非数值/非有限/≤0')
            continue
        for arr in (zre, zim):
            if any(not _fin(x) for x in arr):
                errs.append(f'{k}: 阻抗含非数值或非有限值')
                bad = True
                break
        if bad:
            continue
        # T13：旧快照可能带着重复频率点（面板以前不去重）。这里合并掉，
        # 并把 mask 下标按 index_map 重映射——先合并再校验 mask，否则长度对不上。
        f2, zre2, zim2, dup = spectrum_io.merge_duplicate_freq(f, zre, zim)
        if dup['dup_groups']:
            if len(f2) < 4:
                errs.append(f'{k}: 合并 {dup["merged_points"]} 个重复频率点后'
                            f'只剩 {len(f2)} 点（至少 4 个）')
                continue
            v = dict(v)
            v['f'] = [float(x) for x in f2]
            v['zre'] = [float(x) for x in zre2]
            v['zim'] = [float(x) for x in zim2]
            m0 = v.get('mask')
            if isinstance(m0, list) and all(
                    isinstance(i, int) and not isinstance(i, bool)
                    and 0 <= i < len(f) for i in m0):
                v['mask'] = sorted({int(dup['index_map'][i]) for i in m0})
            v['notes'] = list(v.get('notes') or []) + [
                f"载入快照时合并重复频率点 {dup['dup_groups']} 组"
                f"（{dup['merged_points']} 点），与 bm_real 同口径取平均"]
            f = v['f']
        m = v.get('mask')
        if m is not None and (not isinstance(m, list)
                              or any(not isinstance(i, int) or isinstance(i, bool)
                                     or i < 0 or i >= len(f) for i in m)):
            errs.append(f'{k}: mask 下标非法')
            continue
        clean[k] = _spec_stats(dict(v))
    return clean, errs


def _normalize_diffusion_bmd(results: dict) -> int:
    """旧数据兼容：2026-12 前快照的 params.diffusion_bmd 用内核旧名 "Ws"
    表示半无限（与拓扑层 Ws=透射撞名）。载入时统一改写成 "Winf"，只动内存
    不改写已存文件。返回改写的候选条数。params.diffusion 是面板口径，不动。"""
    n = 0
    for rec in results.values():
        for fit in (rec.get('fits') or []):
            p = fit.get('params') if isinstance(fit, dict) else None
            if isinstance(p, dict) and p.get('diffusion_bmd') == 'Ws':
                p['diffusion_bmd'] = 'Winf'
                n += 1
    return n


def _rebase_bic_weighted(results: dict) -> int:
    """旧数据兼容：把落盘的 LS 口径 BIC 改算成**加权** RSS 口径。

    2026-12 之前的 `fit_one` 用 `bic = n·ln(2·cost/n) + k·ln n`，其中
    `2·cost = Σ|Zm−Z|²/|Z|²` 已经是加权 RSS，但公式只在 |Z|≡1 时才等于
    「加权 RSS 的标准 BIC」。真实谱 |Z| 跨 10¹–10³ Ω，两种写法相差
        Δ = n·ln(mean|Z|²)
    对同一条谱的所有候选是**同一个平移**，因此不改变谁赢，却让 BIC 列与
    Rwp_w 列（`Σ|e/|Z||/Σ|1|`，权重项恰好就是加权 RSS）对不上账。

    修复版在 `fit_one` 里已直接按加权口径算；这里只处理**已存在的旧结果**。
    scale 从落盘的两个量反推（两者同源同一个加权残差）：
        rmse   = √(RSS/N̄) / √(mean|Z|²)      （无量纲，已归一）
        rwp_w% = √(RSS_w/N̄) · 100
    故 RSS_w/RSS = (rwp_w/100/rmse)²，新旧差 Δ = n·ln(RSS_w/RSS)
       Δ = 2n·ln(rwp_w / (100·rmse))
    n 取该谱实际点数×2。只动内存，不回写文件。返回改写的候选条数。
    """
    n = 0
    for rec in results.values():
        N = len(rec.get('f') or [])
        nn = 2 * N
        if not nn or not isinstance(rec.get('fits'), list):
            continue
        for fit in rec['fits']:
            if not isinstance(fit, dict):
                continue
            b, rm, rw = fit.get('bic'), fit.get('rmse'), fit.get('rwp_w')
            # BIC 通常是负数（n·ln(RSS/n)，RSS≪n），只有 rmse/rwp_w 必须 >0。
            if not all(isinstance(x, (int, float)) and np.isfinite(x)
                       for x in (b, rm, rw)):
                continue
            if not (rm > 0 and rw > 0):
                continue
            if fit.get('_bic_w_fixed'):
                continue
            delta = 2.0 * nn * math.log(rw / (100.0 * rm))
            fit['bic'] = float(b) + delta
            fit['_bic_w_fixed'] = True
            n += 1
    return n


def _slim_sig_list(vals, sig=6):
    """把一维数值序列降到 sig 位有效数字，返回 list。

    只用于派生绘图数据（zfits_plot / fplot）：1200 点 × 全候选 × 双列如果按
    float 全精度（17 位）落盘，单条结果就有 0.5–1.6 MB，state.json 很快胀到
    数 MB，每次改动保存都要几百 ms。6 位有效数字对画图、导出都无感。
    非一维/非数值时原样返回。
    """
    try:
        a = np.asarray(vals, float)
    except (TypeError, ValueError):
        return list(vals) if isinstance(vals, (list, tuple)) else vals
    if a.ndim != 1 or a.size == 0 or not np.all(np.isfinite(a)):
        # 含 null/NaN/inf 或非一维：原样返回，避免把 None 悄悄变成 NaN
        return list(vals) if isinstance(vals, (list, tuple)) else a.tolist()
    out = a.copy()
    nz = a != 0
    if nz.any():
        with np.errstate(over='ignore', invalid='ignore'):
            e = np.floor(np.log10(np.abs(a[nz])))
            scale = 10.0 ** (sig - 1 - e)
            vals_nz = np.round(a[nz] * scale) / scale
        if not np.all(np.isfinite(vals_nz)):
            return a.tolist()
        out[nz] = vals_nz
    return out.tolist()


def _slim_plot_curves(results):
    """旧 state 里的 zfits_plot / fplot 全精度曲线降到 6 位有效数字。
    只在内存里改，伴随下一次保存落盘（与旧字段迁移同惯例）。返回改动条数。"""
    n = 0
    if not isinstance(results, dict):
        return 0
    for rec in results.values():
        if not isinstance(rec, dict):
            continue
        zp = rec.get('zfits_plot')
        if isinstance(zp, dict):
            for m, pair in list(zp.items()):
                if not (isinstance(pair, (list, tuple)) and len(pair) == 2):
                    continue
                a = _slim_sig_list(pair[0])
                b = _slim_sig_list(pair[1])
                if a != pair[0] or b != pair[1]:
                    zp[m] = [a, b]
                    n += 1
        fp = rec.get('fplot')
        if isinstance(fp, list) and fp:
            fp2 = _slim_sig_list(fp)
            if fp2 != fp:
                rec['fplot'] = fp2
                n += 1
    return n


def _strip_plot_curves(results):
    """写盘/存档前去掉派生绘图曲线 zfits_plot（state 与会话快照共用）。

    只去掉结果条目顶层的 zfits_plot，其它字段（fits 参数、zfits、fplot 等）
    原样保留；返回新 dict 与新结果对象，不修改 STATE 里的原对象。
    重启/载入时由 _rebuild_plot_curves 重算回内存，接口行为不变。
    """
    if not isinstance(results, dict):
        return results
    out = {}
    for k, rec in results.items():
        if isinstance(rec, dict) and 'zfits_plot' in rec:
            r2 = dict(rec)
            r2.pop('zfits_plot', None)
            out[k] = r2
        else:
            out[k] = rec
    return out


def _rebuild_plot_curves(results):
    """把落盘省掉的 zfits_plot 在内存里重建（配合 _strip_plot_curves）。

    返回重建曲线的模型条数。优先级：
      1. 模型在 MODELS 里、fits 里有完整参数、不是 n/a 族 → 在 fplot 上按
         模型函数重算（与 panel_fitjob 生成曲线的公式一致）；
      2. 否则（贝叶斯/自定义/参数缺失/n/a 族缺 L）→ 用 zfits 在 log f 上插值；
      3. 都不行就跳过：绘图/导出已有逐点 zfits 回落，不会崩。
    结果自带 zfits_plot（旧 state/旧快照）时不动它；稍后 _slim_plot_curves
    负责把它降到 6 位有效数字。
    """
    n = 0
    if not isinstance(results, dict):
        return 0
    try:
        import fit_engine as _fe
        models = _fe.MODELS
    except Exception:
        models = {}
    for rec in results.values():
        if not isinstance(rec, dict):
            continue
        zp = rec.get('zfits_plot')
        if isinstance(zp, dict) and zp:
            continue
        try:
            fp = np.asarray(rec.get('fplot') or [], float).ravel()
        except (TypeError, ValueError):
            fp = np.array([])
        try:
            ff = np.asarray(rec.get('f') or [], float).ravel()
        except (TypeError, ValueError):
            ff = np.array([])
        rows = {}
        for r in (rec.get('fits') or []):
            if isinstance(r, dict) and r.get('model'):
                rows.setdefault(r.get('model'), r)
        zfits = rec.get('zfits') if isinstance(rec.get('zfits'), dict) else {}
        names = []
        for m in list(zfits.keys()) + list(rows.keys()):
            if isinstance(m, str) and m not in names:
                names.append(m)
        rebuilt = {}
        for m in names:
            pair = None
            _na = m.startswith(('T15_', 'T16_', 'T17_', 'T18_'))
            md = models.get(m) if isinstance(models, dict) else None
            row = rows.get(m)
            pn = (md or {}).get('param_names') or []
            if (not _na and md is not None and row and row.get('params')
                    and pn and fp.size):
                try:
                    pv = np.array([row['params'][k] for k in pn], float)
                    zm = np.asarray(md['z'](2 * np.pi * fp, pv),
                                    dtype=complex).ravel()
                    if zm.size == fp.size and np.all(np.isfinite(zm)):
                        pair = [_slim_sig_list(zm.real),
                                _slim_sig_list(zm.imag)]
                except Exception:
                    pair = None
            if pair is None and fp.size and ff.size:
                z = zfits.get(m)
                if isinstance(z, (list, tuple)) and len(z) == 2:
                    try:
                        zr = np.asarray(z[0], float).ravel()
                        zi = np.asarray(z[1], float).ravel()
                    except (TypeError, ValueError):
                        zr = zi = np.array([])
                    if (zr.size == zi.size == ff.size
                            and np.all(np.isfinite(zr))
                            and np.all(np.isfinite(zi))
                            and np.all(ff > 0) and np.all(fp > 0)):
                        o = np.argsort(ff)
                        lf = np.log10(ff[o])
                        if lf[-1] > lf[0]:
                            lg = np.log10(fp)
                            pair = [_slim_sig_list(np.interp(lg, lf, zr[o])),
                                    _slim_sig_list(np.interp(lg, lf, zi[o]))]
            if pair is not None:
                rebuilt[m] = pair
                n += 1
        if rebuilt:
            rec['zfits_plot'] = rebuilt
    return n


def _finite(o):
    """出 JSON 前把 inf / nan 换成 None。

    `json.dumps` 默认把 inf 写成字面量 `Infinity`，而**浏览器的 `JSON.parse`
    会直接拒绝整个响应**。表现是「拟合跑完了，但结果表还是空、图也不画」，
    而且前端连错误都显示不出来——parse 在 .then 之前就抛了。
    实测某条 OER 谱上 K3/K4 不收敛，`rmse` 成 inf，整页就哑了。

    转 None 之后前端按 '—' 显示，其余字段照常。
    """
    if isinstance(o, bool) or o is None or isinstance(o, str):
        return o
    if isinstance(o, float):
        return o if np.isfinite(o) else None
    if isinstance(o, (int, np.integer)):
        return int(o)
    if isinstance(o, np.floating):
        v = float(o)
        return v if np.isfinite(v) else None
    if isinstance(o, np.ndarray):
        return [_finite(v) for v in o.tolist()]
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [_finite(v) for v in o]
    return o


def _load_state():
    """启动时恢复上次会话。坏文件保留另存（不静默覆盖），并尝试上一版备份。"""
    if not _STATE_FILE.exists():
        return
    try:
        data = json.loads(_STATE_FILE.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise ValueError('状态文件顶层不是 JSON 对象')
    except Exception as e:
        # 坏档不能静默忽略：空启动后下一次保存会把坏档整个覆盖，数据就没了。
        stamp = time.strftime('%Y%m%d_%H%M%S')
        bad = _STATE_FILE.with_name(f'state.corrupt-{stamp}.json')
        try:
            os.replace(_STATE_FILE, bad)
            print(f'[state] 状态文件损坏（{type(e).__name__}: {e}），'
                  f'已另存为 {bad.name}', flush=True)
        except OSError as e2:
            print(f'[state] 状态文件损坏（{type(e).__name__}: {e}），'
                  f'另存失败：{type(e2).__name__}: {e2}', flush=True)
        if not _BAK_FILE.exists():
            return
        try:
            data = json.loads(_BAK_FILE.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                raise ValueError('备份顶层不是 JSON 对象')
            print(f'[state] 已回退到上一版备份 {_BAK_FILE.name}', flush=True)
        except Exception as e3:
            print(f'[state] 上一版备份也不可用：{type(e3).__name__}: {e3}',
                  flush=True)
            return
    try:
        sp = data.get('spectra') or {}
        # T13：旧 state.json 可能是去重前写入的。恢复时合并一次并写进 notes，
        # 保证"拟合输入里没有重复点"对所有入口都成立。
        for _k, _v in list(sp.items()):
            if not isinstance(_v, dict):
                continue
            try:
                _f2, _r2, _i2, _d = spectrum_io.merge_duplicate_freq(
                    _v.get('f') or [], _v.get('zre') or [], _v.get('zim') or [])
            except Exception:
                continue
            _v = dict(_v)
            if _d['dup_groups']:
                _v['f'] = [float(x) for x in _f2]
                _v['zre'] = [float(x) for x in _r2]
                _v['zim'] = [float(x) for x in _i2]
                # 合并会改点数，旧 mask 下标必须按 index_map 重映射，
                # 与快照校验 _snap_check_spectra 同一口径（第五轮补）。
                _m0 = _v.get('mask')
                if isinstance(_m0, list) and all(
                        isinstance(i, int) and not isinstance(i, bool)
                        and 0 <= i < _d['n_in'] for i in _m0):
                    _v['mask'] = sorted({int(_d['index_map'][i]) for i in _m0})
                _v['notes'] = list(_v.get('notes') or []) + [
                    f"启动恢复时合并重复频率点 {_d['dup_groups']} 组"
                    f"（{_d['merged_points']} 点），与 bm_real 同口径取平均"]
            # 旧 state 可能缺 data_hash 或统计字段：按最终数据统一补齐/重算，
            # 否则去重、导入查重、快照 merge 冲突判定都认不出这条谱。
            try:
                _spec_stats(_v)
            except Exception:
                pass
            sp[_k] = _v
        with LOCK:
            STATE['spectra'].update(sp)
            raw_rs = data.get('results') or {}
            # task 3：schema 4 的 results 是索引（{_ref,...}），完整载荷在
            # workspace/results/<hash>.json；schema<=3 的旧档是内联完整结果。
            # 两种都在这里解析成「sid → 完整结果」再走后面的迁移。
            rs_nd = {}
            _n_ref = _n_miss = 0
            for _sid, _ent in (raw_rs.items() if isinstance(raw_rs, dict) else ()):
                if not isinstance(_ent, dict):
                    continue
                if '_ref' in _ent and 'fits' not in _ent:
                    _obj = panel_store.get(_ent.get('_ref'))
                    if isinstance(_obj, dict):
                        _obj = dict(_obj)
                        _obj.setdefault('id', _sid)
                        rs_nd[_sid] = _obj
                        _n_ref += 1
                    else:
                        _n_miss += 1
                        print(f'[state] 结果载荷缺失/校验失败：{_sid} '
                              f'(_ref={str(_ent.get("_ref"))[:12]}…)',
                              flush=True)
                else:
                    rs_nd[_sid] = _ent
            if _n_ref or _n_miss:
                print(f'[state] 结果载荷按索引读回：{_n_ref} 条'
                      + (f'，缺失 {_n_miss} 条' if _n_miss else ''),
                      flush=True)
            _n = _normalize_diffusion_bmd(rs_nd)
            if _n:
                print(f'[state] 旧扩散名归一化：{_n} 个候选 diffusion_bmd Ws→Winf',
                      flush=True)
            STATE['results'].update(rs_nd)
            _bw = _rebase_bic_weighted(rs_nd)
            if _bw:
                print(f'[state] 旧结果 BIC 改算为加权重标口径：{_bw} 个候选',
                      flush=True)
            _ns = _slim_plot_curves(rs_nd)
            if _ns:
                print(f'[state] 绘图曲线精度归一（6 位有效数字）：{_ns} 条，'
                      f'下次保存生效', flush=True)
            _nb = _rebuild_plot_curves(rs_nd)
            if _nb:
                print(f'[state] 已按模型参数重建绘图曲线：{_nb} 条',
                      flush=True)
            # 回收站同样做形状校验：旧 state.json 可能混进非对象条目或
            # 缺 spectrum 的脏条目，直接灌进 STATE 会在恢复时把 None 写进
            # spectra（后续遍历 .get 直接崩）；坏条目计入丢弃数。
            _tr = data.get('trash') or {}
            _td = int(data.get('trash_dropped') or 0)
            if isinstance(_tr, dict):
                for _tk, _ti in _tr.items():
                    if (isinstance(_tk, str) and _tk and isinstance(_ti, dict)
                            and _spectrum_arrays_ok(_ti.get('spectrum'))):
                        _ts = dict(_ti)
                        _ts['spectrum'] = dict(_ti['spectrum'])
                        try:
                            _spec_stats(_ts['spectrum'])
                        except Exception:
                            pass
                        STATE['trash'][_tk] = _ts
                    else:
                        _td += 1
            while len(STATE['trash']) > TRASH_MAX:
                STATE['trash'].pop(next(iter(STATE['trash'])))
                _td += 1
            STATE['trash_dropped'] = _td
            print(f'[state] 已恢复 {len(STATE["spectra"])} 条谱、'
                  f'{len(STATE["results"])} 条结果、'
                  f'{len(STATE["trash"])} 条回收站', flush=True)
    except Exception as e:                # pragma: no cover
        print(f'[state] 恢复失败：{type(e).__name__}: {e}', flush=True)


_load_state()
