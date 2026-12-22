// 前端交互回归（Edge headless + CDP）。需 node（内置 WebSocket）与 Edge。
// 缺 data/workspace/state.json 或发现不了 Edge 时打印 SKIP 并正常退出。
// 不碰真实 data/：把 state.json 拷到临时 BMDRT_FIT_HOME 后起一个随机端口服务。
const { spawn } = require('child_process');
const http = require('http');
const fs = require('fs');
const os = require('os');
const net = require('net');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const PY = path.join(ROOT, 'runtime', 'python.exe');
const STATE_SRC = path.join(ROOT, 'data', 'workspace', 'state.json');
const EDGE = [
  process.env.EDGE_PATH,
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
].filter(Boolean).find(p => fs.existsSync(p));

const sleep = ms => new Promise(r => setTimeout(r, ms));
const httpGet = url => new Promise((res, rej) => {
  http.get(url, r => {
    let b = '';
    r.on('data', d => b += d);
    r.on('end', () => res({ status: r.statusCode, body: b }));
  }).on('error', rej);
});
const freePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.on('error', rej);
  s.listen(0, '127.0.0.1', () => {
    const p = s.address().port;
    s.close(() => res(p));
  });
});
async function waitFor(fn, timeout = 20000, step = 200) {
  const t = Date.now();
  while (Date.now() - t < timeout) {
    try {
      const v = await fn();
      if (v) return v;
    } catch (e) {}
    await sleep(step);
  }
  throw new Error('timeout');
}

(async () => {
  if (!fs.existsSync(STATE_SRC)) { console.log('SKIP: 无 data/workspace/state.json'); return; }
  if (!EDGE) { console.log('SKIP: 未找到 Edge（可设环境变量 EDGE_PATH）'); return; }
  if (!fs.existsSync(PY)) { console.log('SKIP: 未找到 runtime/python.exe'); return; }

  const PORT = await freePort();
  const CDP = await freePort();
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'eis_ui_e2e_'));
  fs.mkdirSync(path.join(tmp, 'workspace'), { recursive: true });
  fs.copyFileSync(STATE_SRC, path.join(tmp, 'workspace', 'state.json'));
  const edgeUser = fs.mkdtempSync(path.join(os.tmpdir(), 'eis_edge_e2e_'));
  let srv = null, edge = null;
  const cleanup = () => {
    try { if (edge) edge.kill(); } catch (e) {}
    try { if (srv) srv.kill(); } catch (e) {}
    try { fs.rmSync(edgeUser, { recursive: true, force: true }); } catch (e) {}
    try { fs.rmSync(tmp, { recursive: true, force: true }); } catch (e) {}
  };

  try {
    const env = Object.assign({}, process.env, {
      EIS_PANEL_PORT: String(PORT),
      BMDRT_FIT_HOME: tmp,
      BMDRT_FIT_RESULTS: path.join(tmp, 'results'),
      PYTHONIOENCODING: 'utf-8',
    });
    srv = spawn(PY, [path.join(ROOT, 'app', 'panel', 'server.py')],
                { cwd: ROOT, env, stdio: 'ignore' });
    await waitFor(() => httpGet(`http://127.0.0.1:${PORT}/api/health`)
      .then(r => r.status === 200), 30000);
    edge = spawn(EDGE, ['--headless=new', `--remote-debugging-port=${CDP}`,
      `--user-data-dir=${edgeUser}`, '--disable-gpu', '--no-first-run',
      '--no-default-browser-check', '--window-size=1500,1000',
      `http://127.0.0.1:${PORT}/`], { stdio: 'ignore' });
    const list = await waitFor(async () => {
      const r = await httpGet(`http://127.0.0.1:${CDP}/json/list`);
      const a = JSON.parse(r.body);
      return a.find(x => x.type === 'page' && x.url.includes(`127.0.0.1:${PORT}`)) || null;
    }, 20000);
    const ws = new WebSocket(list.webSocketDebuggerUrl);
    let id = 0;
    const pend = new Map(), errors = [];
    ws.onmessage = ev => {
      const m = JSON.parse(ev.data);
      if (m.id && pend.has(m.id)) {
        const p = pend.get(m.id);
        pend.delete(m.id);
        m.error ? p.rej(new Error(m.error.message)) : p.res(m.result);
        return;
      }
      if (m.method === 'Runtime.exceptionThrown') {
        errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
      }
      if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
        errors.push(m.params.args.map(a => a.value || a.description).join(' '));
      }
    };
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    const send = (method, params = {}) => new Promise((res, rej) => {
      const i = ++id;
      pend.set(i, { res, rej });
      ws.send(JSON.stringify({ id: i, method, params }));
    });
    async function ev(expression) {
      const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
      return r.result?.value;
    }
    await send('Runtime.enable');
    await send('Page.enable');
    await waitFor(() => ev('document.readyState==="complete" && typeof window.show==="function"'), 15000);
    await waitFor(() => ev('results.length>0'), 15000);
    const fails = [];
    const check = (c, m, info) => {
      if (c) console.log('ok:', m);
      else { fails.push(m); console.log('FAIL:', m, info === undefined ? '' : JSON.stringify(info)); }
    };

    // 0) 结果四态：旧结果由 /api/results 只读补算，结果行显示 A/B/C/D 徽标
    const stBadge = await ev(`(()=>{const r=results.find(x=>x.state);return {hasState:!!r,state:r&&r.state,badge:[...document.querySelectorAll('#rlist tr td:nth-child(5) .tag')].some(e=>/^[ABCD]$/.test(e.textContent.trim()))}})()`);
    check(stBadge.hasState && ['A', 'B', 'C', 'D'].includes(stBadge.state) && stBadge.badge, 'result state badge', stBadge);

    // 1) 相位单位下拉存在且选项齐全
    const pu = await ev(`(()=>{const s=document.getElementById('phaseunit');return s?{v:s.value,opts:[...s.options].map(o=>o.value)}:null})()`);
    check(pu && pu.v === 'auto' && pu.opts.includes('rad') && pu.opts.includes('deg'), 'phaseunit select', pu);

    // 2) 全选 → Rct 图 → 取消勾选收起预览
    await ev(`document.getElementById('selall').click()`);
    const selAll = await ev(`({n:checkedIds.size,tot:results.length})`);
    check(selAll.n === selAll.tot && selAll.n > 0, 'selall checks all', selAll);
    await ev(`document.getElementById('prct').click()`);
    await waitFor(() => ev(`(()=>{const im=document.getElementById('plot');return im && im.complete && im.naturalWidth>100 && !im.classList.contains('hide') && document.getElementById('plotloading').textContent==='' && document.getElementById('plotcap').textContent.includes('Rct')})()`), 25000, 300);
    check(await ev(`lastKind==='rct' && !document.getElementById('plot').classList.contains('hide') && document.getElementById('plotstate').textContent.includes('按')`), 'rct shown');
    await ev(`document.getElementById('picknone').click()`);
    await sleep(300);
    const hid = await ev(`({hide:document.getElementById('plot').classList.contains('hide'),empty:!document.getElementById('stage-empty').classList.contains('hide'),cap:document.getElementById('plotcap').textContent,st:document.getElementById('plotstate').textContent,info:document.getElementById('stageinfo').textContent,warn:document.getElementById('plotwarn').classList.contains('hide'),peak:document.getElementById('peakbox').classList.contains('hide')})`);
    check(hid.hide && hid.empty && hid.cap === '结果预览' && hid.st === '未勾选任何谱' && hid.info === '未选择图形' && hid.warn && hid.peak, 'picknone hides preview fully', hid);

    // 3) 空勾选点击图按钮保持隐藏；全选后按 lastKind 重画
    await ev(`document.getElementById('prct').click()`);
    await sleep(500);
    const st2 = await ev(`({hide:document.getElementById('plot').classList.contains('hide'),st:document.getElementById('plotstate').textContent})`);
    check(st2.hide && st2.st.includes('还没有勾选'), 'show with empty selection stays hidden', st2);
    await ev(`document.getElementById('selall').click()`);
    await waitFor(() => ev(`(()=>{const im=document.getElementById('plot');return im && im.complete && im.naturalWidth>100 && !im.classList.contains('hide') && document.getElementById('plotloading').textContent===''})()`), 25000, 300);
    check(await ev(`lastKind==='rct' && !document.getElementById('plot').classList.contains('hide')`), 'selall auto redraws lastKind');

    // 4) 相位单位上传端到端（|Z|/phase，小角度必须有显式单位）
    const rad = 0.3, mag = 50;
    const zre = (mag * Math.cos(rad)).toFixed(6), zim = (mag * Math.sin(rad)).toFixed(6);
    const csv = `f,Zmag,phase\n1,${mag},${rad}\n2,${mag},${rad}\n5,${mag},${rad}\n10,${mag},${rad}\n0.5,${mag},${rad}\n`;
    const before = await ev('specs.length');
    const uploadExpr = f => `(async()=>{
      const dt=new DataTransfer();
      dt.items.add(new File([${JSON.stringify(f)}],'mag_phase.csv',{type:'text/csv'}));
      const inp=document.getElementById('file');
      inp.files=dt.files;
      inp.dispatchEvent(new Event('change'));
    })()`;
    await ev(`document.getElementById('phaseunit').value='auto'`);
    await ev(uploadExpr(csv));
    await waitFor(() => ev(`document.getElementById('imsg').textContent.includes('相位单位')||document.getElementById('imsg').textContent.includes('解析失败')||document.getElementById('imsg').textContent.includes('失败')`), 15000, 200);
    const m1 = await ev(`document.getElementById('imsg').textContent`);
    check(m1.includes('相位单位') && (await ev('specs.length')) === before, 'ambiguous phase with auto rejected with hint', m1);
    await ev(`document.getElementById('phaseunit').value='rad'`);
    await ev(`document.getElementById('imsg').textContent=''`);
    const uploadExpr2 = `(async()=>{
      const dt=new DataTransfer();
      dt.items.add(new File([${JSON.stringify(csv)}],'mag_phase_rad.csv',{type:'text/csv'}));
      const inp=document.getElementById('file');
      inp.files=dt.files;
      inp.dispatchEvent(new Event('change'));
    })()`;
    await ev(uploadExpr2);
    await waitFor(() => ev(`document.getElementById('imsg').textContent.includes('已导入')||document.getElementById('imsg').textContent.includes('成功')||document.getElementById('imsg').textContent.includes('导入')||document.getElementById('imsg').textContent.includes('失败')||document.getElementById('imsg').textContent.includes('解析')`), 15000, 200);
    await waitFor(() => ev(`specs.length===${before + 1}`), 8000, 200);
    const spNew = await ev(`fetch('/api/spectra').then(r=>r.json()).then(d=>{const s=d.spectra.find(x=>x.name==='mag_phase_rad.csv');return s?{n:s.n,notes:s.notes}:null})`);
    const spDetail = await ev(`fetch('/api/points?id='+encodeURIComponent(specs.find(x=>x.name==='mag_phase_rad.csv').id)).then(r=>r.json())`);
    check(spNew && spNew.n === 5 && spNew.notes.join('|').includes('弧度') && spNew.notes.join('|').includes('手动指定') && Math.abs(spDetail.zre[0] - Number(zre)) < 1e-4, 'phase rad upload produces correct Zre', { spNew, z0: spDetail && spDetail.zre && spDetail.zre[0], want: Number(zre) });
    check((await ev(`document.getElementById('imsg').textContent`)).includes('1'), 'upload message reported', await ev(`document.getElementById('imsg').textContent`));

    // 5) 清空/恢复后刷新同步：预览收起与状态文案
    await ev(`(async()=>{ await fetch('/api/clear',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}); await refresh(); })()`);
    await sleep(500);
    const afterClear = await ev(`({hide:document.getElementById('plot').classList.contains('hide'),st:document.getElementById('plotstate').textContent,tot:results.length,lk:lastKind})`);
    check(afterClear.hide && afterClear.tot === 0 && afterClear.st.includes('尚无拟合结果') && afterClear.lk === null, 'refresh after clear hides & resets lastKind', afterClear);
    await ev(`(async()=>{ await fetch('/api/restore',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({all:true})}); await refresh(); })()`);
    await sleep(500);
    const afterRestore = await ev(`({hide:document.getElementById('plot').classList.contains('hide'),st:document.getElementById('plotstate').textContent,tot:results.length})`);
    check(afterRestore.hide && afterRestore.tot > 0 && afterRestore.st.includes('还没有勾选'), 'refresh after restore hides no-selection', afterRestore);

    console.log('console errors', errors);
    if (errors.length) fails.push('console errors: ' + errors.join(' | '));
    ws.close();
    cleanup();
    console.log(fails.length ? ('FAILS ' + fails.length + ' ' + fails.join(' ; ')) : 'UI E2E PASSED');
    process.exit(fails.length ? 1 : 0);
  } catch (e) {
    console.error('FAIL', e && e.message);
    cleanup();
    process.exit(1);
  }
})();
