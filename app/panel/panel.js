const $=id=>document.getElementById(id);
let specs=[],results=[],models=[],families=[],NAME_LABEL={};
const checkedIds=new Set(), seenIds=new Set(), resExpanded=new Set();
let firstResultLoad=true;   // 首次打开页面默认全不选；会话中新拟合出的结果仍自动勾选
let lastKind=null;
// 服务端能力位：kkCap=null 还没握手 / true 有 /api/kk / false 旧进程（点了必 404）
let kkCap=null;
let snapCap=null;   // 会话快照 / 回收站接口（旧进程没有）
let lastDeleted=null;
// 结果四态（服务端 fit_decide.result_state）：A 唯一可采纳 / B 多候选等价 /
// C 拟合最优但不可采纳 / D 模型库无法解释。只做标记与提示，不改 chosen/winner。
const STATE_BADGE={A:['A',''],B:['B',' b'],C:['C',' r'],D:['D',' r']};
function msg(el,t,err){el.textContent=t;el.className='msg'+(err?' err':'');}
// 与 figstyle.PALETTES 保持一致：取色器显示的颜色必须和图上实际颜色一样。
// 以前这里钉死 tab10，选 npg 时取色器显示蓝、图上却是红，很容易误判。
const PALETTES={
  okabe_ito:['#0072B2','#D55E00','#009E73','#CC79A7','#E69F00','#56B4E9','#F0E442','#000000'],
  npg:['#E64B35','#4DBBD5','#00A087','#3C5488','#F39B7F','#8491B4','#91D1C2','#DC0000'],
  tab10:['#1f77b4','#ff7f0e','#2ca02c','#d62728','#9467bd','#8c564b','#e377c2','#7f7f7f','#bcbd22','#17becf'],
  mono:['#000000','#4d4d4d','#808080','#b3b3b3','#1a1a1a','#666666','#999999','#cccccc'],
};
const AUTO_MARKERS=['o','s','^','D','v','x','+'];
const AUTO_LS=['-','--','-.',':'];
let styleMap={};
try{styleMap=JSON.parse(localStorage.getItem('eis_style_map')||'{}')||{};}catch(e){styleMap={};}
function saveStyles(){localStorage.setItem('eis_style_map',JSON.stringify(styleMap));}
// 图例改名：键为谱名（或完整图例条目），值为显示名。独立存，别跟逐条样式混在一起。
let legendMap={};
try{legendMap=JSON.parse(localStorage.getItem('eis_legend_map')||'{}')||{};}catch(e){legendMap={};}
function saveLegendMap(){localStorage.setItem('eis_legend_map',JSON.stringify(legendMap));}
function autoStyle(i){
  // 配色固定 okabe_ito（色盲安全），与服务端默认一致
  const pal=PALETTES.okabe_ito;
  return {color:pal[i%pal.length],
          marker:AUTO_MARKERS[i%AUTO_MARKERS.length],
          ls:AUTO_LS[i%AUTO_LS.length]};
}
function markerOptions(cur){
  const opts=[['','自动'],['o','● 圆'],['s','■ 方'],['^','▲ 三角'],['v','▼ 倒三角'],
              ['D','◆ 菱形'],['x','× 叉'],['+','＋ 加'],['none','无']];
  return opts.map(([v,t])=>`<option value="${v}"${v===cur?' selected':''}>${t}</option>`).join('');
}
function lsOptions(cur){
  const opts=[['','自动'],['-','实线'],['--','虚线'],['-.','点划线'],[':','点线']];
  return opts.map(([v,t])=>`<option value="${v}"${v===cur?' selected':''}>${t}</option>`).join('');
}
function renderStyleEditor(){
  const cur=$('styleid').value;
  if(!results.length){
    $('styleid').innerHTML='<option value="">尚无结果</option>';
    return;
  }
  $('styleid').innerHTML=results.map(r=>`<option value="${esc(r.id)}">${esc(r.name)}</option>`).join('');
  $('styleid').value=results.some(r=>r.id===cur)?cur:results[0].id;
  loadStyleEditor();
}
// 候选电路列表 = 排序表 ∪ 所有真跑过的候选（按 BIC 排）。
// 旧结果的 ranking 只存了 2–5 行，只用它会让被硬门剔除的中段候选
// （K2-W、K2-Wo…）在「模型」下拉里整条消失——曲线其实算过、也在 zfits 里，
// 却选不到，用户只能以为"它没输出"。
function candModels(r){
  const rk=((r&&r.ranking)||[]).map(x=>x.model);
  const fit=((r&&r.fits)||[]).filter(f=>f.bic!==null&&f.bic!==undefined)
    .slice().sort((a,b)=>a.bic-b.bic).map(f=>f.model);
  return [...new Set(rk.concat(fit))];
}
function modelOptions(r, cur){
  let names=candModels(r);
  const bad=!!(r&&r.adopt&&r.adopt.ok===false);
  const win=bad?(r.winner||''):'';
  const ch=bad&&r.chosen&&r.chosen!=='NONE'?r.chosen:'';
  // 不可采纳时：把实际画拟合线的 winner 提到最前，采纳/回退模型紧随其后，
  // 两者都标清楚。其余候选仍按 ranking/BIC 顺序，不改变候选表口径。
  if(bad&&(win||ch))
    names=[win,ch,...names.filter(n=>n!==win&&n!==ch)].filter(Boolean);
  const tag=n=>bad&&n===win?' · 拟合线(winner)'
    :(bad&&n===ch?' · 采纳(不可引用)':'');
  const opts=[['',bad?'自动（改用 winner）':'自动（采纳模型）']]
    .concat(names.map(n=>[n,n+tag(n)]));
  return opts.map(([v,t])=>
    `<option value="${v}"${v===(cur||'')?' selected':''}>${esc(t)}</option>`).join('');
}
function uniModelOptions(){
  // 勾选谱的候选模型并集（含各谱采纳），统计覆盖数
  const ids=selectedIds();
  const chosen=new Set();
  const count={};
  ids.forEach(id=>{
    const r=results.find(x=>x.id===id);
    if(!r)return;
    // 采纳模型本来就常在 ranking 里，先并成 Set 再计数——否则它被数两次，
    // 单谱时会出现「(2/1 条有曲线)」这种不可能的标签，还会把它顶到第一条。
    const names=new Set(candModels(r));
    if(r.chosen&&r.chosen!=='NONE')names.add(r.chosen);
    names.forEach(n=>{chosen.add(n);count[n]=(count[n]||0)+1;});
  });
  const arr=[...chosen].sort((a,b)=>count[b]-count[a]||a.localeCompare(b));
  const curRaw=$('unimodel').value;
  // 之前选中的统一模型可能不在新勾选集合的并集里：此时下拉会回落到「自动」，
  // 状态与 note 也必须一起回落，不能留一句「统一 X 未生效」而实际已自动。
  const cur=arr.includes(curRaw)?curRaw:'';
  const opts=[['','自动（各谱拟合线）']]
    .concat(arr.map(n=>[n,n+`（${count[n]}/${ids.length} 条有曲线）`]));
  $('unimodel').innerHTML=opts.map(([v,t])=>
    `<option value="${v}"${v===cur?' selected':''}>${t}</option>`).join('');
  $('unimodel').value=cur;
  const note=(arr.length&&cur&&cur!=='auto')
    ?`统一 ${cur}：${count[cur]}/${ids.length} 条有该模型曲线，其余回落该谱拟合线`
    :'';
  $('uninote').textContent=note;
}
$('unimodel').onchange=()=>{
  uniModelOptions();
  if(lastKind && !$('plot').classList.contains('hide'))show(lastKind);
};
function loadStyleEditor(){
  const id=$('styleid').value;
  const i=results.findIndex(r=>r.id===id);
  if(i<0)return;
  const st=styleMap[id]||{}, a=autoStyle(i);
  $('style_ms').value=(st.ms===undefined||st.ms===null)?'':st.ms;
  $('style_lw').value=(st.lw===undefined||st.lw===null)?'':st.lw;
  $('style_marker').innerHTML=markerOptions(st.marker||'');
  $('style_model').innerHTML=modelOptions(results[i], st.model||'');
  $('style_ls_ny').innerHTML=lsOptions(st.ls_ny||'');
  $('style_ls_drt').innerHTML=lsOptions(st.ls_drt||st.ls_fq||'');
  $('style_hide').checked=!!st.hide;
  $('styleid').title=results[i].name;
  const manual=st.color||st.pcolor;                    // 兼容旧存档 pcolor
  // baseline 记住"载入时"的颜色。只有取色器真的被改动才写覆盖；
  // 否则改点大小/线宽/标记时也会顺手写 color，把配色板悄悄钉死——
  // 这正是"对比图全是一个颜色"的根因。
  $('style_color').value=manual||a.color;
  // input[type=color] 会把值规范化成小写，baseline 也统一小写，
  // 否则 '#0072B2' vs '#0072b2' 会被误判成"用户改过颜色"
  $('style_color').dataset.baseline=String(manual||a.color).toLowerCase();
  $('style_color').title=manual
    ? '已手动指定颜色；点「清色」恢复固定 Okabe–Ito 色板自动分色'
    : '当前为色板自动分色（每条谱不同）；改了才固定这一条';
}
function writeStyleEditor(){
  const id=$('styleid').value;
  if(!id)return;
  const st=styleMap[id]||(styleMap[id]={});
  // 颜色只有一个取色器，作用于当前谱；整图按固定 Okabe–Ito 色板给各谱分色。
  // 关键：跟 baseline 比过才算"用户改了颜色"。没改就别写 st.color——
  // 默认让服务端按配色板给每条谱分不同颜色。
  const cp=$('style_color');
  if(!cp.dataset.baseline)cp.dataset.baseline=String(cp.value).toLowerCase();
  if(String(cp.value).toLowerCase()!==String(cp.dataset.baseline).toLowerCase()){
    st.color=cp.value;delete st.pcolor;
  }
  else{delete st.color;delete st.pcolor;}
  const _ms=parseFloat($('style_ms').value), _lw=parseFloat($('style_lw').value);
  if(isFinite(_ms)&&_ms>0)st.ms=_ms; else delete st.ms;
  if(isFinite(_lw)&&_lw>0)st.lw=_lw; else delete st.lw;
  st.marker=$('style_marker').value;
  st.model=$('style_model').value;
  st.ls_ny=$('style_ls_ny').value;
  st.ls_drt=$('style_ls_drt').value;
  delete st.ls_fq;
  st.hide=$('style_hide').checked;
  saveStyles();
}
// 短名专供 rankCell 的「候选排序」列：这一列里各族的短名会撞车（V 族缩成
// 'K1'、n/a 单层梯形的 NAME_LABEL 也缩成 'nested1（T17）'），所以 V 族一律
// 加 'V-' 前缀，与电路图/参数表里的 V-K1 写法一致。
function shortModel(m){
  const s=m||'';
  if(/^(BMDRT_AUTO_K|BMDRT_K|BAYES_V_K|V-K)/.test(s)){
    const k=(s.match(/^(?:BMDRT_AUTO_K|BMDRT_K|BAYES_V_K|V-K)(\d+)/)||[])[1];
    return k?('V-K'+k):s;
  }
  const l=NAME_LABEL[m];
  if(l)return l.split('·')[0].trim();      // 'adr（T15）· Qw∥Rct∥R∥L' → 'adr（T15）'
  return s;
}
// 模型名 → 标准电路串（来自 /api/models 的 circuit 字段），旧名同时显示新名
const circuitOf=m=>{const x=models.find(q=>q.name===m);return x?(x.circuit||''):'';};
const aliasOf=m=>{const x=models.find(q=>q.name===m);return x&&x.alias&&x.alias!==m?x.alias:'';};
// 兜底：模型名不在模型表里（BAYES_V_K1_W 这类拟合期拼出来的名字就不会出现
// 在 /api/models 里），电路串按名字前缀推，别让悬停提示只剩一个孤零零的规范名。
function inferCircuit(m){
  const s=String(m||'').toUpperCase();
  const k=(s.match(/^(?:BAYES_V_K|V-K)(\d+)/)||[])[1];
  if(!k)return '';
  return 'R'+(' + ARC').repeat(parseInt(k,10));
}
function modelTip(m){
  const c=circuitOf(m)||inferCircuit(m),a=aliasOf(m);
  return (c?`电路: ${c}`:'')+(a?`\n规范名: ${a}`:'');
}
function fmtDelta(d){
  if(d===null||d===undefined)return '';
  if(Math.abs(d)<1e-9)return 'Δ0';
  const a=Math.abs(d);
  return 'Δ'+(d>0?'+':'−')+(a>=100? a.toFixed(0) : a>=10? a.toFixed(1) : a.toFixed(2));
}
function rankCell(r){
  const rk=r.ranking||[];
  if(!rk.length)return '—';
  const top=rk.slice(0,3).map(x=>{
    // 候选行带 family（服务端 gate_candidate_rows 打的标）：同族内写成
    // 「K2(v)」看不出是 V 族的第几个 K，跨族混排时更是分不清谁是谁。
    const nm=esc(shortModel(x.model)), fam=x.family||'';
    return nm+(fam?`(${esc(fam)})`:'')+' '+fmtDelta(x.delta);
  }).join(' › ');
  const full=rk.map(x=>`${x.model}  ${x.metric}=${x.value??'—'}`
    +`${x.family?'  ['+x.family+'族]':''}`
    +`${x.delta!==null&&x.delta!==undefined?'  Δ'+x.delta:''}`
    +`${x.rwp!==null&&x.rwp!==undefined?'  Rwp='+x.rwp+'%':''}`
    +`${x.rwp_w!==null&&x.rwp_w!==undefined?'  Rwp_w='+x.rwp_w+'%':''}`
    +`${x.acf!==null&&x.acf!==undefined?'  acf='+x.acf:''}`
    +`${x.alarm?'  ['+x.alarm+']':''}`
    +`${x.K!==null&&x.K!==undefined?'  K='+x.K:''}`
    +`  ${x.verdict||''}`
    +(modelTip(x.model)?`\n    ${modelTip(x.model).replace(/\n/g,' | ')}`:'')).join('\n');
  return `<span class="rankcell" title="${esc(full)}">${top}${rk.length>3?` +${rk.length-3}`:''}</span>`;
}
function selectedIds(){
  return results.map(r=>r.id).filter(id=>checkedIds.has(id));
}
function setSelMsg(){
  const n=selectedIds().length;
  $('selmsg').textContent=`已选 ${n} / ${results.length} 条`;
  if($('stat-sel'))$('stat-sel').textContent=n;
  updatePickCount();
}
// 03 页的紧凑谱选择：与 04 明细表共用 checkedIds
function updatePickCount(){
  const el=$('plotpickcount'); if(!el)return;
  const alive=results.filter(r=>checkedIds.has(r.id)).length;
  el.textContent=`已选 ${alive} / ${results.length}`;
}
function renderPlotPick(){
  const el=$('plotpick'); if(!el)return;
  el.innerHTML=results.map(r=>
    `<label class="pickrow"><input type="checkbox" class="pickplot" value="${esc(r.id)}"${checkedIds.has(r.id)?' checked':''}>`
    +`<span title="${esc(r.name)}">${esc(r.name)}</span><i>${r.potential_V??''}${r.potential_V!=null?' V':''}</i></label>`
  ).join('')||'<div class="msg" style="margin:6px 8px">尚无结果</div>';
  updatePickCount();
}
function syncPickUI(){
  document.querySelectorAll('.pickplot').forEach(cb=>{cb.checked=checkedIds.has(cb.value);});
  document.querySelectorAll('.pickres').forEach(cb=>{cb.checked=checkedIds.has(cb.value);});
  updatePickCount();
}
const FAMILY_NOTES={
  V:'S 串联骨架：R + Σ[弧] + [扩散] + [L]，弧与扩散全部串在一条主干上。K=1–4 个 ZARC（R‖CPE，即 bmdrt zeta=1 基底）× 扩散 {无, W 半无限, Ws 有限长透射 tanh, Wo 有限长阻挡 coth} 共 16 个，另加 2 个纯电容变体 V-K1-RC / V-K2-RC——数据本来就是理想电容时 CPE 的 n 会顶到 1.000 被「指数贴界」判掉，这两条让那种谱有个 n 不参与的等价模型可走。若 detect_L 判出感抗（高频 Im Z>0，或 KK 自由拟合的 L 在 f_max 处 ωL≥2% |Z|），自动补 4 个 V-K*-ZARC-L。注意这里的扩散是「串在弧外」（R + ARC + W）；文献常见的「串在弧内」（R+(Q|(R+W))）在 N 族里。选 K 走 bmdrt 口径：BIC 近优集合内简约优先、峰位出窗只记录不淘汰；残差更好但参数病态（强相关/多起点不稳/CPE 贴界）的候选会被剔除，并在「理由」里点名。',
  'V:kscan':'S 串联骨架的全部扩散档：K=1–4 × {无, W, Ws(tanh 透射), Wo(coth 阻挡)}，16 个；同样按 detect_L 自动补 -L。Ws/Wo 与 bmdrt bm_diff 同式；频窗不足时 Ws/Wo 不可分，慎用。',
  'V:all':'S 串联骨架全部：K 扫描 34 个（含全部 L 变体与 2 条 RC）+ 旧模板中结构独有者 4 个，共 38 个。与 V-K* 电路重复的旧模板（M1/M3/M4、T03–T06、T08–T11、T13、T02_RC）已剔除，只保留在旧结果对照里。',
  NA:'N 嵌套骨架：R + (Q | (R + (Q | (R + … + 分支 + 扩散))))，每个节点只有两条支路，层层往里套。T17 单层 / T16 两层 / T18 三层梯形，加 4 条扩展：nested-1 挂弧内 W / Ws / Wo（这就是文献里的 R+(Q|(R+W))，模板的 R+ARC+W 是串在弧外，做不出这个），以及 nested-2 最内层换裸 CPE（低频 45° 尾巴，三级 ladder 的常见写法）。单层/三层是二层的可辨识性对照，噪声下易过拟合，作候选比较、不作默认物理结论；单值不可辨识，只报 G / L_ad。',
  MIX:'跨族混池：S 串联（弧与扩散串在主干上）与 N 嵌套（梯形层层内套）同时进入同一 BIC 排序。BIC/残差可同池比较，但两族参数口径不同，胜出不等于机制证据；门禁按各自模型名生效。仅最小二乘可用。',
  P:'P 文献库（PPT 电路）：三族骨架之外，收并列、弧内感性支路、无弧直扩散三类。①并列骨架 R + (支路₁ | … | 支路ₙ)，一个节点挂三条以上支路，支路内还能再嵌套：adr（T15，Qw∥Rct∥RL 三条平铺）是最简的 P，另有 PPT 第 8/9/10 页的三支路（弧 + 弧 + 感抗）、文献称吸附模型（内层三支路含 R+L）、四支路（两段感抗）。②弧内感性支路（PPT 第 5/15/10/42 页；报告用「弧内感性支路模型」，不直接归因吸附机理）：R+(Q|R)+(Q|(R+L)) 与三弧版 R+(Q|R)+(Q|R)+(Q|(R+L))，L 在弧自己的并联支路里（V 的 -L 只能串主干）；注意只有 R/(2πL) 低于弧峰时才有真的感抗回环。③无弧直扩散（PPT 第 20 页）：R+W。S 和 N 每节点只允许两条支路且 L 只能串主干，画不出这些形状——在 S/N 池里只能「退化拟合」：串联 R+L 的感抗被同节点 CPE 短路，残差看着差不多，但拓扑是错的。④2026-12-21 补入 5 个缺口拓扑（20 条 PPT 缺口探针 + 离线 A/B）：P-arcRL1 R+(Q|(R+L))、P-2arc-LR R+(Q|R)+(Q|R)+(L|R)、P-arcRL-mix、P-2arc-Win、P-par2-W；随后按 p39 合成谱补入 P-arcLpar R+(Q|(R+(L|R)))（弧内 L∥R）。',
  X:'X 特殊连接结构（数学连接形式，不是反应机理）：沿用 V 的 K=1–4 ZARC 弧骨架，把扩散元件按三种连接方式嵌入弧：PALL（扩散并联跨弧）/ QSER（Q 与扩散串联后与 R 并联）/ RSER（扩散与 R 串联后与 Q 并联）× W/Ws/Wo × K1–4 = 36 个模型。注意：①RSER-K1 与 N 族 N-nested1 是同一电路 R+(Qw|(R+Wx))，注册元数据 equivalent_of 指向 N 规范名，进 AUTO 候选池时按规范名去重（不重复计数）；②特殊弧 τ_form=(R1·Q1)^(1/n1) 不是标准 ZARC 时间常数，不进弧间 τ 间距门；③RWP 最低/优于 V 不代表扩散在弧内或过程机理成立，低频窗口不足时优势可能是外推补偿。',
  VX:'V+X 同池对照：V 的 18 个 K 扫描模型（16 个 ZARC + 2 个 RC）与 X 的 36 个特殊连接模型（扩散嵌入 PALL/QSER/RSER）在同一份数据、同一权重、同一参数预算下竞争。仅用于弧外串联扩散与扩散嵌入连接的等效结构比较；这不等于扩散位置或反应机理证据，不同拓扑的 R1 与 τ 口径不同，不可直接当同一参数解释。',
  ALL:'全池：S 串联 18 + N 嵌套 8 + P 文献 13 + X 特殊连接 36 = 75 条同池比 BIC。X 只作候选、仅表示不同阻抗连接形式（非机理证据）；识别率与耗时不再等于旧版 29 条。含感抗的谱仍由 detect_L 自动补 V-K*-L（X 不自动补 L）。',
  AUTO:'指纹路由（AUTO）：不手动选族，单条谱先按 f/z 无量纲指纹（高频相位判串联 L、有界 Im>0 回环带判弧内 RL、低频感抗占比、Warburg 尾斜率/相位、−Im 峰数、|Z| 动态范围）给 1–2 个族的候选短名单（典型 3–5 个模型）；拟合后状态为 C/D（不可采纳）或 Rwp 高于 max(0.95×噪声估计, 0.5%) 时，自动扩到二档筛选池（P 族 + 少量 V/NA 核心，约 17–25 个模型；指纹明确阻塞/电容尾时剔除 W 类 P 模型）重拟一次，理由写进结果 reason/route。二档仍 C/D 则保留 C/D 状态并说明，不自动跑 V+NA+P 全族。最终选谁仍由拟合证据与四态裁决，不改任何门禁阈值；二档池另含 X-QSER-K1/K2-ZARC-W 两个特殊连接候选（数学连接形式，非机理证据），BMDRT_POOL_PARITY 开启时补入对等候选 V-K2-ZARC-W。',
  custom:'跨族自选全部模型。三族可同池比较 BIC，但参数口径不同，机制解释需外部证据。'
};
// bmdrt 只分 V 族 / n/a 族，V 族是 voigt K 分量，不是那 17 个模板电路
const BMD_FAMILIES=[
  {key:'BMD_V', label:'V 族 · bmdrt voigt（K 分量）',
   models:[['V','V 族（voigt K 分量；K 由扫描/贝叶斯设置决定）']]},
  {key:'BMD_NA', label:'n/a 族 · bmdrt（T15–T18）',
   models:[['T15_bmdrt_adr','adr（T15）· Qw∥Rct∥R∥L'],
           ['T16_bmdrt_nested2','nested-2（T16）· 两层梯形'],
           ['T17_bmdrt_nested1','nested-1（T17）· 单层梯形'],
           ['T18_bmdrt_nested3','nested-3（T18）· 三层梯形（仅最小二乘）']]},
  {key:'BMD_MIX', label:'跨族 · V + 并联（自动判族）',
   models:[['V','V 族（voigt K 分量；K 由扫描/贝叶斯设置决定）'],
           ['T15_bmdrt_adr','adr（T15）· Qw∥Rct∥R∥L'],
           ['T16_bmdrt_nested2','nested-2（T16）· 两层梯形'],
           ['T17_bmdrt_nested1','nested-1（T17）· 单层梯形']]}
];
const BMD_NOTES={
  BMD_V:'bmdrt V 族 = 串联 voigt（K 个 R‖CPE/HN 弧，可加 W/Wo/L），K 不是从 17 个模板里挑，而是连续 K 扫描出来的；最小二乘才用 M1/M3/M4/T01–T14 那套固定电路。',
  BMD_NA:'bmdrt n/a 族 = 递归并联 node(i)=Q_i ∥ (R_i+node(i+1))；全自动档自动跑 T15/T16/T17 并按后验 RMSE 取优，T18 三层只支持最小二乘。',
  BMD_MIX:'跨族自动判族：默认先用结构预检 + LS 快筛预判族，只跑判到的那一支（无低频感抗⇒V；有低频感抗且 n/a 的 LS rmse 低 10% 以上⇒n/a；判不出才两族都跑）。关闭「LS 预判族」则 V 族（K 由扫描决定）与并联 T15–T17 都跑，按后验中位曲线 RMSE 同池取优。注意两支原生判据不同（V 走 ELPD+门禁、n/a 走 RMSE），RMSE 只是共同可比的曲线指标；胜出不等于机制证据。T18 三层不支持贝叶斯/全自动。'
};
function isBmdEngine(){
  // LS 绿色版只有最小二乘；保留函数以兼容其他调用点
  return false;
}
// 族自由勾选：S 串联 / N 嵌套 / P 文献。勾几个就同时进池，候选列表 = 并集。
// bmdrt 引擎的「族」是 voigt K 分量 / 递归并联，内核只认单族或跨族自动判族，
// 没有可自由组合的空间，所以那一档仍走原来的下拉。
const FAM_ORDER=['AUTO','V','NA','P','X','VX'];
const FAM_SHORT={
  AUTO:'指纹路由：按谱形指纹自动选候选电路，证据不足扩到二档筛选池（不自动跑全族）',
  V:'S 串联：R + Σ[弧] + [扩散] + [L]，弧与扩散串在主干上',
  NA:'N 嵌套：R + (Q | (R + (Q | (R + …))))，每节点两条支路层层内套',
  P:'P 文献：并列支路 + 弧内感性支路 + R+W（13）',
  X:'X 特殊连接：PALL/QSER/RSER × W/Ws/Wo × K1–4（36）',
  VX:'VX 同池：V 弧外 16 + X 特殊连接 36（等效结构比较）'
};
function famChecked(){
  return [...document.querySelectorAll('#fambox input.famck:checked')].map(i=>i.value);
}
function fillFamilies(){
  const bmd=isBmdEngine();
  if($('familyfld'))$('familyfld').classList.toggle('hide',!bmd);
  if($('famfld'))$('famfld').classList.toggle('hide',bmd);
  const box=$('fambox'); if(!box)return;
  const list=(families||[]).filter(f=>FAM_ORDER.includes(f.key));
  if(!list.length)return;
  const keep=famChecked();
  box.innerHTML=list.map(f=>`<label title="${esc(FAMILY_NOTES[f.key]||'')}">`
    +`<input type="checkbox" class="famck" value="${f.key}"${keep.includes(f.key)?' checked':''}> `
    +esc((f.label||f.key).split('·')[0].trim())+'</label>').join('');
  // 首次加载（谁都没勾）默认勾 S，避免候选列表空着让人以为坏了
  if(!famChecked().length){
    const c=box.querySelector('input.famck[value="V"]'); if(c)c.checked=true;
  }
  fillModels();
}
// LS 绿色版：没有全自动/贝叶斯档，预算与判族控件已删除，以下为兼容保留的空实现
function syncAutoBudgetInputs(){}
function syncFamilyRouteControl(){}
function fillModels(){
  const key=$('family').value;
  if(isBmdEngine()){
    const fam=BMD_FAMILIES.find(f=>f.key===key)||BMD_FAMILIES[0];
    // T18 三层 bmdrt 不支持（只有最小二乘），置灰不默认选
    $('models').innerHTML=fam.models.map(([v,t])=>{
      const off=(v==='T18_bmdrt_nested3');
      return `<option value="${v}"${off?' disabled':' selected'}>${t}</option>`;
    }).join('');
    $('familynote').textContent=BMD_NOTES[fam.key]||'';
    syncFamilyRouteControl();
    updateModelNote();updateRunSummary();
    return;
  }
  const picked=new Set(famChecked());
  const order=[];
  for(const f of (families||[])){
    if(!picked.has(f.key))continue;
    for(const n of (f.models||[])) if(!order.includes(n)) order.push(n);
  }
  const shown=models.filter(m=>order.includes(m.name));
  $('models').innerHTML=shown.map(m=>{
    const tag=m.family==='AUTO'?'[自动]':(m.family==='NA'?'[N]':(m.family==='P'?'[P]':(m.family==='X'?'[X]':(m.family==='LIB'?'[库]':'[S]'))));
    // 框内只留显示名（V 族=模型名；n/a 族=服务端给的 label），描述与电路串
    // 进下方提示行，否则 250px 的下拉框里整行被截断。
    const nm=m.label||m.name;
    return `<option value="${m.name}" selected title="${esc((m.desc||'')+(m.circuit?'  ⟨'+m.circuit+'⟩':'')+(m.alias&&m.alias!==m.name?'  规范名 '+m.alias:''))}">${tag} ${nm}</option>`;
  }).join('');
  const ks=famChecked();
  $('familynote').textContent = ks.length
    ? ks.map(k=>FAM_SHORT[k]||'').filter(Boolean).join('；')
    : '至少勾一个族，否则候选列表是空的';
  updateModelNote();updateRunSummary();
}
// 运行摘要：待拟合条数 / 电路族 / 候选数 / 引擎
let csValid=null;   // 自定义电路校验结果：null=还没校验/为空，true/false=校验过
function updateRunSummary(){
  const el=$('runsummary'); if(!el)return;
  const fam=$('family');
  // 自定义电路算一个额外候选，但摘要里要点名：只写「候选电路 19 个」时，多出来
  // 的那个看着像模板，其实是右栏「自定义电路」里的串（常常是编辑到一半的残句）
  const nCustom=$('customspec').value.trim()?1:0;
  const nBadCustom=(nCustom&&csValid===false)?1:0;   // 校验失败就不该算进候选
  const n=[...$('models').selectedOptions].length+(nCustom-nBadCustom);
  const done=new Set(results.map(r=>r.id));
  const todo=specs.filter(s=>!$('onlynew').checked||!done.has(s.id)).length;
  const famText=isBmdEngine()
    ? (((fam.options[fam.selectedIndex]||{}).textContent)||'—').split('（')[0]
    : (famChecked().map(k=>(FAM_SHORT[k]||k).split('：')[0]).join(' + ')||'—');
  const engText='最小二乘';
  const full=false;
  el.innerHTML=`<span>待拟合 <b>${todo}</b> 条谱${todo===0&&results.length?'（全部已有结果）':''}</span>`
    +`<span>电路族 <b>${esc(famText)}</b></span>`
    +(full?'':`<span>候选电路 <b>${n}</b> 个${nCustom&&!nBadCustom?'（含自定义 1）':''}${nBadCustom?'（自定义串无效，未计入）':''}</span>`)
    +`<span>引擎 <b>${esc(engText)}</b></span>`;
}
// 02 页「单条重拟合」下拉：列出全部谱，标出哪些已有结果（重拟合会覆盖）
function fillRefitPick(){
  const el=$('refitid'); if(!el)return;
  const cur=el.value, done=new Set(results.map(r=>r.id));
  el.innerHTML=specs.map(s=>`<option value="${esc(s.id)}">${esc(s.name)}${done.has(s.id)?' · 已拟合':''}</option>`).join('')
    ||'<option value="">（尚未导入谱）</option>';
  if([...el.options].some(o=>o.value===cur))el.value=cur;
  if($('refitone'))$('refitone').disabled=!el.value;
}
function updateModelNote(){
  const opts=[...$('models').selectedOptions];
  if(!opts.length){$('modelnote').textContent='';return}  const m=models.find(x=>opts.some(o=>o.value===x.name));
  const more=opts.length>1?`　·　共选 ${opts.length} 个`:'';
  $('modelnote').textContent=m
    ? `${m.name}：${m.desc||''}${m.circuit?'　电路 '+m.circuit:''}${m.alias&&m.alias!==m.name?'　规范名 '+m.alias:''}${more}`
    : opts.map(o=>o.textContent).join(' / ')+more;
}
$('models').onchange=updateModelNote;
// 启动握手：Python 模块只在进程启动时加载，改完 server.py 不重启就还是旧逻辑，
// 而页面是从磁盘读的（已经是新的），于是「看起来修了其实没生效」。旧版服务端
// 没有 caps.finite_json，这里直接横幅提示重启。
fetch('/api/health').then(r=>r.json()).then(d=>{
  const caps=d.caps||{};
  // 谱体检页的 KK 接口是后加的：旧进程没有 /api/kk，点了只会拿到 404「未知端点」。
  // 这里先记下能力位，页面里直接给出「重启」的明确提示。
  kkCap=('kk' in caps)?!!caps.kk:null;
  // 导出接口 v2（可选表/格式/表头）是后加的：旧进程只有一表 CSV。
  exCap=('export' in caps)?!!caps.export:false;
  // stale=true 表示磁盘上的 server.py 比进程启动时间新（改了没重启）；
  // 老版本服务端没有这个字段，就退回看 caps 缺项。
  snapCap=('session' in caps)?!!caps.session:false;
  const stale=(d.stale===true)||!caps.finite_json||kkCap===false
    ||exCap===false||snapCap===false;
  if(stale){
    const el=document.createElement('div');
    el.style.cssText='position:sticky;top:0;z-index:99;background:var(--err-strong);color:var(--card);'
      +'padding:8px 12px;font-size:13px;border-radius:6px;margin:0 0 8px';
    el.textContent='服务端仍在跑旧代码：进程启动于 '+(d.rev||'版本未知')
      +(d.rev_file?'，server.py 已更新到 '+d.rev_file:'')
      +'。请关掉这个面板窗口，重新运行 启动面板.bat（谱数据已落盘，重启后自动恢复）。';
    document.body.insertBefore(el, document.body.firstChild);
  }else if($('st')){
    $('st').textContent='就绪 · 服务端 '+(d.rev||'');
  }
  if(kkCap===false){
    const box=$('ckinfo');
    if(box){
      box.className='msg err';
      box.textContent='服务端还没加载 KK 接口（进程是旧版本，'+(d.rev||'版本未知')
        +'）：点「跑 KK 检验」会返回「未知端点」。请关掉这个面板窗口，重新运行 启动面板.bat。';
    }
    if($('ckrun'))$('ckrun').disabled=true;
  }
}).catch(()=>{});
fetch('/api/models').then(r=>{if(!r.ok)throw new Error('HTTP '+r.status);return r.json()}).then(d=>{
  models=d.models||[]; families=d.families||[];
  // 显示名映射：n/a 族（T15/T16…）用服务端的 label，结果表「采纳」列同样换
  NAME_LABEL={}; (d.models||[]).forEach(m=>{if(m.label)NAME_LABEL[m.name]=m.label});
  fillFamilies();
}).catch(e=>{
  if($('modelnote'))msg($('modelnote'),'读取模型列表失败：'+e.message+'（检查服务端后刷新页面）',true);
  if($('familynote'))msg($('familynote'),'读取模型列表失败：'+e.message,true);
});
$('family').onchange=fillModels;
// 三族勾选框：勾/取消一个就重算候选并集（勾选框是动态生成的，用事件委托）
if($('pickbox'))$('pickbox').addEventListener('change',e=>{
  if(e.target.classList&&e.target.classList.contains('famck'))fillModels();
});
function updateEngine(){
  // LS 绿色版只有最小二乘：无条件显示族/候选/自定义，起点与决策常驻
  if($('pickbox'))$('pickbox').classList.remove('hide');
  if($('custombox'))$('custombox').classList.remove('hide');
  const fc=document.querySelector('.fit-cols');
  if(fc)fc.classList.remove('one');
  if($('colpick'))$('colpick').classList.remove('hide');
  let note='拟合引擎：加权复数最小二乘 + 多起点 + BIC/门判据；起点数=随机初值重跑次数';
  const sm=($('bayessig')&&$('bayessig').value)||'modulus';
  note += sm==='modulus'
    ? '　｜　噪声：逐点 |Z|（权重 1/|Z|）'
    : '　｜　噪声：自由 σ（LS 无采样噪声概念，仍为 1/|Z| 权重）';
  const cs=($('customspec')&&$('customspec').value.trim())||'';
  if(cs) note+='　｜　已填自定义电路：作为额外候选 CUSTOM，与勾选的模板同池比较';
  $('enginenote').textContent=note;
  updateRunSummary();
}
if($('customspec'))$('customspec').addEventListener('input',updateEngine);

/* 自定义电路：输入时就校验，别等点了「开始批量拟合」才在进度条下面报一句
   「电路描述意外结束」。那一轮以前还会整个 400，勾选的候选一条都不跑——串
   只是这栏里的残留（编辑到一半、或上次粘贴的），错误却显示在左侧拟合卡里，
   用户根本对不上是哪个输入框的问题。现在错误直接贴在输入框下面，红色描边。 */
let csCheckT=null,csCheckSeq=0;
function customHint(){
  const el=$('customspec'),hint=$('customhint');
  if(!el||!hint)return;
  const v=el.value.trim();
  const adv=!!($('customadv')&&$('customadv').checked);
  if(!v){
    clearTimeout(csCheckT);csCheckSeq++;
    hint.className='msg note';hint.textContent='';el.style.borderColor='';
    csValid=null;updateRunSummary();
    return;
  }
  clearTimeout(csCheckT);
  const seq=++csCheckSeq;
  csCheckT=setTimeout(()=>{
    fetch('/api/custom/check',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({spec:v,n_max:adv?1.5:1.0,neg_r:adv})})
      .then(r=>r.json()).then(d=>{
        if(seq!==csCheckSeq)return;          // 只认最后一次输入的结果
        if(d&&d.ok){
          hint.className='msg good';
          hint.textContent=`✓ 可解析：${d.nparam} 个参数（${(d.names||[]).join(', ')}）`;
          el.style.borderColor='';
          csValid=true;
        }else{
          hint.className='msg err';
          hint.textContent='✗ '+((d&&d.error)||'无法解析');
          el.style.borderColor='var(--err)';
          csValid=false;
        }
        updateRunSummary();
      }).catch(()=>{});
  },280);
}
if($('customspec')){
  $('customspec').addEventListener('input',customHint);
  if($('customadv'))$('customadv').addEventListener('change',customHint);
}
if($('onlynew'))$('onlynew').addEventListener('change',updateRunSummary);
syncAutoBudgetInputs();
if($('bayessig'))$('bayessig').addEventListener('change',updateEngine);

updateEngine();
let lastSpecSig='', lastResSig='';
// 服务端一旦把 inf/nan 写进 JSON（字面量 Infinity/NaN），JSON.parse 会整段拒绝，
// 界面就静默停在「尚无结果」。这里把解析失败变成一条看得见的错误。
function jget(url){
  return fetch(url).then(r=>r.text().then(t=>{
    try{return JSON.parse(t)}
    catch(e){throw new Error(url+' 返回的不是合法 JSON：'+t.slice(0,120))}
  }));
}
function refresh(){
  const pSpec=jget('/api/spectra').then(d=>{
    specs=d.spectra||[];
    $('nimp').textContent=specs.length;
    if($('stat-spec'))$('stat-spec').textContent=specs.length;
    updateRunSummary();
    const sig=JSON.stringify(specs);
    if(sig===lastSpecSig)return;
    lastSpecSig=sig;
    $('slist').innerHTML=specs.map(s=>`<tr><td><a class="spekname" data-id="${esc(s.id)}" title="点击在左侧「原始数据点」里查看/编辑这条谱">${esc(s.name)}</a></td><td>${s.n}</td><td>${Number(s.fmin).toFixed(2)}–${Number(s.fmax).toFixed(0)}</td><td><input class="condinp" data-id="${esc(s.id)}" value="${esc(s.condition||'')}" aria-label="分组（OER / 环氧化）" style="width:74px" title="OER / 环氧化；改完按 Enter 或失焦生效，Esc 取消"></td><td style="font-size:12px" title="${esc((s.notes||[]).join('\n'))}">${esc((s.notes||[]).filter(x=>x.includes('号')).join('; '))}</td><td><button class="delspek" data-id="${esc(s.id)}" title="删除该谱（移入回收站，可撤销）" aria-label="删除 ${esc(s.name)}">×</button></td></tr>`).join('')||'<tr><td colspan=6>尚未导入</td></tr>';
    // 02 页的谱下拉与 01 谱表同步（保持当前选中项）
    const ckcur=$('ckid')?$('ckid').value:'';
    if($('ckid')){
      $('ckid').innerHTML=specs.map(s=>`<option value="${esc(s.id)}">${esc(s.name)}（${s.n}点）</option>`).join('')||'<option value="">（尚未导入谱）</option>';
      if([...$('ckid').options].some(o=>o.value===ckcur))$('ckid').value=ckcur;
      ckSyncOnChange(ckLastId===null);
    }
    fillRefitPick();updateNavProgress();
  }).catch(e=>msg($('imsg'),'读谱失败：'+e.message,true));
  const pRes=jget('/api/results').then(d=>{
    const condRank=c=>String(c||'')==='OER'?0:(String(c||'')==='环氧化'?1:2);
    const potOf=r=>Number.isFinite(Number(r.potential_V))?Number(r.potential_V):Infinity;
    results=(d.results||[]).slice().sort((a,b)=>
      condRank(a.condition)-condRank(b.condition)
      || potOf(a)-potOf(b)
      || String(a.name).localeCompare(String(b.name)));
    // 首次加载默认全不选；之后本会话新拟合出的结果自动勾选，已存在的结果保留用户选择
    results.forEach(r=>{if(!seenIds.has(r.id)){seenIds.add(r.id);if(!firstResultLoad)checkedIds.add(r.id);}});
    firstResultLoad=false;
    const alive=new Set(results.map(r=>r.id));
    [...checkedIds].forEach(id=>{if(!alive.has(id))checkedIds.delete(id);});
    [...resExpanded].forEach(id=>{if(!alive.has(id))resExpanded.delete(id);});
    $('nres').textContent=results.length;
    if($('stat-res'))$('stat-res').textContent=results.length;
    const sig=JSON.stringify(results);
    const resChanged=sig!==lastResSig;
    if(resChanged){
      lastResSig=sig;
      $('rlist').innerHTML=results.map(r=>{
        const f=r.fits.find(x=>x.model===r.chosen)||{};
        // 采纳门槛（fit_engine.ADOPT_RATIO）：chosen 只是唯一过了数值门的候选，
        // 残差比全池最优差太多时标红，别让「采纳 V-K1-ZARC」看起来像结论。
        const ad=r.adopt&&r.adopt.ok===false?r.adopt:null;
        // 两道门（fit_engine.adopt_gate）：全谱加权 Rwp 超 1.5×，**或**中段
        // （结构证据）被侧翼碾压 1.8× 而全谱几乎打平。后者的全谱比只有 1.05×，
        // 沿用「X 倍」句式会让人以为是 1.05× 越线，反而看不出是哪条判据拦的。
        const mf=ad&&ad.mid_flank;
        const adTip=ad?(ad.gate==='mid'&&mf
          ?`不可采纳：全谱加权 Rwp ${ad.rwp_w}% 与池最优 ${ad.best}% 几乎持平（${ad.ratio}×），`
           +`但中段（结构证据）${mf.mid_own}% vs ${mf.model} ${mf.mid}%，差 ${mf.mid_ratio}×`
           +`（两端差异被扩散尾/感抗吸收，中段结构仍缺，Rct/τ 不要引用）`
          :`不可采纳：加权 Rwp ${ad.rwp_w}% 是全池最优 ${ad.best}% 的 ${ad.ratio} 倍`
           +(mf?`；中段 ${mf.mid_own}% vs ${mf.model} ${mf.mid}%（差 ${mf.mid_ratio}×）`:'')
           +`（欠拟合来自结构缺失，Rct/τ 不要引用）`):'';
        // T05-T07：拟合期间谱被删/替换/改坏点时服务端标 stale，结果行必须
        // 显式过期，不能长得像当前输入的可信结果。
        const stale=r.stale?`<span class="tag r" title="${esc('过期结果：'+r.stale+'。请重新拟合')}">⏳过期</span> `:'';
        const st=(r.state&&STATE_BADGE[r.state])?r.state:'';
        const stTag=st?`<span class="tag${STATE_BADGE[st][1]}" title="${esc((r.state_label||'')+(r.state_note?'：'+r.state_note:'')+((r.unsampled_families&&r.unsampled_families.length)?'；未采样族：'+r.unsampled_families.join('/'):''))}">${st}</span> `:'';
        return `<tr data-id="${esc(r.id)}"><td><input type="checkbox" class="pickres" value="${esc(r.id)}" aria-label="勾选 ${esc(r.name)} 用于出图"${checkedIds.has(r.id)?' checked':''}></td><td>${esc(r.name)}</td><td class="num">${esc(r.potential_V??'—')}</td><td class="num">${esc(r.current_mA??'—')}</td><td>${stale}${stTag}<span class="tag${ad?' r':''}" title="${esc(adTip||modelTip(r.chosen))}">${ad?'⚠ ':''}${esc(NAME_LABEL[r.chosen]||r.chosen)}</span></td><td>${rankCell(r)}</td><td class="num">${esc(r.Rs_hf)}</td><td class="num">${esc(r.Rpol)}</td><td class="num">${esc(r.f_peak)}</td><td class="num">${f.rwp!=null?f.rwp+' / '+(f.rwp_w??'—'):'—'}</td><td class="reason"><div class="resreason${resExpanded.has(r.id)?' expanded':''}" title="${esc(r.reason||'')}">${esc(r.reason)}</div><button type="button" class="reason-toggle" aria-label="展开或收起理由全文" aria-expanded="${resExpanded.has(r.id)?'true':'false'}">${resExpanded.has(r.id)?'收起':'展开'}</button></td><td style="text-align:center"><button class="mini exone" data-id="${esc(r.id)}" title="只导出这一条谱（汇总/参数/数据点/拟合曲线，xlsx）">↓</button></td></tr>`;
      }).join('')||'<tr><td colspan=12>尚无结果，先导入并拟合</td></tr>';      renderStyleEditor();
      uniModelOptions();
      renderPlotPick();
    }
    // 删除/载入/清空/还原把结果集合改掉后，旧预览可能与当前结果不再对应：
    //   - 结果全没了：收起预览并清 lastKind（否则导航还显示已完成）；
    //   - 有结果但都不在勾选集合：收起预览，等用户重新勾选；
    //   - 仍有勾选且预览可见、结果内容变了：按当前图种重画（含刚被替换的曲线）。
    if(!results.length){
      if(lastKind)lastKind=null;
      hidePlot('尚无拟合结果：请先到 02 拟合');
    }else if(!selectedIds().length){
      hidePlot('还没有勾选出图的谱：在右侧「谱选择」勾选，或到 04「结果明细」勾选');
    }else if(resChanged && lastKind && !$('plot').classList.contains('hide')){
      show(lastKind);
    }
    setSelMsg();updateRunSummary();fillRefitPick();updateNavProgress();
    // 05 候选模型页：结果列表变了才重填下拉；页面正开着且还没数据就自动拉一次
    if($('candsel')){
      // 页面可能带 #sec-cand 直接打开：那时 goPage 比结果加载先跑，候选页
      // 会先显示「还没有结果」。结果到达后必须重试——下拉首选项变了也要重试。
      const picked=candFillSel();
      if($('sec-cand').classList.contains('on')
         &&(!candRows.length||picked!==candId))loadCand();
    }
  }).catch(e=>msg($('fmsg'),'读结果失败：'+e.message,true));
  return Promise.all([pSpec,pRes]);
}
$('drop').onclick=()=>$('file').click();
$('drop').onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();$('file').click();}};
$('drop').ondragover=e=>{e.preventDefault();$('drop').classList.add('on')};
$('drop').ondragleave=()=>$('drop').classList.remove('on');
$('drop').ondrop=e=>{e.preventDefault();$('drop').classList.remove('on');upload(e.dataTransfer.files)};
$('file').onchange=e=>{upload(e.target.files);e.target.value='';};
function upload(files){
  const list=[...files]; if(!list.length)return;
  const sign=$('sign').value;
  const phaseUnit=($('phaseunit')&&$('phaseunit').value)||'auto';
  const arr=list.map(f=>new Promise(res=>{
    const rd=new FileReader();
    rd.onload=()=>res({name:f.name,b64:String(rd.result||'').split(',')[1]||'',
                       zim_sign:sign,phase_unit:phaseUnit});
    rd.onerror=()=>res({name:f.name,error:'读取本地文件失败'});
    rd.readAsDataURL(f);
  }));
  msg($('imsg'),`解析中…（${list.length} 个文件）`);
  Promise.all(arr).then(items=>{
    const badRead=items.filter(x=>x.error);
    const okItems=items.filter(x=>!x.error);
    if(!okItems.length)
      return msg($('imsg'),'读取失败：'+badRead.map(x=>x.name+' '+x.error).join(' | '),true);
    return fetch('/api/import',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({files:okItems})})
      .then(async r=>{
        let d;
        try{d=await r.json()}catch(e){throw new Error('服务端返回异常（HTTP '+r.status+'）')}
        if(!d.ok||!Array.isArray(d.items))throw new Error(d.error||('HTTP '+r.status));
        return d;
      }).then(d=>{
        const bad=(d.items||[]).filter(x=>!x.ok);
        const perr=(d.items||[]).map(x=>x.persist_error).filter(Boolean);
        const nTot=d.items.length+badRead.length;
        const nBad=bad.length+badRead.length;
        msg($('imsg'),`成功 ${d.items.length-bad.length} / ${nTot}`
          +(bad.length?'；失败：'+bad.map(x=>x.name+' '+x.error).join(' | '):'')
          +(badRead.length?'；读取失败：'+badRead.map(x=>x.name+' '+x.error).join(' | '):'')
          +(perr.length?`；但状态保存失败，重启后会丢：${perr[0]}`:''),nBad>0||perr.length>0);
        refresh();
      });
  }).catch(e=>msg($('imsg'),'导入失败：'+e.message,true));
}
// ---------- 会话快照：谱+结果原样存到 results/*.json，删错可整包回来 ----------
function snapList(){
  return jget('/api/session/list').then(d=>{
    const cur=$('snaplist').value, fs=d.files||[];
    $('snaplist').innerHTML=fs.length
      ? fs.map(f=>`<option value="${esc(f.name)}">${esc(f.name)} · ${f.n_spectra}谱/${f.n_results}结果</option>`).join('')
      : '<option value="">（results 中尚无快照）</option>';
    if([...$('snaplist').options].some(o=>o.value===cur))$('snaplist').value=cur;
    const tip=$('snaplist');
    if(d.dir){tip.title='快照目录：'+d.dir;if(!fs.length)tip.options[0].textContent='（'+d.dir+' 中尚无快照）';}
    return fs;
  }).catch(e=>{msg($('snapmsg'),'读快照列表失败：'+e.message,true);return [];});
}
function snapStale(){return snapCap===false?'服务端是旧版本，请重跑 启动面板.bat':'';}
$('snapsave').onclick=()=>{
  const stale=snapStale();if(stale)return msg($('snapmsg'),stale,true);
  fetch('/api/session/save',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})
   .then(r=>r.json()).then(d=>{
     if(!d.ok)throw new Error(d.error||'保存失败');
     msg($('snapmsg'),`已保存 ${d.name} → ${d.path}（${d.n_spectra} 谱 / ${d.n_results} 结果，${(d.bytes/1024).toFixed(0)} KB）`);
     snapList();
   }).catch(e=>msg($('snapmsg'),'保存失败：'+e.message,true));
};
$('snapload').onclick=()=>{
  const stale=snapStale();if(stale)return msg($('snapmsg'),stale,true);
  const name=$('snaplist').value;
  if(!name)return msg($('snapmsg'),'先在 results 里存一份快照',true);
  fetch('/api/session/load',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({name:name})}).then(r=>r.json()).then(d=>{
      if(!d.ok)throw new Error(d.error||'载入失败');
      const cf=d.conflicts?`；${d.conflicts} 项 ID 冲突已另存为新谱`+(d.dropped_results?`，${d.dropped_results} 条悬空结果未载入`:''):'';
      msg($('snapmsg'),`已从 ${d.source} 恢复：${d.n_spectra} 谱（新增 ${d.new_spectra}）、${d.n_results} 结果（新增 ${d.new_results}）`+cf+(d.persist_error?`；但状态保存失败，重启后会丢：${d.persist_error}`:''),(!!d.persist_error||!!d.conflicts));
      lastSpecSig='';lastResSig='';refresh();snapList();
    }).catch(e=>msg($('snapmsg'),'载入失败：'+e.message,true));
};
$('snapupload').onclick=()=>$('snapfile').click();
$('snapfile').onchange=e=>{
  const f=e.target.files&&e.target.files[0];if(!f)return;
  const rd=new FileReader();
  rd.onerror=()=>msg($('snapmsg'),'读取本地文件失败',true);
  rd.onload=()=>{
    fetch('/api/session/load',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({content:rd.result})}).then(r=>r.json()).then(d=>{
        if(!d.ok)throw new Error(d.error||'载入失败');
        const cf=d.conflicts?`；${d.conflicts} 项 ID 冲突已另存为新谱`+(d.dropped_results?`，${d.dropped_results} 条悬空结果未载入`:''):'';
        msg($('snapmsg'),`已从文件恢复：${d.n_spectra} 谱、${d.n_results} 结果`+cf+(d.persist_error?`；但状态保存失败，重启后会丢：${d.persist_error}`:''),(!!d.persist_error||!!d.conflicts));
        lastSpecSig='';lastResSig='';refresh();snapList();
      }).catch(e=>msg($('snapmsg'),'载入失败：'+e.message,true));
  };
  rd.readAsText(f);
  e.target.value='';
};
function submitFit(idsOverride){
  if(curJob)return msg($('fmsg'),'已有拟合任务在运行；等它完成，或先点「取消拟合」',true);
  const chosen=[...$('models').selectedOptions].map(o=>o.value);
  const custom=$('customspec').value.trim();
  if(!chosen.length && !custom)return msg($('fmsg'),'请至少选一个电路，或填一条自定义电路',true);
  const done=new Set(results.map(r=>r.id));
  const ids=idsOverride || specs
    .filter(s=>!$('onlynew').checked || !done.has(s.id))
    .map(s=>s.id);
  if(!ids.length)return msg($('fmsg'),'没有待拟合的谱；取消“只拟合未出结果”可重算全部',true);
  msg($('fmsg'),`提交 ${ids.length} 条…`);
  const engine='ls';
  const bayes={sigma:$('bayessig')?$('bayessig').value:'modulus'};
  fetch('/api/fit',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({ids:ids,models:chosen,n_starts:+$('nstart').value,
      auto:$('auto').checked,allow_extrapolate:$('allowextra').checked,
      engine:engine,bayes:bayes,
      custom:custom,custom_adv:$('customadv').checked})})
  .then(async r=>{
    let d; try{d=await r.json()}catch(e){throw new Error('服务端返回异常（HTTP '+r.status+'）')}
    if(!d.ok)throw new Error(d.error||('HTTP '+r.status));
    return d;
  }).then(d=>{
    curJob=d.id; fitPollErr=0; setFitBusy(true);
    // 服务端跳过了自定义电路（串不完整 / 参数过多）时要明说：这条串是用户
    // 自己填的，静默丢掉等于让他以为它跑了。用警告色，别和「整批失败」的红字混了。
    if(d.warn){$('fmsg').className='msg warn';$('fmsg').textContent='⚠ '+d.warn;}
    else msg($('fmsg'),'拟合中…');
    startFit(engine); poll(d.id);
  }).catch(e=>{
    setFitBusy(false);curJob=null;
    msg($('fmsg'),'提交拟合失败：'+e.message,true);
  });
}
// 取消正在跑的拟合：服务端在当前这条谱跑完后停止，已完成的结果保留
$('fitcancel').onclick=()=>{
  if(!curJob)return;
  const id=curJob;
  fetch('/api/job/cancel',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id:id})})
   .then(async r=>{
     let d; try{d=await r.json()}catch(e){throw new Error('服务端返回异常（HTTP '+r.status+'）')}
     if(!d.ok)throw new Error(d.error||'取消失败');
     return d;
   }).then(d=>{
     msg($('fmsg'),d.note||'已请求取消：当前这条谱结束后停止');
     if($('progtxt')&&d.job&&d.job.state!=='cancelled'&&d.job.state!=='done')
       $('progtxt').textContent='正在取消：当前谱跑完后停止…';
   }).catch(e=>msg($('fmsg'),'取消请求失败：'+e.message,true));
};
$('fit').onclick=()=>submitFit();
$('refit').onclick=()=>{
  const ids=selectedIds();
  if(!ids.length)return msg($('fmsg'),'请先在结果表勾选要重拟合的谱',true);
  submitFit(ids);
};
// 只重算一条：两个入口共用（02 拟合卡的「重拟合这一条」、KK 卡的「重拟合这条」）
function refitOne(id,label){
  if(!id)return msg($('fmsg'),'先选一条谱',true);
  const name=label||id;
  if(results.some(r=>r.id===id)
     && !confirm(`「${name}」已有结果，重拟合会覆盖（含采纳模型与判据）。继续？`))return;
  submitFit([id]);
}
// 02 页：只重算下拉里选中的那一条（不看「只拟合未出结果的谱」）
$('refitone').onclick=()=>{
  const el=$('refitid');
  refitOne(el.value,(el.selectedOptions[0]||{}).textContent||'');
};
if($('ckrefit'))$('ckrefit').onclick=()=>{
  const el=$('ckid');
  refitOne(el.value,(el.selectedOptions[0]||{}).textContent||'');
};
$('selall').onclick=()=>{
  const all=results.length>0 && results.every(r=>checkedIds.has(r.id));
  results.forEach(r=>all?checkedIds.delete(r.id):checkedIds.add(r.id));
  syncPickUI();
  setSelMsg();
  uniModelOptions();
  if(lastKind)show(lastKind);
};
// 03 页谱选择：与 04 明细表共用同一份 checkedIds
$('plotpick').addEventListener('change',e=>{
  if(!e.target.classList.contains('pickplot'))return;
  e.target.checked?checkedIds.add(e.target.value):checkedIds.delete(e.target.value);
  syncPickUI();setSelMsg();uniModelOptions();
  if(lastKind)show(lastKind);
});
$('pickall').onclick=()=>{
  results.forEach(r=>checkedIds.add(r.id));
  syncPickUI();setSelMsg();uniModelOptions();
  if(lastKind)show(lastKind);
};
$('picknone').onclick=()=>{
  checkedIds.clear();syncPickUI();setSelMsg();uniModelOptions();
  hidePlot('未勾选任何谱');
};
// 拟合进度：服务端报真值（/api/job 的 done + sub），前端只做平滑插值。
// 旧版是「完成条数 + 一条固定节拍的假爬升」：LS 档 400 ms 涨 0.5%（72 s 才到
// 90%）、bmdrt 档 900 ms 涨 0.18%，单条谱跑十几秒时进度条几乎不动，看着像
// 卡死。现在 sub 由拟合线程每跑完一个起点就写一次，进度条跟着真实计算走；
// 贝叶斯/bmdrt 全自动档没有起点循环可挂，退回按时间兜底（见 fitEaseTick）。
let fitPct=0, fitTarget=0, fitEase=null, fitCap=100, fitLastMove=0;
let curJob=null, fitPollErr=0;
function setFitBusy(on){
  if($('fit'))$('fit').disabled=!!on;
  if($('fitcancel'))$('fitcancel').disabled=!on;
}
function setFitBar(p){
  fitPct=Math.max(0,Math.min(100,p));
  $('prog').style.width=fitPct.toFixed(1)+'%';
  $('progpct').textContent=fitPct.toFixed(0)+'%';
}
// 80 ms 一次缓动：轮询 200 ms 之间的空档由它补平，视觉上连续且永远追真值。
// 只有服务端 1.2 s 没动过（排队中、或该引擎不报子进度）才允许缓慢爬升，
// 且封顶在当前这条谱的 92%——绝不越过它去假装下一条已经开始。
function fitEaseTick(){
  if(Date.now()-fitLastMove>1200&&fitPct<fitCap)
    fitTarget=Math.min(fitCap,fitTarget+0.6);
  const d=fitTarget-fitPct;
  if(Math.abs(d)<0.05){if(d>0)setFitBar(fitTarget);return;}
  setFitBar(fitPct+d*0.25);
}
function startFit(engine){
  clearInterval(fitEase);
  const slow=String(engine||'').startsWith('bmdrt');
  fitTarget=0;fitCap=100;fitPct=0;setFitBar(0);
  fitLastMove=Date.now();
  $('progtxt').textContent=slow
    ?'bmdrt 全自动拟合中…（K 扫描 + 贝叶斯，较慢）'
    :'拟合中…（准备候选）';
  fitEase=setInterval(fitEaseTick,80);
}
function stopFit(){
  clearInterval(fitEase);fitEase=null;
}
function poll(id){
  if(curJob!==id)return;
  fetch('/api/job?id='+encodeURIComponent(id)).then(r=>{
    if(!r.ok)throw new Error('HTTP '+r.status);
    return r.json();
  }).then(d=>{
    if(curJob!==id)return;
    fitPollErr=0;
    if(!d.ok||!d.job)throw new Error('任务记录不存在（可能服务已重启）');
    const j=d.job;
    const tot=Math.max(j.total||1,1);
    const sub=Math.min(Math.max(+j.sub||0,0),1);
    // 总进度 = (已完成条数 + 当前条内部比例) / 总条数；只前进不倒退
    fitTarget=Math.max(fitTarget,
      Math.min(100,100*((j.done||0)+sub)/tot));
    fitCap=100*((j.done||0)+0.92)/tot;
    fitLastMove=Date.now();
    if(j.state==='done'){
      stopFit();curJob=null;setFitBusy(false);fitTarget=100;setFitBar(100);
      $('progtxt').textContent=`完成 ${j.done}/${j.total} 条`;
      msg($('fmsg'),`完成 ${j.done} 条`+((j.errors||[]).length?'；错误：'+j.errors.join(' | '):''),(j.errors||[]).length>0);
      $('st').textContent='就绪';
      // 拟合完直接跳到结果与出图，把 Nyquist 预览画出来，不用再手动点
      refresh().then(()=>{
        goPage('sec-plot');
        if(selectedIds().length)show('compare');
      });
      return;
    }
    if(j.state==='cancelled'){
      stopFit();curJob=null;setFitBusy(false);
      $('progtxt').textContent=`已取消（完成 ${j.done}/${j.total} 条）`;
      msg($('fmsg'),`已取消：完成 ${j.done}/${j.total} 条`+((j.errors||[]).length?'；'+j.errors.join(' | '):''),true);
      $('st').textContent='就绪';
      refresh();return;
    }
    if(j.state==='error'){
      stopFit();curJob=null;setFitBusy(false);
      $('progtxt').textContent='拟合失败';
      msg($('fmsg'),'失败：'+(j.errors||[]).join(' | '),true);$('st').textContent='就绪';return;
    }
    // 文案带当前候选与起点：能看出是「在跑」还是「真卡了」
    let t=`拟合中 ${j.done||0}/${tot} 条`;
    if(j.cur_model)t+=` · ${j.cur_model}`;
    if(j.cur_starts)t+=` · 起点 ${j.cur_start}/${j.cur_starts}`;
    $('progtxt').textContent=t;
    $('st').textContent='拟合中 '+(j.done||0)+'/'+tot;
    setTimeout(()=>poll(id),200);
  }).catch(e=>{
    if(curJob!==id)return;
    fitPollErr++;
    if(fitPollErr<=3){setTimeout(()=>poll(id),700);return;}
    stopFit();curJob=null;setFitBusy(false);
    msg($('fmsg'),'读取拟合进度失败：'+e.message+'（后台任务可能仍在运行，稍后会自动刷新结果）',true);
    $('st').textContent='就绪';
    refresh();
  });
}
$('clear').onclick=()=>{
  if(!specs.length&&!results.length)return msg($('imsg'),'当前没有谱或结果可清空',true);
  if(!confirm(`清空全部 ${specs.length} 条谱和 ${results.length} 条结果？\n会先移入回收站（上限 50 条），可在 01 页「回收站」或「撤销删除」放回。`))return;
  fetch('/api/clear',{method:'POST'}).then(r=>r.json()).then(d=>{
    if(!d.ok)return msg($('imsg'),d.error||'清空失败',true);
    lastDeleted='__all__'; $('undodel').classList.remove('hide');
    const _n=d.removed??0, _keep=d.trash_n??_n, _cap=d.trash_cap??50;
    // T11：回收站有上限，"可全部放回"只在没超限时成立；超了要当场说清能放回几条。
    const _scope=(_n<=_keep)?`可一次放回全部 ${_n} 条`
      :`只能放回最近 ${_keep} 条（回收站上限 ${_cap} 条，更早的 ${_n-_keep} 条已丢弃）`;
    msg($('imsg'),`已清空 ${_n} 条；点「撤销删除」或到「回收站」逐条恢复，${_scope}`+(d.persist_error?`；但状态保存失败，重启后会丢：${d.persist_error}`:''),!!d.persist_error);
    checkedIds.clear();seenIds.clear();
    if(curJob){
      fetch('/api/job/cancel',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({id:curJob})}).catch(()=>{});
      stopFit();curJob=null;setFitBusy(false);
    }
    lastSpecSig='';lastResSig='';
    fitTarget=0;setFitBar(0);$('progtxt').textContent='就绪';
    lastKind=null;
    hidePlot('尚无拟合结果：请先到 02 拟合');
    updateNavProgress();
    refresh();
  }).catch(e=>msg($('imsg'),'清空失败：'+e.message,true));
};
// ---- 导出：范围 / 内容 / 格式 / 表头 ----
// 设计口径：默认给「汇总+参数+实测点+拟合曲线」四张表——这是复核拟合最常用的一组；
// DRT/KK 要重算，默认不勾，避免一条命令等半分钟。数据点带 masked 列而不是删行。
let exOnly=null, exCap=null, lastFocusEl=null;
const EX_DEFAULT=['nyquist','bode','resid','params','summary'];
function exPrefs(){try{return JSON.parse(localStorage.getItem('eis_export_pref')||'{}')||{};}catch(e){return {}}}
function exSavePrefs(){
  const w=[...document.querySelectorAll('#exwhat input:checked')].map(x=>x.value);
  const f=(document.querySelector('input[name=exfmt]:checked')||{}).value||'xlsx';
  localStorage.setItem('eis_export_pref',JSON.stringify({what:w,fmt:f,
    header:$('exheader').checked,fitall:$('exfitall').checked,
    fitmodel:($('exfitmodel').value||'').trim()}));
}
function exRange(){
  if(exOnly)return exOnly;
  const v=(document.querySelector('input[name=exrange]:checked')||{}).value;
  return v==='all'?results.map(r=>r.id):selectedIds();
}
function exFitModel(){return ($('exfitmodel').value||'').trim();}
function exHasModel(r,m){
  return !!(r.zfits&&m in r.zfits)||(r.fits||[]).some(f=>f.model===m);
}
function exRows(){
  const set=new Set(exRange());
  const rs=results.filter(r=>set.has(r.id));
  const what=[...document.querySelectorAll('#exwhat input:checked')].map(x=>x.value);
  const nPt=id=>{const s=specs.find(x=>x.id===id);return s?s.n:0;};
  const fm=exFitModel();
  const hasFit=r=>!fm||exHasModel(r,fm);
  let rows=0;
  const nFit=r=>fm?(hasFit(r)?1:0)
    :($('exfitall').checked?(r.fits||[]).length||1:1);
  if(what.includes('summary'))rows+=rs.length;
  if(what.includes('params'))rows+=rs.reduce((a,r)=>a+(r.fits||[]).length,0);
  if(what.includes('nyquist'))rows+=rs.reduce((a,r)=>a+nPt(r.id)+1200*nFit(r),0);
  if(what.includes('bode'))rows+=rs.reduce((a,r)=>a+nPt(r.id)+1200*nFit(r),0);
  if(what.includes('resid'))rows+=rs.reduce((a,r)=>a+(hasFit(r)?nPt(r.id):0),0);
  if(what.includes('rpol'))rows+=rs.length;
  if(what.includes('drt'))rows+=rs.reduce((a,r)=>a+nPt(r.id)*10,0);
  if(what.includes('peaks'))rows+=rs.length*3;
  if(what.includes('kk'))rows+=rs.reduce((a,r)=>a+nPt(r.id)*2,0);
  return {n:rs.length,rows,what,fm,rs,hasFit};
}
function exCalc(){
  const {n,rows,what,fm,rs,hasFit}=exRows();
  const nfile=what.includes('nyquist')||what.includes('bode')||what.includes('kk');
  $('exfithint').textContent=fm
    ? `指定 ${fm}：${rs.filter(hasFit).length}/${n} 条谱有这条曲线，其余只导实测点。`
    : '指定模型后与「拟合线含全部候选」互斥；没有该模型的谱不导拟合线。';
  $('exsum').innerHTML=what.length
    ? `将导出 <b>${n}</b> 条谱、<b>${what.length}</b> 个图项，约 <b>${rows.toLocaleString()}</b> 行。`+
      (nfile?`<br>按图分文件夹，每条谱、每张图各一个文件（实测点 / 拟合线分开），第一列 X、其余列 Y，可直接拖进 Origin。`
             :`<br>多谱汇总在一张表里，用 sample 列区分。`)
      +(fm?`<br>拟合线固定用 <b>${esc(fm)}</b>；自动选模口径不再生效。`:'')
    : '还没选内容：至少勾一张表。';
  $('exgo').disabled=!what.length||!n;
  if(exOnly)$('exonly').textContent='仅本条';
}
function exOpen(only,preset){
  exOnly=only||null;
  const p=exPrefs();
  $('exnsel').textContent=exOnly?exOnly.length:selectedIds().length;
  $('exnall').textContent=results.length;
  document.querySelectorAll('input[name=exrange]').forEach(el=>{
    el.disabled=!!exOnly; el.checked=el.value==='sel';
  });
  $('exonly').textContent=exOnly?'仅本条':'';
  const legacy={data:'nyquist',spec:'nyquist',fit:'nyquist'};
  const want=(preset||p.what||EX_DEFAULT).map(w=>legacy[w]||w);
  document.querySelectorAll('#exwhat input').forEach(el=>{el.checked=want.includes(el.value);});
  const fmt=p.fmt||'xlsx';
  document.querySelectorAll('input[name=exfmt]').forEach(el=>{el.checked=el.value===fmt;});
  $('exheader').checked=p.header!==false;
  $('exfitall').checked=!!p.fitall;
  $('exfitmodel').value=p.fitmodel||'';
  const cand=[...new Set(results.flatMap(r=>(r.fits||[]).map(f=>f.model)))].sort();
  $('exfitmodels').innerHTML=cand.map(m=>`<option value="${esc(m)}"></option>`).join('');
  msg($('exmsg'),'');
  lastFocusEl=document.activeElement;
  $('exmask').classList.remove('hide');
  exCalc();
  $('exclose').focus();
}
function exClose(){
  $('exmask').classList.add('hide');exOnly=null;
  if(lastFocusEl&&lastFocusEl.focus)lastFocusEl.focus();
  lastFocusEl=null;
}
$('exmask').addEventListener('keydown',e=>{
  if(e.key!=='Tab')return;
  const f=[...$('exmask').querySelectorAll('button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),a[href]')];
  if(!f.length)return;
  const first=f[0],last=f[f.length-1];
  if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}
  else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}
});
function exQuery(){
  const ids=exRange();
  const what=[...document.querySelectorAll('#exwhat input:checked')].map(x=>x.value);
  const fmt=(document.querySelector('input[name=exfmt]:checked')||{}).value||'xlsx';
  const p=new URLSearchParams();
  p.set('ids',ids.join('|'));
  p.set('what',what.join(','));
  p.set('fmt',fmt);
  p.set('header',$('exheader').checked?'1':'0');
  const fm=exFitModel();
  p.set('model',fm);
  // 指定模型与「全部候选」互斥：填了模型就只导这一条
  p.set('fitall',(!fm&&$('exfitall').checked)?'1':'0');
  // DRT 与 03 页同一组参数：导出的曲线就是屏幕上那条
  ['drtmodel','drtgrid','drtlmode','drtlambda','drtshape','drtfastdec','drtslowdec','drtcvk'].forEach(k=>{
    if($(k))p.set(k,$(k).value);
  });
  if($('drtorder'))p.set('order',$('drtorder').value);
  if($('drtL'))p.set('drtL',$('drtL').checked?'1':'0');
  if($('drtcvrobust'))p.set('drtcvrobust',$('drtcvrobust').checked?'1':'0');
  return {url:'/api/export?'+p.toString(),fmt};
}
function exGo(){
  if(exCap===false){msg($('exmsg'),'服务端是旧版本，请重跑 启动面板.bat',true);return;}
  const {url,fmt}=exQuery();
  const btn=$('exgo'); btn.disabled=true;
  msg($('exmsg'),'生成中…（DRT/KK 要重算，多条谱可能要几十秒）');
  exSavePrefs();
  fetch(url).then(async r=>{
    const ct=r.headers.get('Content-Type')||'';
    if(!r.ok||ct.includes('application/json')){
      let t=await r.text();
      try{const j=JSON.parse(t);t=j.error||t;}catch(e){}
      throw new Error(t||('HTTP '+r.status));
    }
    return r.blob();
  }).then(b=>{
    const d=new Date(), pad=n=>String(n).padStart(2,'0');
    const name='EIS_export_'+d.getFullYear()+pad(d.getMonth()+1)+pad(d.getDate())
      +'_'+pad(d.getHours())+pad(d.getMinutes())+'.'+fmt;
    const a=document.createElement('a');
    a.href=URL.createObjectURL(b); a.download=name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(()=>URL.revokeObjectURL(a.href),4000);
    msg($('exmsg'),`已导出 ${name}（${(b.size/1024).toFixed(0)} KB）`);
    setTimeout(exClose,900);
  }).catch(e=>msg($('exmsg'),'导出失败：'+e.message,true))
    .finally(()=>{btn.disabled=false;});
}
$('csv').onclick=()=>exOpen(null);


$('exclose').onclick=exClose;
$('excancel').onclick=exClose;
$('exgo').onclick=exGo;
$('exmask').addEventListener('click',e=>{if(e.target===$('exmask'))exClose();});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&!$('exmask').classList.contains('hide'))exClose();
});
document.querySelectorAll('#exwhat input,#exheader,#exfitall,input[name=exrange]')
  .forEach(el=>el.addEventListener('change',exCalc));
$('exfitmodel').addEventListener('input',exCalc);
$('exfitclear').onclick=()=>{$('exfitmodel').value='';exCalc();$('exfitmodel').focus();};
$('rlist').addEventListener('click',e=>{
  const t=e.target.closest('.reason-toggle');
  if(t){
    const tr=t.closest('tr[data-id]');if(!tr)return;
    const id=tr.dataset.id, box=t.previousElementSibling;
    const open=box.classList.toggle('expanded');
    t.textContent=open?'收起':'展开';
    t.setAttribute('aria-expanded',open?'true':'false');
    if(open)resExpanded.add(id);else resExpanded.delete(id);
    return;
  }
  const b=e.target.closest('.exone'); if(!b)return;
  exOpen([b.dataset.id]);
});
if($('peakcsv'))$('peakcsv').onclick=()=>exOpen(null,['peaks']);
if($('ckcsv'))$('ckcsv').onclick=()=>{
  const id=$('ckid')?$('ckid').value:'';
  if(!id){ckMsg('先选一条谱',true);return;}
  exOpen([id],['kk']);
};
$('dedup').onclick=()=>{
  fetch('/api/dedup',{method:'POST'}).then(r=>r.json()).then(d=>{
    if(!d.ok)return msg($('imsg'),d.error||'去重失败',true);
    const _n=d.removed??0;
    if(_n){ lastDeleted='__all__'; $('undodel').classList.remove('hide'); }
    msg($('imsg'),`已去除重复谱 ${_n} 条（已移入回收站，可点「撤销删除」或到「回收站」放回）`+(d.persist_error?`；但状态保存失败，重启后会丢：${d.persist_error}`:''),!!d.persist_error);
    lastSpecSig='';lastResSig='';
    refresh();
  }).catch(e=>msg($('imsg'),'去重失败：'+e.message,true));
};
$('slist').addEventListener('click',e=>{
  // 点文件名 → 左栏「原始数据点」读入这条谱
  const nm=e.target.closest('.spekname');
  if(nm){loadPoints(nm.dataset.id);return;}
  // 坏点不再在谱表里改（02 拟合与 KK 页统一处理），这里只剩删除
  if(!e.target.classList.contains('delspek'))return;
  const id=e.target.dataset.id;
  fetch('/api/remove',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id:id})}).then(r=>r.json()).then(d=>{
      if(!d.ok)return msg($('imsg'),d.error||'删除失败',true);
      lastDeleted=id; $('undodel').classList.remove('hide');
      msg($('imsg'),`已删除 ${id}；点「撤销删除」可放回（谱和结果一起）`+(d.persist_error?`；但状态保存失败，重启后会丢：${d.persist_error}`:''),!!d.persist_error);
      checkedIds.delete(id); seenIds.delete(id);
      if(ptId===id){ptId=null;$('ptbody').innerHTML='<tr><td colspan="5" style="color:var(--mut);font-size:12px">（未选择谱）</td></tr>';$('ptn').textContent='—';$('ptsrc').textContent='点右侧「已导入谱」里的文件名，把它的点读进来。数值可直接改，改完点「应用到该谱」或「另存为新谱」。';$('ptapply').disabled=$('ptrevert').disabled=$('ptnew').disabled=$('ptadd').disabled=true;}
      refresh();
    }).catch(e=>msg($('imsg'),'删除失败：'+e.message,true));
});
$('undodel').onclick=()=>{
  if(!lastDeleted)return;
  const all=lastDeleted==='__all__';
  fetch('/api/restore',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(all?{all:true}:{id:lastDeleted})}).then(r=>r.json()).then(d=>{
      if(!d.ok)throw new Error(d.error||'恢复失败');
      const _got=(d.restored??'');
      const _lost=(d.trash_dropped>0)?`；回收站上限 ${d.trash_cap??50} 条，更早的 ${d.trash_dropped} 条已丢弃，无法恢复`:'';
      const _extra=(d.renamed?`；${d.renamed} 条因 ID 冲突改名另存`:'')+(d.skipped?`；跳过 ${d.skipped} 条损坏条目`:'');
      msg($('imsg'),`已撤销删除：${_got} 条谱和结果已放回${_extra}${_lost}`+(d.persist_error?`；但状态保存失败，重启后会丢：${d.persist_error}`:''),!!d.persist_error||!!_lost);
      lastDeleted=null; $('undodel').classList.add('hide');
      lastSpecSig='';lastResSig='';
      refresh();
    }).catch(e=>msg($('imsg'),'撤销失败：'+e.message,true));
};
// ---- 回收站对话框：逐条/全部恢复（比「撤销删除」多保留了更早的删除） ----
function trapTab(mask){
  mask.addEventListener('keydown',e=>{
    if(e.key!=='Tab')return;
    const f=[...mask.querySelectorAll('button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),a[href]')];
    if(!f.length)return;
    const first=f[0],last=f[f.length-1];
    if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}
    else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}
  });
}
function trashPaint(rows,cap,dropped){
  const tb=$('trashrows');
  tb.innerHTML=rows.length?rows.map(r=>
    `<tr><td>${esc(r.name)}${r.valid?'':' <span class="tag r" title="条目结构损坏，无法恢复">损坏</span>'}</td>`
    +`<td>${r.n}</td><td>${r.has_result?'有':'—'}</td>`
    +`<td style="font-size:11.5px;color:var(--mut)">${esc(r.at||'—')}</td>`
    +`<td><button type="button" class="mini trashrestore" data-id="${esc(r.id)}"${r.valid?'':' disabled'}>恢复</button></td></tr>`).join('')
    :'<tr><td colspan="5" style="color:var(--mut)">回收站是空的</td></tr>';
  $('trashinfo').textContent=`共 ${rows.length} / ${cap} 条`+(dropped?`；上限挤掉 ${dropped} 条`:'');
  $('trashall').disabled=!rows.some(r=>r.valid);
}
function trashLoad(){
  $('trashrows').innerHTML='<tr><td colspan="5" style="color:var(--mut)">加载中…</td></tr>';
  msg($('trashmsg'),'');
  fetch('/api/trash').then(async r=>{
    let d; try{d=await r.json()}catch(e){throw new Error('服务端返回异常（HTTP '+r.status+'）')}
    if(!r.ok||!d.ok)throw new Error(d.error||('HTTP '+r.status));
    return d;
  }).then(d=>trashPaint(d.rows||[],d.cap??50,d.dropped??0))
    .catch(e=>{ $('trashrows').innerHTML=''; msg($('trashmsg'),'读取回收站失败：'+e.message,true);});
}
function trashOpen(){ $('trashmask').classList.remove('hide'); $('trashclose').focus(); trashLoad(); }
function trashClose(){ $('trashmask').classList.add('hide'); }
$('trashbtn').onclick=trashOpen;
$('trashclose').onclick=trashClose;$('trashdone').onclick=trashClose;
$('trashmask').addEventListener('click',e=>{if(e.target===$('trashmask'))trashClose();});
trapTab($('trashmask'));
$('trashrows').addEventListener('click',e=>{
  const b=e.target.closest('.trashrestore'); if(!b)return;
  msg($('trashmsg'),'正在恢复…');
  fetch('/api/restore',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id:b.dataset.id})}).then(async r=>{
      let d; try{d=await r.json()}catch(e){throw new Error('服务端返回异常（HTTP '+r.status+'）')}
      if(!d.ok)throw new Error(d.error||'恢复失败');
      return d;
    }).then(d=>{
      const note=d.renamed?`；原 ID 仍存在，已改名存为 ${d.id}`:'';
      msg($('trashmsg'),`已恢复 ${d.restored||1} 条${note}`+(d.persist_error?`；但状态保存失败：${d.persist_error}`:''),!!d.persist_error);
      lastDeleted=null;$('undodel').classList.add('hide');
      lastSpecSig='';lastResSig='';
      trashLoad();refresh();
    }).catch(e=>msg($('trashmsg'),'恢复失败：'+e.message,true));
});
$('trashall').onclick=()=>{
  msg($('trashmsg'),'正在恢复全部…');
  fetch('/api/restore',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({all:true})}).then(async r=>{
      let d; try{d=await r.json()}catch(e){throw new Error('服务端返回异常（HTTP '+r.status+'）')}
      if(!d.ok)throw new Error(d.error||'恢复失败');
      return d;
    }).then(d=>{
      msg($('trashmsg'),`已恢复 ${d.restored??0} 条`
        +(d.renamed?`（${d.renamed} 条因 ID 冲突改名）`:'')
        +((d.skipped||0)?`，跳过 ${d.skipped} 条损坏条目`:'')
        +(d.persist_error?`；但状态保存失败：${d.persist_error}`:''),!!d.persist_error);
      lastDeleted=null;$('undodel').classList.add('hide');
      lastSpecSig='';lastResSig='';
      trashLoad();refresh();
    }).catch(e=>msg($('trashmsg'),'恢复失败：'+e.message,true));
};
// ---- 关于对话框：版本 / 服务端握手 / 数据目录 / 能力位 ----
function aboutOpen(){
  $('aboutrev').textContent='服务端信息读取中…';
  $('aboutdirs').textContent='';
  msg($('aboutmsg'),'');
  $('aboutmask').classList.remove('hide');
  $('aboutclose').focus();
  Promise.all([
    fetch('/api/health').then(r=>r.json()).catch(()=>null),
    fetch('/api/session/list').then(r=>r.json()).catch(()=>null),
  ]).then(([h,d])=>{
    if(h&&h.ok){
      $('aboutrev').textContent='服务端 '+h.rev+(h.stale?'（代码已更新，重启面板后生效）':'')
        +' · 能力位 '+Object.keys(h.caps||{}).length+' 项'
        +' · 运行状态'+(h.stale?'⚠ 需重启':'正常');
    }else $('aboutrev').textContent='服务端信息读取失败';
    const dirs=[];
    if(h&&h.paths){
      if(h.paths.data)dirs.push('数据目录：'+h.paths.data);
      if(h.paths.results)dirs.push('快照目录：'+h.paths.results);
    }else if(d&&d.dir)dirs.push('快照目录：'+d.dir);
    $('aboutdirs').textContent=dirs.join('　');
  });
}
function aboutClose(){ $('aboutmask').classList.add('hide'); }
$('aboutclose').onclick=aboutClose;$('aboutok').onclick=aboutClose;
$('aboutmask').addEventListener('click',e=>{if(e.target===$('aboutmask'))aboutClose();});
trapTab($('aboutmask'));
document.addEventListener('keydown',e=>{
  if(e.key!=='Escape')return;
  if(!$('aboutmask').classList.contains('hide')){aboutClose();return;}
  if(!$('trashmask').classList.contains('hide'))trashClose();
});
$('slist').addEventListener('focusin',e=>{
  if(e.target.classList.contains('condinp'))e.target.dataset.prev=e.target.value;
});
$('slist').addEventListener('keydown',e=>{
  if(!e.target.classList.contains('condinp'))return;
  if(e.key==='Enter'){e.preventDefault();e.target.blur();}
  else if(e.key==='Escape'){e.target.value=e.target.dataset.prev||'';e.target.blur();}
});
$('slist').addEventListener('change',e=>{
  if(!e.target.classList.contains('condinp'))return;
  const id=e.target.dataset.id, condition=e.target.value.trim();
  fetch('/api/set_condition',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id:id,condition:condition})}).then(r=>r.json()).then(d=>{
      if(!d.ok){msg($('imsg'),d.error||'组名设置失败',true);}
      else if(d.condition!==condition)msg($('imsg'),`组名已归一为「${d.condition}」`);
      else if(d.persist_error)msg($('imsg'),`组名已保存，但状态保存失败，重启后会丢：${d.persist_error}`,true);
      else msg($('imsg'),`已设置分组：${d.condition}`);
      lastSpecSig='';lastResSig='';
      refresh();
    }).catch(e=>msg($('imsg'),'设置组名失败：'+e.message,true));
});
$('rlist').addEventListener('change',e=>{
  if(!e.target.classList.contains('pickres'))return;
  e.target.checked?checkedIds.add(e.target.value):checkedIds.delete(e.target.value);
  syncPickUI();setSelMsg();
  uniModelOptions();
  if(lastKind)show(lastKind);
});
// 「数据」下拉不只是在改样式：切换它时把这条谱设为唯一出图对象，
// 否则下面的预览还停在原来勾选的谱上，看着像没生效。
$('styleid').onchange=()=>{
  // 零勾选或只勾一条时：切到谁就勾谁，图立刻能出来。
  // 已勾多条时：只用于选"改哪条谱的样式"，不动勾选集合（对比图不受影响）。
  if(selectedIds().length<=1 && $('styleid').value){
    checkedIds.clear();checkedIds.add($('styleid').value);
    syncPickUI();setSelMsg();uniModelOptions();
  }
  loadStyleEditor();
  if(lastKind && !$('plot').classList.contains('hide'))show(lastKind);
};
['style_color','style_ms','style_lw','style_marker','style_model','style_ls_ny','style_ls_drt','style_hide']
  .forEach(id=>$(id).onchange=()=>{
    writeStyleEditor();
    if(lastKind && !$('plot').classList.contains('hide'))show(lastKind);
  });
// 绘图选项实时重绘：数据点/拟合开关、DRT 阶/α、图标题、标题 X/Y、图例改名
// （此前这些控件没有绑定事件，改完必须再点一次绘图按钮才生效）
const DEBOUNCE=(fn,ms)=>{let t;return()=>{clearTimeout(t);t=setTimeout(fn,ms);};};
const redrawSoon=DEBOUNCE(()=>{if(lastKind&&!$('plot').classList.contains('hide'))show(lastKind);},250);
['showdata','showfit','cirval','drtorder','plottitle','legendx','legendy',
 'drtmodel','drtgrid','drtlmode','drtlambda','drtshape','drtL','drtnoclip','drtsmooth']
  .forEach(id=>{
    const el=$(id);
    if(!el)return;
    const ev=(el.tagName==='INPUT'&&el.type==='number')?'input':'change';
    el.addEventListener(ev,redrawSoon);
    el.addEventListener('input',redrawSoon);
  });
// 全局出图样式已按用户要求固化为服务端默认（figstyle._SCREEN）：
// 字号 12 / 刻度朝外 / 四边框 / 次刻度开 / 网格关 / 图例透明·字号 9.5·描边自动。
// 前端不再下发 style JSON，也不再往 localStorage 存这套参数。
// λ 方法切换：仅手动档启用 λ 输入框
function syncDrtControls(){
  const pwl=$('drtmodel').value==='pwl';
  $('drtlambda').disabled=$('drtlmode').value!=='manual';
  // PWL 无 FWHM 系数；节点支持 pyDRTtools / padded，extended 是 RBF 专用
  $('drtshape').disabled=pwl;
  const ex=$('drtgrid').querySelector('option[value=extended]');
  if(ex)ex.disabled=pwl;
  if(pwl&&$('drtgrid').value==='extended')$('drtgrid').value='pyDRTtools';
  $('drtshape').title=pwl?'分段线性基没有 FWHM 系数（Gaussian 专用）'
                        :'Gaussian RBF 的 FWHM = 系数 × 2Δlnτ';
  $('drtgrid').title=pwl?'PWL 支持 pyDRTtools（τ=1/f）与 padded（两端补点）；extended 仅 Gaussian'
                       :'pyDRTtools：每个频点一个 RBF 中心（τ=1/f）；padded：两端补中心；extended：固定 81 点 log 网格';
}
$('drtlmode').addEventListener('change',syncDrtControls);
$('drtmodel').addEventListener('change',syncDrtControls);
syncDrtControls();
$('style_apply_all').onclick=()=>{
  // 只统一形态，不写颜色：以前这里连 color 一起写，结果所有谱都被钉成同一色，
  // 换配色板也失效。颜色由「清色」按钮撤销覆盖后交给配色板按谱分配。
  const v={ms:parseFloat($('style_ms').value), lw:parseFloat($('style_lw').value),
           marker:$('style_marker').value,
           ls_ny:$('style_ls_ny').value, ls_drt:$('style_ls_drt').value};
  if(!isFinite(v.ms))delete v.ms;
  if(!isFinite(v.lw))delete v.lw;
  results.forEach(r=>{
    const st=Object.assign({},styleMap[r.id],v);
    if(!isFinite(v.ms))delete st.ms;
    if(!isFinite(v.lw))delete st.lw;
    styleMap[r.id]=st;
  });
  saveStyles();
  msg($('stylemsg'),`已应用到 ${results.length} 条谱`);
  if(lastKind && !$('plot').classList.contains('hide'))show(lastKind);
};
$('color_clear_all').onclick=()=>{
  // 只删颜色覆盖，保留点形/线宽等逐条设置：这样换配色板立刻生效
  let n=0;
  results.forEach(r=>{
    const st=styleMap[r.id];
    if(st&&(st.color!==undefined||st.pcolor!==undefined)){
      delete st.color;delete st.pcolor;n++;
    }
  });
  saveStyles();loadStyleEditor();
  msg($('stylemsg'),`已清除 ${n} 条谱的颜色覆盖，按固定 Okabe–Ito 色板自动分色`);
  if(lastKind && !$('plot').classList.contains('hide'))show(lastKind);
};
$('style_reset').onclick=()=>{
  delete styleMap[$('styleid').value];
  saveStyles();loadStyleEditor();msg($('stylemsg'),'该条已恢复自动');
  if(lastKind && !$('plot').classList.contains('hide'))show(lastKind);
};
$('style_reset_all').onclick=()=>{
  if(!confirm('清空本机保存的所有逐条样式（颜色 / 点形 / 线宽 / 线型 / 模型覆盖），全部恢复自动？'))return;
  styleMap={}; saveStyles(); loadStyleEditor();
  msg($('stylemsg'),'所有逐条样式已清空，恢复自动配色/点形/线型');
  if(lastKind && !$('plot').classList.contains('hide'))show(lastKind);
};
const PLOT_LABEL={compare:'Nyquist',bode:'Bode',circuit:'电路图',drt:'DRT',rpol:'Rpol',rct:'Rct',resid:'残差图'};
// 把「当前出图设置」拼成 query。预览和「存图」共用一份，
// 否则两边很容易漂移：预览是一种样式，存下来的 PDF 又是另一种。
function plotQuery(kind){
  const ids=selectedIds();
  const legend=Object.assign({},legendMap);
  // 图例字号走全局 style.legfs（figstyle.override 支持），留空=跟随主题 9.5pt
  const fs=parseFloat($('legendfs')&&$('legendfs').value);
  const style=isFinite(fs)&&fs>0?{legfs:fs}:{};
  const q=new URLSearchParams({kind:kind,ids:ids.join('|'),
    // 自动配色按全部结果的固定序号，不按本次勾选顺序；否则取色器显示紫色、
    // 图上却从 0 开始分色画成蓝色。与 autoStyle(i) 用同一个 results 顺序。
    colorder:results.map(r=>r.id).join('|'),
    data:$('showdata').checked?'1':'0', fit:$('showfit').checked?'1':'0',
    values:$('cirval')&&$('cirval').checked?'1':'0',
    order:$('drtorder').value,
    drtmodel:$('drtmodel').value, drtgrid:$('drtgrid').value,
    drtlmode:$('drtlmode').value, drtlambda:$('drtlambda').value,
    drtshape:$('drtshape').value, drtL:$('drtL').checked?'1':'0',
    drtnoclip:$('drtnoclip').checked?'1':'0',
    drtsmooth:$('drtsmooth')&&$('drtsmooth').checked?'1':'0',
    styles:JSON.stringify(styleMap),
    style:JSON.stringify(style),
    model:$('unimodel').value||'',
    xaxis:$('xaxis').value||'auto',
    resms:$('resms')?$('resms').value:'',
    // 留空 = 自动：服务端把 <0 当自动，别让空串走到 float('') 的异常分支
    legendx:$('legendx').value||'-1', legendy:$('legendy').value||'-1',
    // 主题/配色固定为 screen + okabe_ito，不随请求下发
    legend:JSON.stringify(legend), title:$('plottitle').value.trim(), t:Date.now()});
  // 电路图/残差图一次只画一条谱：跟随上方「数据」下拉，别固定画第一条勾选谱
  if((kind==='circuit'||kind==='resid')&&$('styleid'))q.set('sourceid',$('styleid').value||'');
  return q;
}
// 统一收起预览（删谱/清空/未勾选）：隐藏旧图与 DRT 峰表，回到空状态。
// 之前只改 plotstate 文字，上一次的 PNG/峰表还留在屏幕上，看起来仍对应当前选择。
function hidePlot(msgText){
  $('plot').classList.add('hide');
  $('imgbox').classList.add('hide');
  $('stage-empty').classList.remove('hide');
  $('plotcap').textContent='结果预览';
  $('plotloading').textContent='';
  const w=$('plotwarn'); if(w){w.classList.add('hide');w.textContent='';w.title='';}
  $('peakbox').classList.add('hide');
  $('stageinfo').textContent='未选择图形';
  if($('stat-plot'))$('stat-plot').textContent='—';
  if(msgText!==undefined)$('plotstate').textContent=msgText;
  setStageEmpty(true);
  updateBackToPlot();
  updateNavProgress();
}
function show(kind){
  lastKind=kind;updateNavProgress();
  const ids=selectedIds();
  if(!ids.length){
    // 没有可画的谱时不能把上一次的图留在屏幕上：那会让用户以为图仍对应当前勾选。
    hidePlot(results.length?'还没有勾选出图的谱：在右侧「谱选择」勾选，或到 04「结果明细」勾选'
      :'尚无拟合结果：请先到 02 拟合');
    return;
  }
  const q=plotQuery(kind);
  const img=$('plot');
  // 电路图/残差图是单谱图：服务端按 sourceid（上方「数据」下拉）取谱，
  // 不是把勾选的谱叠起来；红标/条数也应按真正画出的那条算。
  const single=(kind==='circuit'||kind==='resid');
  const srcId=single?(($('styleid')&&$('styleid').value)||ids[0]):'';
  const srcRec=srcId?(results.find(r=>r.id===srcId)||null):null;
  const circName=(single&&srcId)?((srcRec&&srcRec.name)||srcId):'';
  const outOfSel=!!(single&&srcId&&!ids.includes(srcId));
  const shown=single?(srcId?[srcId]:[]):ids;
  $('plotcap').textContent=(PLOT_LABEL[kind]||kind)+' · 结果预览';
  // 图里若有「唯一幸存者」式的采纳（残差超门槛），在图名旁挂红标——
  // 否则曲线看着还行、标题又写着采纳模型，很容易当成可信结果拿去用。
  // Nyquist 已合并：画的就是勾选的全部谱，红标也按这批谱统计
  const bad=(results||[]).filter(r=>shown.includes(r.id)&&r.adopt&&r.adopt.ok===false);
  const pw=$('plotwarn');
  if(bad.length){
    pw.textContent='⚠ '+bad.length+' 条谱不可采纳';
    pw.title=bad.map(r=>`${r.name}：${r.chosen} 加权 Rwp ${r.adopt.rwp_w}%，全池最优 ${r.adopt.best}%（${r.adopt.ratio} 倍）`).join('\n');
    pw.classList.remove('hide');
  }else{pw.classList.add('hide');pw.textContent='';pw.title='';}
  if($('stat-plot'))$('stat-plot').textContent=PLOT_LABEL[kind]||kind;
  $('plotstate').textContent=circName
    ?`数据来源：${circName}${outOfSel?'（未勾选；如需改为勾选的谱请在上方「数据」切换）':''}`
    :`按 ${shown.length} 条谱出图`;
  $('plotloading').textContent='生成中…';
  loadPlotImage(img,'/api/plot?'+q.toString());
  $('imgbox').classList.remove('hide');
  $('stage-empty').classList.add('hide');
  setStageEmpty(false);
  $('stageinfo').textContent=circName?`${PLOT_LABEL[kind]||kind} · ${circName}`
    :`${PLOT_LABEL[kind]||kind} · ${shown.length} 条谱`;
  updateBackToPlot();
  if(kind==='drt')loadPeaks(q);
  else $('peakbox').classList.add('hide');
}
// ---- 存图：PNG 300dpi / PDF / SVG ---------------------------------------
// 和预览共用 plotQuery()，所以存下来的图和屏幕上看到的**是同一套设置**。
function savePlot(fmt){
  if(!lastKind){msg($('plotloading'),'先出一张图再存',true);return;}
  const q=plotQuery(lastKind);
  q.set('fmt',fmt);q.set('dl','1');
  if(fmt==='png')q.set('dpi','300');
  const d=new Date(), pad=n=>String(n).padStart(2,'0');
  const name=`EIS_${PLOT_LABEL[lastKind]||lastKind}_${d.getFullYear()}${pad(d.getMonth()+1)}${pad(d.getDate())}`;
  q.set('name',name);
  msg($('plotloading'),`正在保存 ${fmt.toUpperCase()}…`);
  fetch('/api/plot?'+q.toString()).then(async r=>{
    if(!r.ok){
      let t=''; try{t=await r.text()}catch(e){}
      try{t=JSON.parse(t).error||t}catch(e){}
      throw new Error(t||('HTTP '+r.status));
    }
    return r.blob();
  }).then(b=>{
    const a=document.createElement('a');
    a.href=URL.createObjectURL(b);
    a.download=name+'.'+fmt;
    document.body.appendChild(a);a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(a.href),4000);
    msg($('plotloading'),`已保存 ${name}.${fmt}（${(b.size/1024).toFixed(0)} KB）`);
  }).catch(e=>msg($('plotloading'),'保存失败：'+e.message,true));
}
[['save_png','png'],['save_pdf','pdf'],['save_svg','svg']].forEach(([id,fmt])=>{
  const b=$(id); if(b)b.onclick=()=>savePlot(fmt);
});
$('save_open').onclick=()=>{
  if(!lastKind)return;
  window.open('/api/plot?'+plotQuery(lastKind).toString(),'_blank');
};
// ---- 图例拖动 -------------------------------------------------------------
// 服务端在响应头 X-Axes-Rect 里给出「坐标框在最终 PNG 里的像素位置」，
// 因为出图用了 bbox_inches='tight'，坐标框位置不固定，不能靠比例估算。
let PLOT_RECT=null, PLOT_LEGRECT=null, plotObjUrl=null;
let plotSeq=0;
function loadPlotImage(img,url){
  const seq=++plotSeq;
  fetch(url).then(async r=>{
    if(seq!==plotSeq)return null;
    if(!r.ok){
      let t=''; try{t=await r.text()}catch(e){}
      try{t=JSON.parse(t).error||t}catch(e){}
      throw new Error(t||('HTTP '+r.status));
    }
    const h=r.headers.get('X-Axes-Rect');
    const g=r.headers.get('X-Legend-Rect');
    const b=await r.blob();
    return {h,g,b};
  }).then(res=>{
    if(!res||seq!==plotSeq)return;
    PLOT_RECT=res.h?res.h.split(',').map(Number):null;
    PLOT_LEGRECT=res.g?res.g.split(',').map(Number):null;
    if(plotObjUrl)URL.revokeObjectURL(plotObjUrl);
    plotObjUrl=URL.createObjectURL(res.b);
    img.src=plotObjUrl;
    img.classList.remove('hide');
    $('plotloading').textContent='';
  }).catch(err=>{
    if(seq!==plotSeq)return;
    PLOT_RECT=null;PLOT_LEGRECT=null;
    img.classList.add('hide');
    $('plotloading').textContent='绘图失败：'+((err&&err.message)||'网络错误');
  });
}
// 鼠标位置 → 轴内归一坐标（0,0 左下；1,1 右上）。要处理 object-fit:contain 的留白。
function toAxesFrac(img,e){
  if(!PLOT_RECT||!img.naturalWidth)return null;
  const box=img.getBoundingClientRect();
  const s=Math.min(box.width/img.naturalWidth, box.height/img.naturalHeight);
  const dw=img.naturalWidth*s, dh=img.naturalHeight*s;
  const ox=box.left+(box.width-dw)/2, oy=box.top+(box.height-dh)/2;
  const px=(e.clientX-ox)/s, py=(e.clientY-oy)/s;
  const [x,y,w,h]=PLOT_RECT;
  // 半像素容差：正好点在坐标框线上时，浮点误差会把它算成"框外"，
  // 表现成"贴着边框按不动"。
  const t=0.5;
  if(px<x-t||px>x+w+t||py<y-t||py>y+h+t)return null;
  return {fx:(px-x)/w, fy:1-(py-y)/h};
}
function legendPos(){return [parseFloat($('legendx').value),parseFloat($('legendy').value)];}
function setLegendPos(x,y){
  $('legendx').value=Math.max(0,Math.min(1,x)).toFixed(3);
  $('legendy').value=Math.max(0,Math.min(1,y)).toFixed(3);
}
// 图例锚点（图例左上角）。自动档没有锚点，就用服务端回传的图例矩形左上角，
// 这样"从自动位置开始拖"也不会跳。
function legendAnchor(){
  const [lx,ly]=legendPos();
  if(isFinite(lx)&&isFinite(ly)&&lx>=0&&ly>=0)return [lx,ly];
  if(PLOT_LEGRECT)return [PLOT_LEGRECT[0], PLOT_LEGRECT[1]+PLOT_LEGRECT[3]];
  return null;
}
// 鼠标是否落在图例上（给 2% 轴宽的宽容度，小图例也抓得住）
function overLegend(f){
  if(!f||!PLOT_LEGRECT)return false;
  const [x,y,w,h]=PLOT_LEGRECT, p=0.02;
  return f.fx>=x-p&&f.fx<=x+w+p&&f.fy>=y-p&&f.fy<=y+h+p;
}
const legendRedraw=DEBOUNCE(()=>{if(lastKind&&!$('plot').classList.contains('hide'))show(lastKind);},200);
(function(){
  const img=$('plot');
  let drag=null;
  img.addEventListener('mousedown',e=>{
    const f=toAxesFrac(img,e);
    // 没拿到图例矩形时退回"坐标框内任意处可拖"，拿到了就只认图例
    if(!f||(PLOT_LEGRECT&&!overLegend(f)))return;
    const a=legendAnchor()||[f.fx,f.fy];
    drag={ox:f.fx-a[0], oy:f.fy-a[1]};
    img.style.cursor='grabbing';
    e.preventDefault();
  });
  window.addEventListener('mousemove',e=>{
    if(!drag)return;
    const f=toAxesFrac(img,e);
    if(!f)return;
    setLegendPos(f.fx-drag.ox, f.fy-drag.oy);
    legendRedraw();
  });
  window.addEventListener('mouseup',()=>{
    if(!drag)return;
    drag=null;img.style.cursor='';
    if(lastKind)show(lastKind);
  });
  img.addEventListener('mousemove',e=>{
    if(!drag)img.style.cursor=overLegend(toAxesFrac(img,e))?'grab':'';
  });
  const rb=$('legend_reset');
  if(rb)rb.onclick=()=>{
    $('legendx').value='';$('legendy').value='';
    if(lastKind)show(lastKind);
  };
})();
// ---- 图例编辑：按谱名短名改名 + 字号 -----------------------------------
// 服务端 Path(name).stem 是「去路径 + 去最后一个扩展名」。前端照同一口径
// 取短名，用户就不必抄图上那串「谱名 拟合(模型名)」完整条目。
function legendStem(name){
  const base=String(name||'').split(/[\\/]/).pop();
  const i=base.lastIndexOf('.');
  return i>0?base.slice(0,i):base;
}
let legendLastFocus=null, legFullLabels=[];
function legRowsHtml(){
  return results.map(r=>{
    const k=legendStem(r.name);
    return `<div class="legrow" data-key="${esc(k)}">`
      +`<span class="lgn" title="${esc(r.name)}">${esc(k)}</span>`
      +`<input type="text" value="${esc(legendMap[k]||'')}" placeholder="${esc(k)}"`
      +` aria-label="${esc(k)} 的图例别名"></div>`;
  }).join('')||'<span class="msg">尚无拟合结果，先出图</span>';
}
function legAdvancedText(){
  // 已在上面两处表格里出现的键不再塞进高级框，免得两处改完互相覆盖
  const shown=new Set([...results.map(r=>legendStem(r.name)),...legFullLabels]);
  return Object.keys(legendMap).filter(k=>!shown.has(k))
    .map(k=>k+'='+legendMap[k]).join('\n');
}
// 逐条改名：服务端回传当前图上真正画出来的图例条目，原样列出。
// 这样用户能直接把「拟合(V-K3-ZARC-W)」整段改掉，不用猜完整原名。
function legLoadFull(){
  const box=$('legfullrows');
  if(!lastKind || $('plot').classList.contains('hide')){
    legFullLabels=[];
    box.innerHTML='<span class="msg">先出一张图，才能逐条按当前图例改名</span>';
    return;
  }
  const q=plotQuery(lastKind); q.set('labels','1');
  box.innerHTML='<span class="msg">读取当前图例…</span>';
  fetch('/api/plot?'+q.toString()).then(r=>r.json()).then(d=>{
    if(!d.ok||!d.labels){box.innerHTML='<span class="msg">读取失败，可刷新页面重试</span>';return;}
    legFullLabels=[...new Set(d.labels)];
    $('legadv').value=legAdvancedText();  // 新出现的条目从高级框移走，别留两份
    box.innerHTML=legFullLabels.map(k=>`<div class="legrow" data-key="${esc(k)}">`
      +`<span class="lgn" title="${esc(k)}">${esc(k)}</span>`
      +`<input type="text" value="${esc(legendMap[k]||'')}" placeholder="${esc(k)}"`
      +` aria-label="重命名 ${esc(k)}"></div>`).join('')
      ||'<span class="msg">当前图没有图例</span>';
  }).catch(()=>{box.innerHTML='<span class="msg">读取失败，可刷新页面重试</span>';});
}
function legOpen(){
  legendLastFocus=document.activeElement;
  $('legrows').innerHTML=legRowsHtml();
  legLoadFull();
  $('legadv').value=legAdvancedText();
  $('legfs2').value=($('legendfs')&&$('legendfs').value)||'';
  msg($('legmsg'),'');
  $('legmask').classList.remove('hide');
  $('legclose').focus();
}
function legClose(){
  $('legmask').classList.add('hide');
  if(legendLastFocus&&legendLastFocus.focus)legendLastFocus.focus();
  legendLastFocus=null;
}
function legRead(){
  // 高级条目先收，表格里的输入后收（表格是用户当前正在改的，优先）。
  const m={};
  $('legadv').value.split(/\r?\n/).forEach(line=>{
    const i=line.indexOf('=');
    if(i>0){const k=line.slice(0,i).trim(),v=line.slice(i+1).trim();if(k&&v)m[k]=v;}
  });
  ['legrows','legfullrows'].forEach(box=>{
    $(box).querySelectorAll('.legrow').forEach(row=>{
      const k=row.dataset.key, v=row.querySelector('input').value.trim();
      if(v&&v!==k)m[k]=v;
    });
  });
  legendMap=m; saveLegendMap(); legendRedraw();
}
function setLegendFs(v){
  $('legendfs').value=v; $('legfs2').value=v; legendRedraw();
}
$('legend_edit').onclick=legOpen;
$('legclose').onclick=legClose;
$('legdone').onclick=legClose;
$('legmask').addEventListener('click',e=>{if(e.target===$('legmask'))legClose();});
$('legreset').onclick=()=>{
  legendMap={}; saveLegendMap(); setLegendFs('');
  $('legrows').innerHTML=legRowsHtml(); legLoadFull(); $('legadv').value='';
  msg($('legmsg'),'已恢复自动图例');
};
$('legstrip').onclick=()=>{
  let n=0;
  $('legfullrows').querySelectorAll('.legrow').forEach(row=>{
    const k=row.dataset.key;
    if(/拟合\([^)]*\)\s*$/.test(k)){
      row.querySelector('input').value=k.replace(/\s*\([^)]*\)\s*$/,'');
      n++;
    }
  });
  if(!n){msg($('legmsg'),'当前图例没有「拟合(模型名)」条目',true);return;}
  legRead(); msg($('legmsg'),`已去掉 ${n} 条模型括号，还可继续手改`);
};
$('legrows').addEventListener('input',legRead);
$('legfullrows').addEventListener('input',legRead);
$('legadv').addEventListener('input',legRead);
['legendfs','legfs2'].forEach(id=>{
  const el=$(id); if(el)el.addEventListener('input',()=>setLegendFs(el.value));
});
$('legmask').addEventListener('keydown',e=>{
  if(e.key!=='Tab')return;
  const f=[...$('legmask').querySelectorAll('button:not([disabled]),input:not([disabled]),textarea:not([disabled]),summary')];
  if(!f.length)return;
  const first=f[0],last=f[f.length-1];
  if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}
  else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}
});
document.addEventListener('keydown',e=>{
  if(e.key!=='Escape')return;
  if(!$('exmask').classList.contains('hide'))return;  // 导出对话框优先
  if(!$('legmask').classList.contains('hide'))legClose();
});
let peakReq=0;
function loadPeaks(q){
  const box=$('peakbox');
  const seq=++peakReq;
  const pq=new URLSearchParams(q);
  pq.delete('kind');pq.delete('title');pq.delete('t');
  pq.delete('styles');pq.delete('legend');pq.delete('legendx');pq.delete('legendy');
  fetch('/api/drtpeaks?'+pq.toString()).then(r=>r.json()).then(d=>{
    if(seq!==peakReq || lastKind!=='drt')return;
    if(!d.ok||!d.rows){msg($('peaksig'),'峰表加载失败',true);return;}
    const names={};
    results.forEach(r=>names[r.id]=r.name);
    const rows=[];
    d.rows.forEach(r=>{
      if(r.error){rows.push(`<tr><td colspan="9" style="color:var(--err)">${esc(r.name||r.id)}: ${esc(r.error)}</td></tr>`);return;}
      const nm=names[r.id]||r.name||r.id;
      const label=esc(nm.split(/[\\/]/).pop().replace(/\.[^.]+$/,''));
      if(!r.peaks.length){
        rows.push(`<tr><td>${label}</td><td colspan="8" style="color:var(--mut)">未检出显著峰</td></tr>`);
      }
      r.peaks.forEach(p=>{
        const sens=p.lambda_sensitivity==='较稳定'?'较稳定':`${esc(p.lambda_sensitivity)} (${esc(p.sensitivity_detail)})`;
        rows.push('<tr>'
          +`<td>${label}</td><td>${p.index}</td>`
          +`<td>${fmtSci(p.tau)}</td><td>${fmtSci(p.f)}</td>`
          +`<td>${p.resistance.toFixed(3)}</td><td>${(p.frac_rp*100).toFixed(0)}%</td>`
          +`<td>${sens}</td>`
          +`<td>${p.window_edge?'是':'否'}</td>`
          +`<td>${p.supported?'<span style="color:var(--ok)">● 是</span>':'<span style="color:var(--mut)">否</span>'}</td>`
          +'</tr>');
      });
      rows.push(`<tr style="color:var(--mut)"><td colspan="9">${label}：Rp=${r.rp.toFixed(3)} Ω · Rs=${r.rs.toFixed(3)} Ω · λ=${r.lambda_.toPrecision(3)}（${esc(r.lambda_method)}）· 支持的内部峰 ${r.n_supported} 个</td></tr>`);
    });
    $('peakrows').innerHTML=rows.join('');
    msg($('peaksig'),`${d.rows.length} 条谱`);
    $('peaknote').textContent='判据：峰面积≠Rct，物理归属需独立证据。λ 敏感性由 λ/2 与 2λ 重算判定（漂移>0.1 dec 或峰高变化>20% 为敏感）；窗口边缘=峰落在 RBF 网格端点或数据频窗外，勿当独立过程。本结果为非负 Tikhonov 点估计，不提供贝叶斯可信区间，不等同 BHT/DOP/DCT。';
    box.classList.remove('hide');
  }).catch(e=>{
    if(seq!==peakReq || lastKind!=='drt')return;
    msg($('peaksig'),'峰表请求失败',true);
  });
}
function fmtSci(v){
  if(!isFinite(v))return '—';
  if(v!==0&&(Math.abs(v)<1e-3||Math.abs(v)>=1e4))return v.toExponential(2);
  return Number(v.toPrecision(4)).toString();
}
// T16：全页唯一的转义实现。以前有两份（1283 那份漏了 > 和 '），靠函数提升
// 后者覆盖前者，改错一处就会静默降级。null/undefined 统一成空串。
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
// 点图形按钮后把预览滚到眼前；自动重绘不滚动，避免改参数时页面乱跳
function switchPlot(kind){
  if(kind==='drt'&&$('drtsec'))$('drtsec').open=true;
  show(kind);
  // 以前把 imgbox 滚到顶，切换按钮反被顶栏挡住；回到页面顶部，切换条始终可见
  window.scrollTo({top:0,behavior:'smooth'});
}
$('pcmp').onclick=()=>switchPlot('compare');
$('pbode').onclick=()=>switchPlot('bode');
$('pcirc').onclick=()=>switchPlot('circuit');
$('pdrt').onclick=()=>switchPlot('drt');
$('prpol').onclick=()=>switchPlot('rpol');
$('prct').onclick=()=>switchPlot('rct');
$('presid').onclick=()=>switchPlot('resid');
// ---- 02 拟合与 KK：Lin-KK 检验 + 坏点工作台 ----
// 拟合残差图不在这页做：03 结果与出图里已有「残差 Re/Im」（同一张图），
// 两处都给入口只会让人分不清哪个才是诊断用的。
let kkSug=[], kkData=null, ckLastId=null, ckLastMask='';
function ckMsg(t,err){const el=$('ckstate');el.style.display='block';el.textContent=t;el.style.color=err?'var(--err-2)':'';}
// 切到另一条谱时，坏点框/建议明细/KK 图必须跟着换：否则旧谱的下标会
// 被原样写进新谱（点「写入」或「另存新谱并拟合」时尤其危险）。
function ckSyncOnChange(quiet){
  const el=$('ckid'); if(!el)return;
  const id=el.value||'';
  if(!id){
    ckLastId=null;ckLastMask='';
    $('ckmask').value='';
    kkSug=[];kkData=null;
    $('sugbox').classList.add('hide');
    $('ckimgbox').classList.add('hide');
    return;
  }
  const sp=specs.find(s=>s.id===id);
  const ms=((sp&&sp.mask)||[]).join(',');
  if(id===ckLastId){
    // 同一条谱：服务端 mask 变了（如改点表清空坏点、恢复）也要同步输入框
    if(ms!==ckLastMask){ckLastMask=ms;$('ckmask').value=ms;}
    return;
  }
  ckLastId=id;ckLastMask=ms;
  $('ckmask').value=ms;
  // 切到另一条谱（含刷新时当前谱被删、下拉回落到别的谱）：旧建议/旧图必须清，
  // 否则「另存新谱并拟合」会把上一条谱的 KK 建议套到新谱上。
  kkSug=[];kkData=null;
  $('sugbox').classList.add('hide');
  $('ckimgbox').classList.add('hide');
  if(!quiet){
    ckMsg('已选择 '+(sp?sp.name:id)+'（当前坏点已同步）：可点「跑 KK 检验」，或直接填坏点后「写入」/「另存新谱并拟合」。');
  }
}
if($('ckid'))$('ckid').addEventListener('change',()=>ckSyncOnChange(false));
// 列出每个建议坏点的残差，让用户自己判断该不该屏蔽。
// 按 |r| 从大到小排——最差的点排最前，通常只屏蔽一两个就能救回整条谱。
function renderSugTable(d){
  kkData=d;
  const sug=(d.suggested||[]).slice().sort((a,b)=>(d.combo[b]||0)-(d.combo[a]||0));
  const hidden=new Set(d.mask||[]);
  if(!sug.length){$('sugbox').classList.add('hide');return;}
  const fmtHz=v=>v>=1000?(v/1000).toFixed(2)+'k':Number(v).toFixed(3);
  const pct=v=>v==null?'—':(Number(v)*100).toFixed(2)+'%';
  $('sugtable').innerHTML=
    '<thead><tr style="background:var(--surface);position:sticky;top:0">'
    +['选','下标','频率 Hz','Re 残差','Im 残差','|r|','已屏蔽']
      .map(h=>`<th style="padding:3px 6px;border-bottom:1px solid var(--bd);text-align:left">${h}</th>`).join('')
    +'</tr></thead><tbody>'
    +sug.map(i=>`<tr><td style="padding:2px 6px"><input type="checkbox" class="sugpick" value="${i}"></td>`
      +`<td style="padding:2px 6px">${i}</td>`
      +`<td style="padding:2px 6px">${fmtHz(d.f[i])}</td>`
      +`<td style="padding:2px 6px">${pct(d.res_re[i])}</td>`
      +`<td style="padding:2px 6px">${pct(d.res_im[i])}</td>`
      +`<td style="padding:2px 6px"><b>${pct(d.combo[i])}</b></td>`
      +`<td style="padding:2px 6px">${hidden.has(i)?'是':'—'}</td></tr>`).join('')
    +'</tbody>';
  $('sugbox').classList.remove('hide');
  document.querySelectorAll('.sugpick').forEach(cb=>{
    cb.onchange=()=>{
      const arr=[...document.querySelectorAll('.sugpick:checked')]
        .map(x=>parseInt(x.value,10)).sort((a,b)=>a-b);
      $('ckmask').value=arr.join(',');
    };
  });
  // 默认全不选，也不覆盖用户已经在「坏点」框里填的值
}
function ckStale(prefix){
  ckMsg((prefix?prefix+'：':'')+'服务端仍在跑旧代码，本次新增的 KK 接口没有加载（这就是「未知端点」的来源）。'
    +'关掉这个面板窗口，重新运行 启动面板.bat 即可——谱数据已落盘，重启后自动恢复。',true);
}
$('ckrun').onclick=()=>{
  const id=$('ckid').value;
  if(!id)return ckMsg('请先在 01 导入谱',true);
  if(kkCap===false)return ckStale();
  ckMsg('Lin-KK 检验中…（全谱扫 M 阶，几秒钟）');
  fetch('/api/kk?id='+encodeURIComponent(id)).then(r=>{
    if(r.status===404){kkCap=false;throw new Error('stale');}
    return r.json();
  }).then(d=>{
    if(!d.ok)return ckMsg(d.error||'KK 检验失败',true);
    kkSug=d.suggested||[];
    const mu=d.mu==null?'n/a':d.mu.toFixed(3);
    ckMsg(`M=${d.M}（扫了 ${d.M_scanned} 阶）· μ=${mu} · L_fit=${d.L_fit.toPrecision(3)} H · 阈值 ${(d.threshold*100).toFixed(1)}% · 建议 ${kkSug.length} 点${(d.mask||[]).length?' · 当前已屏蔽 '+d.mask.length+' 点':''} — 在下方明细里勾选要处理的点`);
    renderSugTable(d);                 // 明细表默认全不选，由用户判断
    ckPlot('kkres');
  }).catch(e=>{
    if(e&&e.message==='stale')return ckStale();
    ckMsg('请求失败：'+e,true);
  });
};
// KK 两张图分开出（残差 / 重建），与 03 的拟合图同一种出图方式
function ckPlot(kind){
  const id=$('ckid').value;
  if(!id)return ckMsg('请先在 01 导入谱',true);
  ckLastKind=kind;
  const q=new URLSearchParams({kind:kind,ids:id,t:Date.now()});
  $('ckimg').src='/api/plot?'+q.toString();
  $('ckimgbox').classList.remove('hide');
}
$('ckres').onclick=()=>{ckPlot('kkres');ckMsg('KK 残差图：Re / Im 相对残差 vs 频率（红圈=建议屏蔽，灰叉=已屏蔽）');};
$('ckrec').onclick=()=>{ckPlot('kkrec');ckMsg('KK 重建图：Nyquist 测量点 vs KK 重建曲线');};
$('ckimg').onclick=e=>window.open(e.currentTarget.src,'_blank');
$('ckimg').onerror=()=>{
  $('ckimgbox').classList.add('hide');
  ckMsg('KK 图生成失败（谱不存在或检验失败）',true);
};
$('ckderive').onclick=()=>{
  const id=$('ckid').value;
  if(!id)return ckMsg('请先导入谱',true);
  // 「坏点」输入框是用户最终确认的值：勾选明细会自动写进它，也能手改。
  // 只有输入框为空时才回退到刚跑出的 KK 建议。
  let arr=$('ckmask').value.split(',')
    .map(x=>parseInt(x.trim(),10)).filter(x=>Number.isInteger(x)&&x>=0);
  if(!arr.length)arr=kkSug||[];
  if(!arr.length)return ckMsg('没有要剔除的点：先「跑 KK 检验」或手填坏点下标',true);
  ckMsg(`正在按 ${arr.length} 个坏点另存新谱…`);
  fetch('/api/derive',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id:id,mask:arr})}).then(r=>r.json()).then(d=>{
      if(!d.ok)return ckMsg(d.error||'另存失败',true);
      ckMsg(`已生成 ${d.name}（剔除 ${d.removed} 点，剩 ${d.n} 点），按当前电路设置拟合中…`+(d.persist_error?`；但状态保存失败：${d.persist_error}`:''),!!d.persist_error);
      lastSpecSig='';lastResSig='';kkSug=[];kkData=null;
      $('sugbox').classList.add('hide');$('ckimgbox').classList.add('hide');
      return refresh().then(()=>{
        // 派生新谱通常就是接下来要看的对象：自动切到它
        if($('ckid')&&[...$('ckid').options].some(o=>o.value===d.id)){
          $('ckid').value=d.id;ckLastId=null;ckSyncOnChange(true);
        }
        submitFit([d.id]);
      }).catch(()=>submitFit([d.id]));
    }).catch(e=>ckMsg('请求失败：'+e,true));
};
$('cksave').onclick=()=>{
  const id=$('ckid').value;
  if(!id)return ckMsg('请先导入谱',true);
  const arr=$('ckmask').value.split(',').map(x=>parseInt(x.trim(),10)).filter(x=>Number.isInteger(x)&&x>=0);
  setMask(id,arr,'坏点已写入：'+(arr.length?arr.join(', '):'（空）')+'（KK 图已重画；拟合需再点「重拟合这条」）');
};
$('ckclear').onclick=()=>{
  const id=$('ckid').value; if(!id)return ckMsg('请先导入谱',true);
  $('ckmask').value='';
  document.querySelectorAll('.sugpick').forEach(cb=>{cb.checked=false;});
  setMask(id,[],'已清空坏点（明细勾选也一并清掉）');
};
let ckLastKind='kkres';                 // 当前 KK 工作台显示的是哪张图
function setMask(id,arr,okmsg){
  fetch('/api/mask',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id:id,mask:arr})}).then(r=>r.json()).then(d=>{
      if(!d.ok)return ckMsg(d.error||'写入失败',true);
      if(Array.isArray(d.mask)&&id===$('ckid').value){
        $('ckmask').value=d.mask.join(',');ckLastMask=d.mask.join(',');
      }
      ckMsg(okmsg+(d.persist_error?`；但状态保存失败，重启后会丢：${d.persist_error}`:''),!!d.persist_error);
      lastSpecSig='';
      refresh();
      // 写入/清除坏点后必须重画 KK 图，否则图上灰叉还是旧状态，
      // 用户会以为"清除了但取消不掉"。KK 用全量数据，只有重画才能看到变化。
      if(kkCap!==false && id===$('ckid').value)ckPlot(ckLastKind);
    }).catch(e=>ckMsg('请求失败：'+e,true));
}
$('presid').onclick=()=>switchPlot('resid');
// 预览加载反馈 + 点击查看大图
$('plot').addEventListener('load',()=>{$('plotloading').textContent='';});
$('plot').addEventListener('error',()=>{$('plotloading').textContent='绘图失败，请重试';});
$('plot').onclick=e=>window.open(e.currentTarget.src,'_blank');
// 图滚出视野时给一个回图的快捷入口（只在「结果与出图」页出现）
let imgInView=false;
function updateBackToPlot(){
  const btn=$('backtoplot'); if(!btn)return;
  const onPage=!!$('sec-plot')&&$('sec-plot').classList.contains('on');
  const shown=!$('plot').classList.contains('hide');
  btn.classList.toggle('hide',!(onPage&&shown&&!imgInView));
}
(function(){
  const box=$('imgbox'),btn=$('backtoplot');
  if(!box||!btn||!window.IntersectionObserver)return;
  btn.onclick=()=>box.scrollIntoView({behavior:'smooth',block:'start'});
  new IntersectionObserver(es=>{imgInView=es[0].isIntersecting;updateBackToPlot();},{threshold:0.05}).observe(box);
})();
// 05 候选模型页表格很长：工具条里的按钮一键到底，到底后变「回顶部」
(function(){
  const btn=$('candbottom'); if(!btn)return;
  const atEnd=()=>window.innerHeight+window.scrollY>=document.documentElement.scrollHeight-60;
  function syncCandBottom(){
    const end=atEnd();
    btn.textContent=end?'↑ 回顶部':'↓ 到底部';
    btn.title=end?'回到候选模型页顶部':'滚动到候选模型表格底部';
  }
  btn.onclick=()=>window.scrollTo({top:atEnd()?0:document.documentElement.scrollHeight,behavior:'smooth'});
  window.addEventListener('scroll',syncCandBottom,{passive:true});
  window.addEventListener('resize',syncCandBottom);
})();
// ── 05 候选模型：全池候选 + AICc/Δ + 可辨识性判定，勾选后叠加曲线 ──────
// 为什么单开一页：结果明细只放得下「采纳了谁」，可「为什么不是 K4」需要
// 一整张表——残差、参数个数、贴界、± 值、|r1| 全摆在一起才说得清。
let candId=null,candRows=[],candPicked=new Set(),candExpanded=new Set();
// 标签颜色按前缀判：verdict 现在会带上越线项（"未收敛对照（R̂=1.669/ESS=5，不引用）"），
// 精确匹配会漏掉，于是全落到默认绿色，等于把不可信的候选涂成安全色。
function candVc(v){
  v=String(v||'');
  if(v==='采纳')return '';
  if(v.indexOf('采纳')===0)return 'r';          // 采纳（采样未过：…）
  if(v.indexOf('未收敛')===0||v.indexOf('不可')===0)return 'r';
  if(v.indexOf('候选')===0||v.indexOf('回退')===0)return 'b';
  return 'g';
}
function candFmt(v,d){return (v===null||v===undefined||v==='')?'—':Number(v).toFixed(d)}
// 低/中/高三段相对残差（fit_engine._band_resid 落盘，与 bm_kk 的 Lin-KK 分段同口径）。
// 为什么值得单独一列：端部偏差常来自「模型表达不了但物理正常」的东西——高频
// 感抗没被单一 L 吸收干净、窗口外扩散尾必然拖尾；中段才是「结构对不对」的
// 主证据。全谱 RMS 会被两端拉偏，看不出误差到底长在哪。
// 实测 MoO3-OER-0.9V 的 NUTS K=1：低 5.78 / 中 1.10 / 高 0.40，低频是大头，
// 正好对应「缺扩散项」这个结论。
function bandCell(b){
  if(!b||b.low===null&&b.mid===null&&b.high===null)return '—';
  const f=v=>(v===null||v===undefined)?'—':Number(v).toFixed(1);
  return f(b.low)+'/'+f(b.mid)+'/'+f(b.high);
}
function bandTip(b){
  if(!b)return '该候选没有分段残差（旧结果或拟合失败）';
  const n=b.n||{};
  const lf=b.f_low_max, mf=b.f_mid_max;
  const rng=(lf&&mf)?`低频 ≤${Number(lf).toPrecision(3)} Hz${n.low?'（'+n.low+' 点）':''}；`
      +`中频 ${Number(lf).toPrecision(3)}–${Number(mf).toPrecision(3)} Hz${n.mid?'（'+n.mid+' 点）':''}；`
      +`高频 >${Number(mf).toPrecision(3)} Hz${n.high?'（'+n.high+' 点）':''}`
    :'分段边界不可用（点数不足）';
  return '低/中/高三段相对残差 RMS（%）\n'+rng
    +'\n端部偏差常来自电感 L / 窗口外扩散尾，模型在窗内可以很准、窗边必然拖尾；'
    +'中段才是结构对不对的主证据。';
}
function candFillSel(){
  const sel=$('candsel');if(!sel)return '';
  const cur=candId||sel.value;
  // 选项文案：样品名去 .csv、带电流/电位，不再重复拼规范名（太长，下拉被撑到 700px+）
  sel.innerHTML=results.map(r=>{
    const nm=String(r.name||'').replace(/\.csv$/i,'');
    const pot=(r.potential_V===null||r.potential_V===undefined)?'':` · ${r.potential_V} V`;
    const cur2=(r.current_mA===null||r.current_mA===undefined)?'':` · ${r.current_mA} mA`;
    return `<option value="${esc(r.id)}">${esc(nm)}${cur2}${pot}</option>`;
  }).join('')||'<option value="">（还没有拟合结果）</option>';
  if([...sel.options].some(o=>o.value===cur))sel.value=cur;else candId=sel.value;
  return sel.value;
}
function candDraw(){
  const id=$('candsel').value;
  const ms=candRows.filter(r=>candPicked.has(r.model)).map(r=>r.model);
  if(!id||!ms.length){msg($('candprevnote'),'先勾选至少一条候选');return;}
  const q=new URLSearchParams({kind:'candall',ids:id,data:'1',fit:'1',
    values:'0',models:ms.join('|'),t:Date.now()});
  const img=$('candimg');
  img.src='/api/plot?'+q.toString();
  img.classList.remove('hide');
  $('candph').classList.add('hide');
  $('candprevnote').textContent=`已绘制 ${ms.length} 条：${ms.join('、')}`;
}
function candPaint(){
  const tb=$('candlist');if(!tb)return;
  const key=$('candsort')?$('candsort').value:'rwp';
  const sorted=candRows.slice().sort((a,b)=>{
    if(key==='sel')return (a.sel_order??1e6)-(b.sel_order??1e6);
    if(key==='bic')return (a.bic??1e9)-(b.bic??1e9);
    if(key==='aicc')return (a.aicc??1e9)-(b.aicc??1e9);
    if(key==='k')return (a.k??1e9)-(b.k??1e9)
      ||(a.rwp_w??1e9)-(b.rwp_w??1e9);
    if(key==='name')return String(a.model).localeCompare(String(b.model));
    return (a.rank??1e9)-(b.rank??1e9);
  });
  tb.innerHTML=sorted.map((r,ii)=>{
    const vc=candVc(r.verdict);
    const d=r.dbic;
    const dtag=(d===null||d===undefined)?'—'
      :(d<2?`<span class="tag">${d}</span>`
        :(d<10?`<span class="tag b">${d}</span>`:`<span class="tag g">${d}</span>`));
    const wse=r.worst_se?`${esc(r.worst_se.name)} ±${esc(r.worst_se.pct)}%`:'—';
    const wcls=r.worst_se&&r.worst_se.pct>50?'style="color:var(--err-2);font-weight:600"':'';
    const bt=r.at_bound&&r.at_bound.length?`<span class="tag r" title="参数顶在优化边界上：${esc(r.at_bound.join('、'))}">贴界</span>`:'';
    const same=r.same_as?`<span class="tag g" title="与第 ${r.same_as} 名残差逐位相同：不同拓扑在这里是同一个解">≡#${r.same_as}</span>`:'';
    const on=candPicked.has(r.model);
    return `<tr data-model="${esc(r.model)}"${on?' class="pick"':''} tabindex="0" aria-selected="${on}" title="Enter / 空格：勾选或取消这一行；点「展开」看完整诊断">`
      +`<td class="num" title="残差排名 #${r.rank}；模型下拉位次 #${r.sel_order??'—'}">${ii+1}</td>`
      +`<td style="text-align:center"><input type="checkbox" class="candpick" data-model="${esc(r.model)}" aria-label="勾选候选 ${esc(shortModel(r.model))}"${on?' checked':''}></td>`
      +`<td><span class="cname">${esc(shortModel(r.model))}</span><span class="craw">${esc(circuitOf(r.model)||r.model)}</span></td>`
      +`<td class="num">${r.k}</td>`
      +`<td class="num">${candFmt(r.rwp_w,3)}</td>`
      +`<td class="num">${candFmt(r.rwp,3)}</td>`
      +`<td class="num">${candFmt(r.rmse,4)}</td>`
      +`<td class="num">${candFmt(r.rss,2)}</td>`
      +`<td class="num">${candFmt(r.bic,1)}</td>`
      +`<td class="num">${dtag}</td>`
      +`<td class="num">${candFmt(r.aicc,1)}</td>`
      +`<td class="num">${candFmt(r.daicc,1)}</td>`
      +`<td class="num">${candFmt(r.acf,2)}</td>`
      +`<td class="num" title="${esc(bandTip(r.band))}">${bandCell(r.band)}</td>`
      +`<td class="num" ${wcls}>${wse}</td>`
      +`<td><span class="tag ${vc}" title="${esc(r.note||'')}">${r.verdict}</span> ${bt} ${same}`
      +`<div class="reason${candExpanded.has(r.model)?' expanded':''}" title="${esc(r.note||'')}">${esc(r.note||'')}</div>`
      +`<button type="button" class="reason-toggle" aria-label="展开或收起诊断全文" aria-expanded="${candExpanded.has(r.model)?'true':'false'}">${candExpanded.has(r.model)?'收起':'展开'}</button></td>`
      +`</tr>`;
  }).join('')||'<tr><td colspan="15" style="color:var(--hint-2)">该结果没有候选（可能只跑了一个模型）</td></tr>';
  const toggleCand=tr=>{
    const m=tr.dataset.model;
    if(candPicked.has(m))candPicked.delete(m);else candPicked.add(m);
    candPaint();
    // 重绘后把焦点放回同一行，键盘连续勾选不会丢位置
    const next=[...tb.querySelectorAll('tr[data-model]')].find(x=>x.dataset.model===m);
    if(next)next.focus();
  };
  tb.querySelectorAll('tr[data-model]').forEach(tr=>{
    tr.onclick=e=>{
      if(e.target.classList.contains('candpick')||e.target.closest('.reason-toggle'))return;  // 复选框 / 展开按钮自己处理
      toggleCand(tr);
    };
    tr.onkeydown=e=>{
      if(e.target!==tr)return;  // 焦点在复选框/按钮上时交给它们自己处理
      if(e.key==='Enter'||e.key===' '){e.preventDefault();toggleCand(tr);}
    };
  });
  tb.querySelectorAll('.candpick').forEach(cb=>{
    cb.onclick=e=>{
      e.stopPropagation();
      const m=cb.dataset.model;
      if(cb.checked)candPicked.add(m);else candPicked.delete(m);
      const tr=cb.closest('tr');
      if(tr){tr.classList.toggle('pick',cb.checked);tr.setAttribute('aria-selected',cb.checked?'true':'false');}
    };
  });
  tb.querySelectorAll('.reason-toggle').forEach(btn=>{
    btn.onclick=e=>{
      e.stopPropagation();
      const tr=btn.closest('tr[data-model]');if(!tr)return;
      const m=tr.dataset.model;
      if(candExpanded.has(m))candExpanded.delete(m);else candExpanded.add(m);
      candPaint();
    };
  });
}
let candReq=0;
function loadCand(){
  const sel=$('candsel');if(!sel)return;
  const seq=++candReq;
  candFillSel();
  const id=sel.value;
  if(!id){$('ncand').textContent=0;msg($('candmsg'),'还没有结果，先去 02 拟合',true);return;}
  candId=id;
  jget('/api/candidates?id='+encodeURIComponent(id)).then(d=>{
    if(seq!==candReq)return;
    if(!d.ok)throw new Error(d.error||'读取失败');
    candRows=d.rows||[];
    // 排序项按该谱实际拟合引擎的口径改名，别把 bmdrt 的 ELPD 说成 BIC
    if($('candsort')&&candRows.length){
      const m=String(candRows[0].sel_metric||'BIC').toUpperCase();
      $('candsort').options[1].textContent='采纳优先 · '+m+' 递进';
      // 口径说明由服务端给（fit_engine.decide 的 metric_note）：最小二乘表里
      // rmse 不加权、BIC 与 Rwp_w 加权，三者可以合法地给出相反的先后。
      const mn=(d.metric_note||'').trim();
      $('candsort').title='第二项与出图工具栏「模型」下拉一致：采纳模型置顶，'
        +'其余按拟合引擎自己的口径（'+m+'）补齐；最小二乘=加权 BIC、'
        +'bmdrt 全自动=ELPD、贝叶斯混池=RMSE'
        +(mn?'\n'+mn:'')
        +'\n注意：表格默认排序（加权残差）与「采纳优先」的顺序不同是正常的，'
        +'前者回答「谁贴得更准」，后者回答「引擎采纳了谁」。';
      // bmdrt 全自动默认就按采纳优先：ELPD 只用于候选间相对排序，
      // 采纳行是该引擎按三层门禁+配对 LOO 选出的，放第一行更符合阅读顺序。
      if(m==='ELPD' && $('candsort').value==='rwp')$('candsort').value='sel';
    }
    $('ncand').textContent=candRows.length;updateNavProgress();
    // 换谱时只保留本谱仍存在的勾选；首次进来默认选第一名，预览不至于空着
    candPicked=new Set([...candPicked].filter(m=>candRows.some(r=>r.model===m)));
    candExpanded=new Set([...candExpanded].filter(m=>candRows.some(r=>r.model===m)));
    if(!candPicked.size&&candRows.length)candPicked.add(candRows[0].model);
    candPaint();
    const g=(d.groups||[]);
    const pr=(d.pruned||[]).length;
    msg($('candmsg'),candRows.length
      ?`共 ${candRows.length} 个候选`+(g.length?`，其中 ${g.length} 组是同一解（≡ 标记）`:'')
        +(pr?`，另有 ${pr} 个被剪枝未跑`:'')
      :'该结果没有候选');
    candDraw();
  }).catch(e=>{
    if(seq!==candReq)return;
    // 读取失败时清掉旧谱的表格与预览，否则会显示「下拉是 A 谱、表里是 B 谱」
    candRows=[];candPicked.clear();candExpanded.clear();candPaint();updateNavProgress();
    $('candimg').classList.add('hide');$('candph').classList.remove('hide');
    $('candprevnote').textContent='';
    msg($('candmsg'),'读候选失败：'+e.message,true);
  });
}
if($('candsel'))$('candsel').onchange=()=>{candPicked.clear();candExpanded.clear();candId=null;loadCand();};
if($('canddraw'))$('canddraw').onclick=()=>candDraw();
if($('candsort'))$('candsort').onchange=()=>candPaint();  // 排序即时生效，不用重载数据
if($('candselall'))$('candselall').onclick=()=>{candRows.forEach(r=>candPicked.add(r.model));candPaint();candDraw();};
if($('candclear'))$('candclear').onclick=()=>{candPicked.clear();candPaint();$('candimg').classList.add('hide');$('candph').classList.remove('hide');$('candprevnote').textContent='';};
if($('candimg')){
  $('candimg').addEventListener('click',()=>window.open($('candimg').src,'_blank'));
  $('candimg').addEventListener('error',()=>{
    if($('candimg').classList.contains('hide'))return;
    $('candimg').classList.add('hide');$('candph').classList.remove('hide');
    msg($('candprevnote'),'绘图失败：检查是否已勾选候选模型，或刷新后重试',true);
  });
}
// 步骤页切换：01 导入数据 / 02 拟合与 KK / 03 结果与出图 / 04 结果明细 / 05 候选模型
const PAGE_IDS=['sec-work','sec-fit','sec-plot','sec-table','sec-cand'];
let currentPage='sec-work';
function navDone(id){
  switch(id){
    case 'sec-work': return specs.length>0;
    case 'sec-fit': return results.length>0;
    case 'sec-plot': return !!lastKind && !$('plot').classList.contains('hide');
    case 'sec-table': return results.length>0;
    case 'sec-cand': return candRows.length>0;
    default: return false;
  }
}
function updateNavProgress(){
  document.querySelectorAll('.navitem').forEach(a=>{
    const id=a.dataset.target;
    a.classList.toggle('done',navDone(id));
    a.classList.toggle('on',id===currentPage);
  });
}
// 旧 hash 兼容：#sec-check 是「谱体检」独立页时代留下的，现已并入 02
const LEGACY_PAGE={'sec-import':'sec-work','sec-run':'sec-work','sec-check':'sec-fit'};
function goPage(id,store=true){
  id=LEGACY_PAGE[id]||id;
  if(!PAGE_IDS.includes(id))id='sec-work';
  document.querySelectorAll('.page').forEach(p=>p.classList.toggle('on',p.id===id));
  currentPage=id;
  updateNavProgress();
  document.querySelectorAll('.navitem').forEach(a=>{
    if(a.dataset.target===id)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');
  });
  if(store){try{history.replaceState(null,'','#'+id)}catch(e){location.hash=id}}
  // 结果还没到时别抢跑：refresh() 拿到结果后会再拉一次候选页
  if(id==='sec-cand'&&results.length)loadCand();
  window.scrollTo(0,0);
  requestAnimationFrame(updateBackToPlot);
}
document.querySelectorAll('.navitem').forEach(a=>a.addEventListener('click',e=>{e.preventDefault();goPage(a.dataset.target);}));
document.querySelectorAll('[data-goto]').forEach(b=>b.addEventListener('click',()=>goPage(b.dataset.goto)));
const initPage=location.hash.replace('#','');
goPage(PAGE_IDS.includes(LEGACY_PAGE[initPage]||initPage)?(LEGACY_PAGE[initPage]||initPage):'sec-work',false);
window.addEventListener('hashchange',()=>{const h=location.hash.replace('#','');if(PAGE_IDS.includes(LEGACY_PAGE[h]||h))goPage(h,false);});
// 说明开关：顶栏与页头多个入口共用同一份状态，偏好记在本机
function syncNoteToggle(){
  const shown=!document.documentElement.classList.contains('nonotes');
  document.querySelectorAll('[data-notetoggle]').forEach(b=>{
    const mini=b.classList.contains('notebtn');
    b.setAttribute('aria-pressed',shown?'true':'false');
    b.textContent=mini?(shown?'? 收起':'? 说明'):(shown?'说明 · 开':'说明');
    b.title=shown?'收起参数说明、公式与判据提示':'显示参数说明、公式与判据提示（默认隐藏）';
  });
}
function toggleNotes(){
  const hidden=document.documentElement.classList.toggle('nonotes');
  try{localStorage.setItem('eis_show_notes',hidden?'0':'1')}catch(e){}
  syncNoteToggle();
}
document.querySelectorAll('[data-notetoggle]').forEach(b=>b.onclick=toggleNotes);
syncNoteToggle();
// 侧边栏收起/展开：偏好记本机；收起后仍可用「去拟合 / 去出图」等按钮换页
function syncNavToggle(){
  const c=document.documentElement.classList.contains('side-collapsed');
  const b=$('navtoggle');
  b.setAttribute('aria-pressed',c?'true':'false');
  b.title=c?'展开侧边栏':'收起侧边栏';
  b.setAttribute('aria-label',b.title);
}
try{if(localStorage.getItem('eis_side_collapsed')==='1')document.documentElement.classList.add('side-collapsed')}catch(e){}
$('navtoggle').onclick=()=>{
  const c=document.documentElement.classList.toggle('side-collapsed');
  try{localStorage.setItem('eis_side_collapsed',c?'1':'0')}catch(e){}
  syncNavToggle();requestAnimationFrame(syncPlotTools);
};
syncNavToggle();
// 窗口控制：有桌面封装（pywebview / Electron 预加载）时调真实窗口 API；
// 浏览器直接打开时降级为页面内模拟。封装侧实现同名方法即可无缝接管。
function desktopApi(){return window.eisDesktop||(window.pywebview&&window.pywebview.api)||null}
// 没有桌面封装（含 Edge/Chrome --app 窗口）时，外壳已有标题栏，
// 页面内那组最小化/最大化/关闭按钮就是重复的，直接隐藏。
if(!desktopApi())document.documentElement.classList.add('browser-shell');
// WebView2 壳的 JS API 注入略晚于脚本执行，注入完成后再显示窗口按钮
window.addEventListener('pywebviewready',()=>{
  document.documentElement.classList.remove('browser-shell');
  syncWinMax();
});
function wcMinimize(){
  const a=desktopApi();
  if(a&&typeof a.minimize==='function'){a.minimize();return}
  document.body.classList.add('win-min');
}
function wcRestore(){document.body.classList.remove('win-min')}
function wcMaximize(){
  const a=desktopApi();
  if(a&&typeof a.toggleMaximize==='function'){a.toggleMaximize();syncWinMax();return}
  if(a&&typeof a.maximize==='function'){a.maximize();syncWinMax();return}
  if(document.fullscreenElement){document.exitFullscreen().catch(()=>{});return}
  document.documentElement.requestFullscreen().catch(()=>{
    const on=document.documentElement.classList.toggle('win-max');
    msg($('st'),on?'已最大化（页面模式）':'已还原（页面模式）');
    syncWinMax();
  });
}
function syncWinMax(){
  const on=!!document.fullscreenElement||document.documentElement.classList.contains('win-max');
  const b=$('wcmax');
  b.textContent=on?'⧉':'□';
  b.title=on?'还原':'最大化';
  b.setAttribute('aria-label',b.title);
  b.setAttribute('aria-pressed',on?'true':'false');
}
function wcClose(){
  const a=desktopApi();
  if(a&&typeof a.close==='function'){a.close();return}
  document.body.classList.add('win-closed');
}
$('tm_edit').onclick=()=>{if($('legend_edit'))$('legend_edit').click();};
$('tm_window').onclick=()=>wcMaximize();
$('tm_help').onclick=()=>{if($('notetoggle'))$('notetoggle').click();};
$('tm_about').onclick=aboutOpen;
$('wcmin').onclick=wcMinimize;
$('wcmax').onclick=wcMaximize;
$('wcclose').onclick=wcClose;
$('windock').onclick=wcRestore;
$('windock').onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();wcRestore()}};
$('winreopen').onclick=()=>document.body.classList.remove('win-closed');
document.addEventListener('fullscreenchange',syncWinMax);
// 封装侧可直接调用：window.eisWindowControls.minimize() / toggleMaximize() / close()
window.eisWindowControls={minimize:wcMinimize,restore:wcRestore,toggleMaximize:wcMaximize,close:wcClose,isMaximized:()=>!!document.fullscreenElement||document.documentElement.classList.contains('win-max')};
syncWinMax();
// 样式工具条换行后高度会变，图区高度跟着它走，避免预览被挤扁
function syncPlotTools(){
  const sb=document.querySelector('.stylebar');
  if(!sb)return;
  // 44px 是原来单行工具条的高度：只补多出来的行高，别把图区撑出空白
  const extra=Math.max(0,Math.ceil(sb.getBoundingClientRect().height)-44);
  document.documentElement.style.setProperty('--plottools',extra+'px');
}
window.addEventListener('resize',syncPlotTools);
syncPlotTools();
function setStageEmpty(empty){
  const st=$('card-results'), sb=document.querySelector('.stage-body');
  if(st)st.classList.toggle('empty-plot',!!empty);
  if(sb)sb.classList.toggle('empty',!!empty);
}
setStageEmpty(true);
/* ================== 可视化电路搭建器 ==================
   把 EIS 等效电路「画」出来：点按钮往链尾加元件、插并联组，树形结构
   （串联链 = 一行；并联组 = 一列支路）实时同步成右侧电路串与 SVG 预览。
   生成的串与手写完全同源（走同一个 parse），只是不用记语法；
   反过来也能把已有串读回树里再改。

   文法提醒（ls_topo.parse）：| 比 + 结合得紧，所以
     串联里嵌并联必须括号：(Q|R)
     并联里嵌串联必须括号：(R+Q)
   本文件生成的串两处都补了括号，不必记这条。
   ------------------------------------------------------------------ */
const CB_ELS=[['R','电阻'],['Q','CPE'],['C','电容'],['L','电感'],
              ['W','半无限扩散'],['Ws','有限长透射'],['Wo','有限长阻挡'],
              ['RL','漏电电感'],['Qw','扩散CPE']];
const CB_ELEMS=new Set(CB_ELS.map(e=>e[0]));
const CB_MAXD=3, CB_MAXBR=4;
const CB_PRESET=[
  ['一个弧 R‖CPE','R+(Q|R)'],
  ['一个弧 + 感抗支路 L','R+(Q|(R+L))'],
  ['一个弧 + 串联 L','R+L+(Q|R)'],
  ['两级 ZARC','R+(Q|(R+(Q|R)))'],
  ['两级 ZARC + L 支路','R+(Q|(R+(Q|R))|(R+L))'],
  ['弧 + 半无限 W','R+(Q|(R+W))'],
  ['弧 + 有限长 Ws','R+(Q|(R+Ws))'],
  ['弧 + 漏电 RL','R+(Q|(R+RL))'],
  ['并联 RC + 并联 RQ','R+(R|C)+(R|Q)'],
];
let cbTree=null, cbCheckTimer=null, cbUndo=[], cbRedo=[], cbLastCheck=null;
const CB_UNDO_MAX=60;

function cbEl(k){return{k:k};}
function cbS(ch){return{t:'s',ch:ch||[]};}
function cbP(ch){return{t:'p',ch:ch||[]};}
function cbClone(n){
  if(!n)return n;
  return n.k?{k:n.k}:{t:n.t,ch:(n.ch||[]).map(cbClone)};
}
function cbSnap(){return cbClone(cbTree);}
function cbPushUndo(){cbUndo.push(cbSnap());if(cbUndo.length>CB_UNDO_MAX)cbUndo.shift();cbRedo=[];}

/* 同类型嵌套压平：并联里套并联、串联里套串联都合并成一层，
   否则界面上会出现「并联1」套「并联1」这种没意义的结构 */
function cbNorm(n){
  if(!n||n.k)return n;
  const ch=[];
  (n.ch||[]).forEach(c=>{
    const x=cbNorm(c);
    if(!x)return;
    if(x.t===n.t)ch.push(...x.ch); else ch.push(x);
  });
  // 并联的每条支路必须是一条**链**（有 .ch）。解析器把 `Q|R` 直接建成
  // 叶子做支路，而左侧编辑器是拿 .ch 逐条渲染支路的——叶子没有 .ch，
  // 那条支路就整个消失（`R+(Q|(R+(Q|R))|(R+L))` 打开后第 1 支路是空的，
  // 右侧图却画着 CPE，因为 cbR 有 if(n.k) 分支）。这里统一包成单元素链。
  if(n.t==='p')ch.forEach((c,i)=>{ if(c&&c.k)ch[i]=cbS([c]); });
  return {t:n.t,ch:ch};
}

/* spec 串 → 树。与 ls_topo.parse 同一套递归下降；解析失败返回 null
   （不抛异常——用户正在手打的半截串不该炸界面） */
function cbParseSpec(src){
  let s=String(src||'').replace(/\s+/g,'');
  if(!s)return null;
  s=s.replace(/ARC/g,'(R|Q)').replace(/RC/g,'(R|C)').replace(/CPE/g,'Q');
  const tk=s.match(/Wo|Ws|Qw|RL|\|\||[|()+]|[RQCLW]/g)||[];
  if(tk.join('')!==s)return null;
  let i=0;
  const peek=()=>tk[i], take=()=>tk[i++];
  function factor(){
    const t=take();
    if(t==='('){const n=expr();if(take()!==')')throw 0;return n;}
    if(CB_ELEMS.has(t))return cbEl(t);
    throw 0;
  }
  function term(){
    let n=factor();
    while(peek()==='|'||peek()==='||'){take();n=cbP([n,factor()]);}
    return n;
  }
  function expr(){
    let n=term();
    while(peek()==='+'){take();n=cbS([n,term()]);}
    return n;
  }
  try{
    const r=expr();
    return i===tk.length?cbNorm(r):null;
  }catch(e){return null;}
}

/* 树 → spec 串 */
function cbSpecOf(n){
  if(!n)return '';
  if(n.k)return n.k;
  const kids=(n.ch||[]).filter(Boolean);
  if(!kids.length)return '';
  // 单元素链（cbNorm 给并联支路补的壳）直接吐孩子的串，别包成 (Q)
  if(kids.length===1)return cbSpecOf(kids[0]);
  const parts=[];
  kids.forEach(c=>{
    const s=cbSpecOf(c);
    if(!s)return;
    // 单元素支路（cbNorm 给并联支路补的壳）不加括号：`Q` 要写成 Q 而不是 (Q)，
    // 否则打开弹窗就把用户的电路串改写成 R+((Q)|(R)) 这种形式。
    const one=(c.ch||[]).length===1?c.ch[0]:null;
    const bare=!!(one&&one.k);
    if(n.t==='s')parts.push(c.t==='p'?'('+s+')':s);
    else parts.push((c.t==='s'&&!bare)?'('+s+')':s);
  });
  return parts.join(n.t==='s'?'+':'|');
}

function cbH(s){return String(s).replace(/[&<>"]/g,
  c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}


/* ---- 编辑器（DOM） ---- */
function cbX(p,act,t,txt,cls){
  return '<button type="button" class="cbx'+(cls?' '+cls:'')+'" data-act="'+act+'" data-p="'+p
    +'" title="'+cbH(t)+'" aria-label="'+cbH(t)+'">'+txt+'</button>';
}
function cbItemHTML(c,p,depth){
  if(c.k){
    return '<span class="cbchip" data-p="'+p+'" data-k="'+c.k+'"><b title="'+cbH(CB_ELS.find(e=>e[0]===c.k)[1])+'">'+c.k+'</b>'
      +cbX(p,'up','上移','↑')+cbX(p,'dn','下移','↓')+cbX(p,'del','删除','×','cbxdel')
      +'</span>';
  }
  const brs=c.ch.map((b,bi)=>{
    const bp=p+'.'+bi;
    return '<div class="cbbr"><span class="cbbrn" title="支路 '+(bi+1)+'">'+(bi+1)+'</span>'
      +cbChainHTML(b,bp,depth+1,true)
      +(c.ch.length>2?cbX(bp,'delbr','删除这条支路','×','cbxdel'):'')
      +'</div>';
  }).join('');
  return '<span class="cbchip cbp ispar" data-p="'+p+'">'
    +'<span class="cbh"><span class="cbname" title="并联组：各支路两端连在一起">并联 '+c.ch.length+'</span>'
    +cbX(p,'up','上移','↑')+cbX(p,'dn','下移','↓')+cbX(p,'del','删除整组','×','cbxdel')
    +'</span><div class="cbpbox">'+brs
    +(c.ch.length<CB_MAXBR?'<div class="cbbr cbaddrow"><button type="button" class="mini" data-act="addbr" data-p="'+p+'" title="再加一条支路">+ 支路</button></div>':'')
    +'</div></span>';
}
/* 每条链的「加元件」区：平时只留一个「＋ 添加」小按钮，点开才展开 9 种元件与
   +并联（再点收起）。以前每条支路常驻 4~9 个 +R +Q … 按钮，3 条支路的嵌套结构
   光按钮就占三行，和元件 chip 抢视觉。展开状态按链路径记。 */
let cbExpanded={};
function cbChainHTML(node,path,depth){
  const items=(node.ch||[]).map((c,i)=>
    cbItemHTML(c,path?path+'.'+i:''+i,depth)).join('');
  // 顶层链的「加元件」由上方工具盘负责，树里不再放第二套（否则会折行游离在并联组下面）
  if(path==='')return '<div class="cbchain cbchainroot">'+items+'</div>';
  const key=path||'~';
  const open=!!cbExpanded[key];
  let add='';
  if(open){
    add=CB_ELS.map(([k,t])=>
      '<button type="button" class="mini cbel" data-act="el" data-p="'+path+'" data-k="'+k
      +'" title="加一个 '+t+'（'+k+'）">+'+k+'</button>').join('')
      +(depth<CB_MAXD?'<button type="button" class="mini cbel cbelpar" data-act="par" data-p="'+path
         +'" title="加一个并联组（默认 R‖CPE 两条支路）">+并联</button>':'');
  }
  const tog='<button type="button" class="mini cbel cbcoll" data-act="cbmore" data-p="'+path
    +'" title="'+(open?'收起添加面板':'往这条链加元件或并联组')+'" aria-expanded="'+(open?'true':'false')+'">'
    +(open?'收起':'＋ 添加')+'</button>';
  return '<div class="cbchain">'+items+'<span class="cbadd'+(open?' open':'')+'">'+add+tog+'</span></div>';
}
function cbChainAt(path){
  if(path===''||path==null)return cbTree;
  let n=cbTree;
  for(const i of String(path).split('.'))n=(n&&n.ch)?n.ch[+i]:null;
  return n;
}
function cbItemAt(path){
  const idx=String(path).split('.').map(Number);
  let n=cbTree;
  for(let i=0;i<idx.length-1;i++)n=n.ch[idx[i]];
  return {par:n,i:idx[idx.length-1]};
}

/* ---- 预览（内联 SVG，按电路串的读法布局：串联横排、并联上下叠） ---- */
const CB_EW=46, CB_EH=26, CB_SG=18, CB_BG=14, CB_BUS=12;
function cbM(n){
  if(!n||n.k)return{w:CB_EW,h:CB_EH};
  if(n.t==='s'){
    let w=0,h=CB_EH;
    (n.ch||[]).forEach((c,i)=>{const m=cbM(c);w+=m.w+(i?CB_SG:0);h=Math.max(h,m.h);});
    return {w:Math.max(w,CB_EW),h:h};
  }
  let w=CB_EW,h=0;
  (n.ch||[]).forEach((c,i)=>{const m=cbM(c);w=Math.max(w,m.w);h+=m.h+(i?CB_BG:0);});
  return {w:w+2*CB_BUS,h:Math.max(h,CB_EH)};
}
function cbL(x1,y1,x2,y2){
  // SVG 里 <line> 的 stroke 初值是 none——不显式给就是**完全不可见**。
  // 元件符号（cbGlyph）都带内联 stroke="currentColor"，所以只画元件时看着
  // 还行，但导线全部隐形，整个图变成一堆浮着的符号。这里补上描边。
  // 另外零长度线段（两条支路重合时 cbL(a,b,a,b) 会出现）配 linecap="round"
  // 会被浏览器画成一个小圆点，看着像多了个节点，直接不输出。
  if(Math.abs(x1-x2)<0.05 && Math.abs(y1-y2)<0.05) return '';
  return '<line x1="'+x1.toFixed(1)+'" y1="'+y1.toFixed(1)+'" x2="'
    +x2.toFixed(1)+'" y2="'+y2.toFixed(1)+'" stroke="currentColor" '
    +'stroke-width="1.5" stroke-linecap="round"/>';
}
function cbGlyph(k,cx,cy){
  const hw=CB_EW/2, x0=cx-hw, x1=cx+hw;
  const ink='stroke="currentColor" stroke-width="1.5" fill="none" stroke-linecap="round"';
  let g='';
  // 元件本体的左右边界。引线由末尾统一补——本体没画到槽边界就会留一个
  // 几像素的断口，看着像导线没接上（R 原来就是这样：锯齿总宽 42，槽宽 46）。
  let lx=x0, rx=x1;
  if(k==='R'){
    // 锯齿总宽必须正好 = CB_EW：6+4+8+8+8+4+8 = 46
    g='<path d="M'+x0+','+cy+' h6 l4,-7 l8,14 l8,-14 l8,14 l4,-7 h8" '+ink+'/>';
  }else if(k==='C'){
    lx=cx-3; rx=cx+3;
    g='<path d="M'+lx+','+(cy-8)+' V'+(cy+8)+' M'+rx+','+(cy-8)
     +' V'+(cy+8)+'" '+ink+'/>';
  }else if(k==='Q'){
    // CPE = 两块**平行斜板** `//`，与后端 circuit_draw 的 cpe_h() 和
    // _draw_custom 的 plates() 同一个符号。三处必须一致——早先前端画成
    // 「竖板+斜板」(`|/`)，同一个电路在弹窗里和导出图里长得不一样。
    // 不能画成倒八 `\ /`：那是可变电容，CPE 的约定就是 //。
    // 两块板对称在 cx±4.5，各上下偏 1.8px（约 12°，与后端 d/h 同比例）。
    lx=cx-5; rx=cx+5;
    g='<path d="M'+(cx-6.3)+','+(cy+8)+' L'+(cx-2.7)+','+(cy-8)+'" '+ink+'/>'
     +'<path d="M'+(cx+2.7)+','+(cy+8)+' L'+(cx+6.3)+','+(cy-8)+'" '+ink+'/>';
  }else if(k==='L'){
    lx=cx-15; rx=cx+15;
    g='<path d="M'+lx+','+cy+' a5,6 0 0 1 10,0 a5,6 0 0 1 10,0'
     +' a5,6 0 0 1 10,0" '+ink+'/>';
  }else{
    const bw=k.length>1?40:30;
    lx=cx-bw/2; rx=cx+bw/2;
    g='<rect x="'+lx+'" y="'+(cy-9)+'" width="'+bw
     +'" height="18" rx="3" '+ink+'/>'
     +'<text x="'+cx+'" y="'+(cy+4)+'" text-anchor="middle" font-size="10" '
     +'fill="currentColor">'+k+'</text>';
  }
  if(lx>x0)g=cbL(x0,cy,lx,cy)+g;
  if(rx<x1)g=g+cbL(rx,cy,x1,cy);
  // 方框类元件（W/Wo/Ws/RL/Qw）名字已经写在框里，上面不再重复标一次
  if(k==='R'||k==='C'||k==='Q'||k==='L'){
    g+='<text x="'+cx+'" y="'+(cy-14)+'" text-anchor="middle" font-size="9" '
      +'fill="currentColor" opacity=".72">'+(k==='Q'?'CPE':k)+'</text>';
  }
  return g;
}
function cbR(n,x,cy){
  if(!n)return '';
  if(n.k)return cbGlyph(n.k,x+CB_EW/2,cy);
  const m=cbM(n);
  let out='';
  if(n.t==='s'){
    let cx=x;
    (n.ch||[]).forEach((c,i)=>{
      const cm=cbM(c);
      if(i){out+=cbL(cx,cy,cx+CB_SG,cy);cx+=CB_SG;}
      out+=cbR(c,cx,cy);
      cx+=cm.w;
    });
    return out;
  }
  const inner=m.w-2*CB_BUS;
  let yy=cy-m.h/2, yTop=null, yBot=null;
  (n.ch||[]).forEach(c=>{
    const cm=cbM(c);
    const bcy=yy+cm.h/2;
    const bx=x+CB_BUS+(inner-cm.w)/2;
    out+=cbL(x+CB_BUS,bcy,bx,bcy);
    out+=cbR(c,bx,bcy);
    out+=cbL(bx+cm.w,bcy,x+m.w-CB_BUS,bcy);
    if(yTop===null)yTop=bcy;
    yBot=bcy;
    yy+=cm.h+CB_BG;
  });
  out+=cbL(x+CB_BUS,yTop,x+CB_BUS,yBot);
  out+=cbL(x+m.w-CB_BUS,yTop,x+m.w-CB_BUS,yBot);
  out+=cbL(x,cy,x+CB_BUS,cy);
  out+=cbL(x+m.w-CB_BUS,cy,x+m.w,cy);
  return out;
}
function cbSVG(tree){
  if(tree===undefined)tree=cbTree;
  if(!tree||(!tree.k&&!(tree.ch||[]).length))return '';
  const m=cbM(tree), lead=18, pad=10, top=22;
  const W=m.w+2*lead+2*pad, H=m.h+top+pad;
  const x=pad+lead, cy=top+m.h/2;
  let body=cbR(tree,x,cy);
  body+=cbL(pad,cy,x,cy)+cbL(x+m.w,cy,x+m.w+lead,cy);
  body+='<circle cx="'+pad+'" cy="'+cy+'" r="2.2" fill="currentColor"/>'
      + '<circle cx="'+(x+m.w+lead)+'" cy="'+cy+'" r="2.2" fill="currentColor"/>';
  let lbl='';
  // 端口标注：左端带一个「高频」小字，方向感更明确
  lbl+='<text x="'+pad+'" y="'+(H-2)+'" text-anchor="middle" font-size="8" fill="currentColor" opacity=".55">高频</text>';
  lbl+='<text x="'+(x+m.w+lead)+'" y="'+(H-2)+'" text-anchor="middle" font-size="8" fill="currentColor" opacity=".55">低频</text>';
  // 小电路放大到约面板宽度（不超 1.6 倍），大电路按 100% 宽适配并限高 30vh
  const idealW=Math.min(560, Math.max(140, 140*Math.ceil(W/140)));
  const w=Math.min(600, Math.max(180, W*1.25));
  return '<svg viewBox="0 0 '+W.toFixed(0)+' '+H.toFixed(0)
    +'" width="'+w.toFixed(0)+'" height="'+(H*w/W).toFixed(0)+'" preserveAspectRatio="xMidYMid meet" '
    +'xmlns="http://www.w3.org/2000/svg" class="cbsvg" role="img" aria-label="电路预览">'+body+lbl+'</svg>';
}

/* 元件计数（用于顶部摘要与按钮徽标） */
function cbCount(n){
  const c={el:0,par:0,depth:0,nest:0};
  (function w(x,d){
    if(!x)return;
    if(x.k){c.el++;return;}
    if(x.t==='p'){c.par++;c.depth=Math.max(c.depth,d);}
    (x.ch||[]).forEach(y=>w(y,x.t==='p'?d+1:d));
  })(n,0);
  c.nest=c.depth;
  return c;
}

/* ---- 校验：参数名与个数走服务端 assign_params，前端不重复实现命名规则 ---- */
function cbCheck(spec){
  clearTimeout(cbCheckTimer);
  const el=$('cbstat'), inp=$('cbspec');
  if(!el)return;
  if(!spec){
    el.className='msg note cbstatline';el.textContent='空电路：至少加一个元件才能应用';inp&&inp.classList.remove('bad');
    $('cbapply').disabled=true;return;
  }
  cbCheckTimer=setTimeout(()=>{
    const adv=$('customadv')&&$('customadv').checked;
    fetch('/api/custom/check',{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({spec:spec,n_max:adv?1.5:1.0,neg_r:!!adv})})
      .then(r=>r.json()).then(d=>{
        if(!$('cbmask')||$('cbmask').classList.contains('hide'))return;
        if($('cbspec').value.trim()!==spec)return;   // 过期的回应直接丢
        if(d.ok){
          const names=(d.names||[]).map(n=>'<span class="cbpname">'+cbH(n)+'</span>').join(' ');
          el.className='msg note cbstatline ok';
          el.innerHTML='✓ <b>可解析</b> · '+d.nparam+' 个参数：'+names;
          inp&&inp.classList.remove('bad');
          $('cbapply').disabled=false;
        }else{
          el.className='msg note cbstatline bad';
          el.innerHTML='✗ <b>解析失败</b>：'+cbH(d.error||'无法解析');
          inp&&inp.classList.add('bad');
          $('cbapply').disabled=true;
        }
      }).catch(err=>{
        el.className='msg note cbstatline bad';el.textContent='校验失败：'+err;
      });
  },180);
}

function cbSummary(){
  const c=cbCount(cbTree);
  const el=$('cbsum');
  if(!el)return;
  if(!c.el){el.innerHTML='<span class="cbwarn">空电路</span>';return;}
  el.innerHTML='<span><b>'+c.el+'</b> 个元件</span>'
    +(c.par?'<span>· <b>'+c.par+'</b> 个并联组</span>':'')
    +(c.depth?'<span>· 最深 <b>'+c.depth+'</b> 层</span>':'');
}

/* 当前树与某个常用拓扑完全一致时高亮该 chip（改过之后自动取消高亮） */
function cbMarkPreset(spec){
  const chips=$('cbchips');if(!chips)return;
  let hit=-1;
  CB_PRESET.forEach((p,i)=>{if(hit<0&&spec===p[1])hit=i;});
  chips.querySelectorAll('button[data-preset]').forEach(b=>{
    const on=(+b.dataset.preset===hit);
    b.classList.toggle('on',on);
    b.setAttribute('aria-pressed',on?'true':'false');
  });
}

function cbDraw(opts){
  opts=opts||{};
  cbTree=cbNorm(cbTree)||cbS([]);
  const ed=$('cbedit');
  if(cbTree.ch.length===0){
    ed.innerHTML='<div class="cbempty"><b>空电路。</b>点上方工具盘里的 <b>+R</b> / <b>+Q</b> 等按钮，或从「常用拓扑」里选一个起点；也可以直接在右侧输入电路串后点「用这串重建」。</div>';
  }else{
    ed.innerHTML=cbChainHTML(cbTree,'',0);
  }
  const spec=cbSpecOf(cbTree);
  $('cbspec').value=spec;
  $('cbview').innerHTML=cbTree.ch.length?cbSVG():'<div class="cbempty">还没有电路</div>';
  const c=cbCount(cbTree);
  const dep=$('cbdepths');
  if(dep)dep.textContent=c.par?'并联组 '+c.par+' 个 · 最深 '+c.depth+' 层':'';
  const hint=$('cbcfghint');
  if(hint)hint.textContent='最多 '+CB_MAXD+' 层嵌套 · 每组最多 '+CB_MAXBR+' 条支路';
  $('cbundo').disabled=!cbUndo.length;
  $('cbredo').disabled=!cbRedo.length;
  // 先按本地语法判断启用/禁用，等服务端回包再按校验结果收紧
  const localOK=!!spec&&!!cbParseSpec(spec);
  $('cbapply').disabled=!localOK;
  $('cbmcopy').disabled=!spec;
  $('cbsvgdl').disabled=!spec;
  cbSummary();
  cbMarkPreset(spec);
  cbCheck(spec);
  if(!opts.keepMsg){
    const m=$('cbmsg');m.className='msg';m.textContent='';
  }
}

/* 在顶部链尾加一个元件（工具盘用） */
function cbAddTopEl(k){
  if(!cbTree)cbTree=cbS([]);
  cbPushUndo();
  cbTree.ch.push(cbEl(k));
  cbDraw();
}
function cbAddTopPar(){
  if(!cbTree)cbTree=cbS([]);
  cbPushUndo();
  cbTree.ch.push(cbP([cbS([cbEl('R')]),cbS([cbEl('Q')])]));
  cbDraw();
}

let cbMsgTimer=null;
function cbSay(text,cls){
  const m=$('cbmsg');
  if(!m)return;
  clearTimeout(cbMsgTimer);
  m.className='msg'+(cls?' '+cls:'');
  m.textContent=text||'';
}
function cbSayTimed(text,cls,ms){
  cbSay(text,cls);
  cbMsgTimer=setTimeout(()=>{const m=$('cbmsg');if(m&&m.textContent===text){m.className='msg';m.textContent='';}},ms||4000);
}

function cbOpen(){
  const cur=($('customspec')&&$('customspec').value.trim())||'';
  const t=cur?cbParseSpec(cur):null;
  // 现有串能读回来就接着改；读不回来就从最常见的单弧起步——但**必须说出来**。
  // 之前是静默落回默认拓扑：输入框写着 `R+(Q|(R)+W`（缺一个右括号），弹窗里
  // 却显示 `R+(Q|R)`，看着像「两者不一致」，用户会以为是自己搭的电路被吞了。
  cbTree=t||cbS([cbEl('R'),cbP([cbS([cbEl('Q')]),cbS([cbEl('R')])])]);
  cbUndo=[];cbRedo=[];cbExpanded={};
  $('cbmask').classList.remove('hide');
  cbDraw({keepMsg:true});
  if(cur&&!t){
    cbSay('输入框里的串读不了：'+cur
      +'（括号没配对或元件名不在 R C Q Qw W Wo Ws L RL 之内）。这里给的是「一个弧 R‖CPE」的起点——改好后点「应用到自定义电路」再覆盖。','err');
  }else{
    cbSay('');
  }
  setTimeout(()=>{try{$('cbedit').focus();}catch(e){}},30);
}
function cbClose(){
  $('cbmask').classList.add('hide');
  const pop=$('cbpop');if(pop)pop.classList.add('hide');
  const mb=$('cbmenu');if(mb)mb.setAttribute('aria-expanded','false');
  const hp=$('cbhelp');if(hp)hp.classList.add('hide');
}

/* 从主界面自定义输入框/下拉/工具盘里来的操作统一走这里，保证撤销栈只记真实改动 */
function cbMut(fn){
  cbPushUndo();
  fn();
  cbDraw();
}

(function(){
  if(!$('cbmask'))return;
  /* 常用拓扑芯片 + 下拉 */
  const chips=$('cbchips');
  if(chips){
    chips.innerHTML=CB_PRESET.map((p,i)=>'<button type="button" class="cbchipbtn" data-preset="'+i
      +'" aria-pressed="false" title="'+cbH(p[0])+'：'+cbH(p[1])+'">'+cbH(p[0])+'</button>').join('');
  }
  function applyPreset(i){
    const t=cbParseSpec(CB_PRESET[i][1]);
    if(!t)return;
    cbExpanded={};
    cbMut(()=>{cbTree=t;});
    cbSayTimed('已套用常用拓扑：'+CB_PRESET[i][0]+'（可继续修改）','ok',2500);
  }
  function onMaskClick(e){
    const pb=e.target.closest('button[data-preset]');
    if(pb){applyPreset(+pb.dataset.preset);return;}
    const tb=e.target.closest('#cbpal button[data-act]');
    if(!tb)return;
    if(tb.dataset.act==='topel')cbAddTopEl(tb.dataset.k);
    else if(tb.dataset.act==='toppar')cbAddTopPar();
  }
  $('cbmask').addEventListener('click',onMaskClick);

  /* 顶部工具盘：追加到顶层串联链尾 */
  const pal=$('cbpal');
  if(pal){
    pal.innerHTML='<span class="cblab">顶层链追加 →</span>'
      +CB_ELS.map(([k,t])=>'<button type="button" class="mini cbel" data-act="topel" data-k="'+k
         +'" title="在顶部串联链末尾加一个 '+t+'（'+k+'）">+'+k+'</button>').join('')
      +'<button type="button" class="mini cbel cbelpar" data-act="toppar" title="在顶部串联链末尾插一个并联组（默认 R‖CPE 两条支路）">+并联</button>';
  }

  $('cbbuild').onclick=cbOpen;
  $('cbclose').onclick=cbClose;
  $('cbcancel').onclick=cbClose;
  $('cbmask').addEventListener('click',e=>{if(e.target===$('cbmask'))cbClose();});

  $('cbapply').onclick=()=>{
    const v=$('cbspec').value.trim();
    if(!v){cbSay('空电路：至少加一个元件才能应用','warn');return;}
    const st=$('cbstat');
    if(st&&st.classList.contains('bad')){
      cbSay('电路串校验未通过：按提示改对后再应用','err');return;
    }
    if(!cbParseSpec(v)){cbSay('电路串解析不了：按提示改对后再应用','err');return;}
    $('customspec').value=v;
    $('customspec').dispatchEvent(new Event('input',{bubbles:true}));
    cbClose();
  };
  function rebuildFromSpec(silent){
    const raw=$('cbspec').value;
    const t=cbParseSpec(raw);
    if(!t){
      cbSay('这串解析不了：检查括号是否配对、元件名是否在 R Q C L W Wo Ws RL Qw 之内','err');
      $('cbspec').classList.add('bad');
      $('cbapply').disabled=true;
      return false;
    }
    cbExpanded={};
    cbMut(()=>{cbTree=t;});
    $('cbspec').classList.remove('bad');
    const st=$('cbstat');if(st){st.className='msg note cbstatline';st.textContent='校验中…';}
    if(!silent)cbSayTimed('已按电路串重建','ok',2500);
    return true;
  }
  $('cbfrom').onclick=()=>rebuildFromSpec(false);
  $('cbspec').addEventListener('keydown',e=>{
    if(e.key==='Enter'){e.preventDefault();rebuildFromSpec(false);}
  });
  $('cbspec').addEventListener('input',()=>{
    const v=$('cbspec').value.trim();
    $('cbspec').classList.remove('bad');
    if(!v){$('cbapply').disabled=true;cbCheck('');return;}
    // 手动编辑串时先做轻量语法检查，点「用这串重建」或回车才真正改树
    const ok=!!cbParseSpec(v);
    $('cbspec').classList.toggle('bad',!ok&&v.length>0);
    cbCheck(v);
    $('cbapply').disabled=!ok;
    if(!ok){const el=$('cbstat');el.className='msg note cbstatline bad';el.innerHTML='✗ <b>语法错误</b>：'+cbH(v)+' 解析不了';}
  });

  $('cbclearall').onclick=()=>{
    if(!cbCount(cbTree).el)return;
    cbPushUndo();
    cbExpanded={};
    cbTree=cbS([]);
    cbDraw({keepMsg:true});
    cbSay('已清空：至少加一个元件才能应用','warn');
  };

  /* 复制串 / 导出 SVG / 更多菜单 */
  const pop=document.createElement('div');
  pop.className='cbpop hide';pop.id='cbpop';pop.setAttribute('role','menu');
  pop.innerHTML='<button type="button" role="menuitem" data-cbm="copy"><span>复制当前电路串</span><i>Ctrl+C</i></button>'
    +'<button type="button" role="menuitem" data-cbm="paste"><span>从剪贴板粘贴电路串</span><i></i></button>'
    +'<button type="button" role="menuitem" data-cbm="svg"><span>导出预览 SVG</span><i></i></button>'
    +'<hr><button type="button" role="menuitem" data-cbm="help"><span>用法说明与快捷键</span><i>?</i></button>';
  const foot=document.querySelector('#cbmask .cbfoot');
  if(foot)foot.appendChild(pop);

  function copySpec(){
    const v=$('cbspec').value.trim();
    if(!v){cbSay('当前没有电路串可复制','warn');return;}
    const done=()=>cbSayTimed('已复制：'+v,'ok',3000);
    try{
      if(navigator.clipboard&&navigator.clipboard.writeText){
        navigator.clipboard.writeText(v).then(done).catch(()=>fallback());
      }else fallback();
    }catch(e){fallback();}
    function fallback(){
      const ta=document.createElement('textarea');ta.value=v;
      ta.style.cssText='position:fixed;left:-9999px;top:0';
      document.body.appendChild(ta);ta.select();
      try{document.execCommand('copy');done();}catch(err){cbSay('复制失败，请手动选中复制','err');}
      ta.remove();
    }
  }
  async function pasteSpec(){
    try{
      const t=await navigator.clipboard.readText();
      if(!t||!t.trim()){cbSay('剪贴板里没有文本','warn');return;}
      const s=t.trim();
      if(!cbParseSpec(s)){cbSay('剪贴板内容不是合法的电路串：'+s.slice(0,60),'err');return;}
      $('cbspec').value=s;
      $('cbspec').classList.remove('bad');
      rebuildFromSpec(false);
    }catch(e){cbSay('读取剪贴板被拒绝（或浏览器不支持），请直接粘贴到电路串输入框','warn');}
  }
  function svgDownload(){
    const svg=cbSVG();
    if(!svg){cbSay('当前没有电路可导出','warn');return;}
    const blob=new Blob(['<?xml version="1.0" encoding="UTF-8"?>\n'+svg],{type:'image/svg+xml'});
    const a=document.createElement('a');
    a.href=URL.createObjectURL(blob);
    const spec=$('cbspec').value.trim().replace(/[^A-Za-z0-9_+()|.-]+/g,'_').slice(0,40)||'circuit';
    a.download='EIS_circuit_'+spec+'.svg';
    document.body.appendChild(a);a.click();a.remove();
    setTimeout(()=>URL.revokeObjectURL(a.href),3000);
    cbSayTimed('已导出 '+a.download,'ok',3000);
  }
  $('cbmcopy').onclick=copySpec;
  $('cbsvgdl').onclick=svgDownload;
  function closePop(){pop.classList.add('hide');$('cbmenu').setAttribute('aria-expanded','false');}
  $('cbmenu').onclick=e=>{
    e.stopPropagation();
    const open=!pop.classList.contains('hide');
    if(open){closePop();return;}
    const r=$('cbmenu').getBoundingClientRect();
    pop.style.left='auto';pop.style.right='0';
    pop.classList.remove('hide');
    $('cbmenu').setAttribute('aria-expanded','true');
    const pr=pop.getBoundingClientRect();
    if(pr.bottom>window.innerHeight-8||pr.top<8){pop.style.top='auto';pop.style.bottom='100%';pop.style.marginBottom='4px';}
    else{pop.style.top='100%';pop.style.bottom='auto';pop.style.marginBottom='';}
  };
  pop.addEventListener('click',e=>{
    const b=e.target.closest('button[data-cbm]');
    if(!b)return;
    closePop();
    const k=b.dataset.cbm;
    if(k==='copy')copySpec();
    else if(k==='paste')pasteSpec();
    else if(k==='svg')svgDownload();
    else if(k==='help')toggleHelp();
  });
  document.addEventListener('click',e=>{
    if(!$('cbpop').classList.contains('hide')){
      if(!pop.contains(e.target)&&e.target!==$('cbmenu')&&!$('cbmenu').contains(e.target))closePop();
    }
  });
  const help=$('cbhelp');
  function toggleHelp(){
    if(!help)return;
    help.classList.toggle('hide');
    $('cbhelpbtn').textContent=help.classList.contains('hide')?'? 帮助':'? 收起帮助';
  }
  if($('cbhelpbtn'))$('cbhelpbtn').onclick=toggleHelp;

  /* cbDraw 每次重绘；展开状态按路径存，树被重建/清空时路径会失效，统一清空 */
  function resetView(){
    cbUndo=[];cbRedo=[];cbExpanded={};
  }

  /* 撤销 / 重做 */
  function undo(){
    if(!cbUndo.length)return;
    cbRedo.push(cbSnap());
    cbTree=cbUndo.pop();
    cbDraw();
  }
  function redo(){
    if(!cbRedo.length)return;
    cbUndo.push(cbSnap());
    cbTree=cbRedo.pop();
    cbDraw();
  }
  $('cbundo').onclick=undo;
  $('cbredo').onclick=redo;

  $('cbbody').addEventListener('click',e=>{
    const b=e.target.closest('button[data-act]');
    if(!b)return;
    const act=b.dataset.act, p=b.dataset.p||'';
    if(act==='el'){
      const ch=cbChainAt(p);if(!ch)return;
      cbPushUndo();ch.ch.push(cbEl(b.dataset.k));
    }else if(act==='par'){
      const ch=cbChainAt(p);if(!ch)return;
      cbPushUndo();
      // 默认给 R‖CPE：最常用的一个弧，插进去就能用，不用再点两下
      ch.ch.push(cbP([cbS([cbEl('R')]),cbS([cbEl('Q')])]));
    }else if(act==='addbr'){
      const n=cbChainAt(p);if(!n||!n.ch||n.ch.length>=CB_MAXBR)return;
      cbPushUndo();n.ch.push(cbS([cbEl('R')]));
    }else if(act==='delbr'){
      const it=cbItemAt(p);
      if(!it.par||it.par.ch.length<=2)return;
      cbPushUndo();it.par.ch.splice(it.i,1);
    }else if(act==='del'){
      const it=cbItemAt(p);if(!it.par)return;
      cbPushUndo();it.par.ch.splice(it.i,1);
    }else if(act==='up'||act==='dn'){
      const it=cbItemAt(p);if(!it.par)return;
      const j=act==='up'?it.i-1:it.i+1;
      if(j<0||j>=it.par.ch.length)return;
      cbPushUndo();
      const t=it.par.ch[it.i];it.par.ch[it.i]=it.par.ch[j];it.par.ch[j]=t;
    }else if(act==='cbmore'){
      const key=p||'~';
      if(cbExpanded[key])delete cbExpanded[key];else cbExpanded[key]=1;
      cbDraw({keepMsg:true});return;
    }else return;
    cbDraw();
  });

  /* 键盘：Esc 关、Ctrl+Z 撤销、Ctrl+Y / Ctrl+Shift+Z 重做、Ctrl+Enter 应用、? 帮助 */
  document.addEventListener('keydown',e=>{
    if(!$('cbmask')||$('cbmask').classList.contains('hide'))return;
    const tg=e.target;
    const isSpec=tg&&tg.id==='cbspec';
    const isField=tg&&/^(input|textarea|select)$/i.test(tg.tagName||'');
    const mod=e.ctrlKey||e.metaKey;
    if(e.key==='Escape'){
      if($('cbpop')&&!$('cbpop').classList.contains('hide')){closePop();return;}
      // 输入框里按 Esc：先退出/清空焦点，不直接关整个弹窗，免得手滑丢修改
      if(isSpec&&document.activeElement===tg){tg.blur();return;}
      if(isField){tg.blur();return;}
      e.stopPropagation();cbClose();return;
    }
    if(isField){                       // 输入框/下拉内：除 Esc 与 Ctrl+Enter 交给控件自己
      if(mod&&e.key==='Enter'&&isSpec){
        e.preventDefault();rebuildFromSpec(false);return;
      }
      return;
    }
    if(e.key==='?'){e.preventDefault();toggleHelp();return;}
    if(mod&&(e.key==='z'||e.key==='Z')){
      e.preventDefault();
      if(e.shiftKey)redo();else undo();
      return;
    }
    if(mod&&(e.key==='y'||e.key==='Y')){e.preventDefault();redo();return;}
    if(mod&&e.key==='Enter'){
      e.preventDefault();
      const btn=$('cbapply');
      if(btn&&!btn.disabled)btn.click();
      return;
    }
  },true);
})();
let ptId=null, ptReq=0;
const PT_NUM=v=>{const x=Number(v);return Number.isFinite(x)?String(Number(x.toPrecision(12))):String(v)};
function ptRowHtml(i,f,zre,zim){
  return `<tr><td style="color:var(--mut-2);font-size:12px;text-align:right" class="ptidx">${i+1}</td>`
    +`<td><input class="ptinp" data-c="f" value="${esc(f)}" inputmode="decimal" aria-label="频率 Hz"></td>`
    +`<td><input class="ptinp" data-c="zre" value="${esc(zre)}" inputmode="decimal" aria-label="Zre Ω"></td>`
    +`<td><input class="ptinp" data-c="zim" value="${esc(zim)}" inputmode="decimal" aria-label="Zim Ω"></td>`
    +`<td style="padding:1px 2px;text-align:center"><button type="button" class="ptdel" title="删除这一行（改完点「应用到该谱」或「另存为新谱」才保存）" aria-label="删除这一行">×</button></td></tr>`;
}
function ptRenumber(){
  $('ptbody').querySelectorAll('tr').forEach((tr,i)=>{
    const c=tr.querySelector('.ptidx'); if(c)c.textContent=i+1;
  });
  $('ptn').textContent=$('ptbody').querySelectorAll('.ptinp[data-c="f"]').length;
}
function ptFill(f,zre,zim){
  $('ptbody').innerHTML=f.map((v,i)=>ptRowHtml(i,PT_NUM(v),PT_NUM(zre[i]),PT_NUM(zim[i]))).join('')
    ||'<tr><td colspan="5" style="color:var(--mut);font-size:12px">（空表；点「＋ 添加一行」开始）</td></tr>';
  ptRenumber();
}
function loadPoints(id){
  const seq=++ptReq;
  fetch('/api/points?id='+encodeURIComponent(id)).then(r=>{
    if(!r.ok)throw new Error('HTTP '+r.status);
    return r.json();
  }).then(d=>{
    if(seq!==ptReq)return;
    if(!d.ok)return msg($('ptmsg'),d.error||'读取失败',true);
    ptId=id;
    $('ptsrc').textContent='当前：'+d.name+'（'+d.n+' 点）· 数值可直接改，也可在表尾添加/删除行';
    ptFill(d.f,d.zre,d.zim);
    $('ptapply').disabled=false;$('ptrevert').disabled=false;$('ptnew').disabled=false;$('ptadd').disabled=false;
    msg($('ptmsg'),'');
  }).catch(e=>msg($('ptmsg'),'读取失败：'+e.message,true));
}
function ptCollect(){
  const f=[],zre=[],zim=[];let bad=0;
  $('ptbody').querySelectorAll('tr').forEach(tr=>{
    if(!tr.querySelector('.ptinp'))return;
    for(const c of ['f','zre','zim']){
      const el=tr.querySelector('.ptinp[data-c="'+c+'"]'); if(!el)continue;
      const t=el.value.trim(), x=Number(t);
      if(t===''||!Number.isFinite(x)){el.classList.add('bad');bad++;}
      else el.classList.remove('bad');
      (c==='f'?f:c==='zre'?zre:zim).push(x);
    }
  });
  return {f,zre,zim,bad};
}
$('ptbody').addEventListener('input',e=>{
  if(!e.target.classList.contains('ptinp'))return;
  const t=e.target.value.trim();
  e.target.classList.toggle('bad', t===''||!Number.isFinite(Number(t)));
});
$('ptbody').addEventListener('click',e=>{
  const b=e.target.closest('.ptdel'); if(!b)return;
  const tr=b.closest('tr'); if(tr)tr.remove();
  if(!$('ptbody').querySelector('.ptinp'))
    $('ptbody').innerHTML='<tr><td colspan="5" style="color:var(--mut);font-size:12px">（空表；点「＋ 添加一行」开始）</td></tr>';
  ptRenumber();
  msg($('ptmsg'),'已删除该行（未保存）；点「应用到该谱」或「另存为新谱」使改动生效');
});
$('ptadd').onclick=()=>{
  if(!ptId)return;
  let f='',zr='',zi='';
  const last=[...$('ptbody').querySelectorAll('tr')].reverse().find(tr=>tr.querySelector('.ptinp'));
  if(last){
    f=last.querySelector('.ptinp[data-c="f"]').value;
    zr=last.querySelector('.ptinp[data-c="zre"]').value;
    zi=last.querySelector('.ptinp[data-c="zim"]').value;
  }
  if(!$('ptbody').querySelector('.ptinp'))
    $('ptbody').innerHTML='';
  $('ptbody').insertAdjacentHTML('beforeend',ptRowHtml(0,f,zr,zi));
  ptRenumber();
  const rows=$('ptbody').querySelectorAll('tr');
  const inp=rows.length?rows[rows.length-1].querySelector('.ptinp'):null;
  if(inp)inp.focus();
  msg($('ptmsg'),'已添加一行（复制上一行数值作起点，未保存）');
};
$('ptrevert').onclick=()=>{ if(ptId)loadPoints(ptId); };
$('ptapply').onclick=()=>{
  if(!ptId)return;
  const p=ptCollect();
  if(p.bad)return msg($('ptmsg'),'有 '+p.bad+' 个单元格不是数字，先改掉',true);
  if(p.f.length<4)return msg($('ptmsg'),'至少需要 4 个数据点才能拟合（当前 '+p.f.length+' 点）',true);
  const nm=((specs.find(s=>s.id===ptId)||{}).name)||ptId;
  if(results.some(r=>r.id===ptId)
     && !confirm(`「${nm}」已有拟合结果；应用改点后该结果会被清除，需要重跑。继续？`))return;
  fetch('/api/set_points',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id:ptId,f:p.f,zre:p.zre,zim:p.zim})})
   .then(r=>r.json()).then(d=>{
     if(!d.ok)return msg($('ptmsg'),d.error||'保存失败',true);
     msg($('ptmsg'),'已写入 '+d.n+' 点；该谱原有的拟合结果已清除，需要重跑');
     lastSpecSig='';lastResSig='';refresh();loadPoints(d.id);
   }).catch(e=>msg($('ptmsg'),'保存失败：'+e.message,true));
};
$('ptnew').onclick=()=>{
  if(!ptId)return;
  const p=ptCollect();
  if(p.bad)return msg($('ptmsg'),'有 '+p.bad+' 个单元格不是数字，先改掉',true);
  if(p.f.length<4)return msg($('ptmsg'),'至少需要 4 个数据点才能新建谱（当前 '+p.f.length+' 点）',true);
  const name=($('ptname').value||'').trim()||'手工谱';
  fetch('/api/set_points',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({new:true,name:name,f:p.f,zre:p.zre,zim:p.zim})})
   .then(r=>r.json()).then(d=>{
     if(!d.ok)return msg($('ptmsg'),d.error||'新建失败',true);
     msg($('ptmsg'),'已新建「'+d.id+'」；点右侧表里的它可继续编辑');
     $('ptname').value='';
     lastSpecSig='';lastResSig='';refresh();loadPoints(d.id);
   }).catch(e=>msg($('ptmsg'),'新建失败：'+e.message,true));
};
refresh();snapList();
// 标签页隐藏时（窗口最小化/切走）停掉 5s 轮询，切回来立刻补一次
setInterval(function(){if(!document.hidden)refresh();},5000);
document.addEventListener('visibilitychange',function(){if(!document.hidden)refresh();});
