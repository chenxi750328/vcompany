# -*- coding: utf-8 -*-
"""console_html.py — WORKFLOW 工作台区块（定位条 + 运行链路 + 时间轴重放 + 证据 + 人工介入）。

由 tools/workflow-view.py 嵌进 reviews-site/WORKFLOW.html 的最上面。
数据全部走同源接口 /api/workflow/engine/*（只读）+ /api/workflow/engine/cmd（人工介入，落台账）。

只用一个 <script>，不引框架：8300 是 python 单文件服务，加打包链会变成第二个 DSH。
"""

HTML = r"""
<section id="wfconsole">
<style>
#wfconsole{--ink:#101828;--mut:#667085;--dim:#98a2b3;--line:#e4e7ec;--soft:#f2f4f7;--bg:#f7f8fa;
  --blue:#175cd3;--green:#027a48;--red:#b42318;--amber:#b54708;--purple:#5925dc;
  font:13px/1.5 -apple-system,"Segoe UI","PingFang SC",sans-serif;color:var(--ink);
  background:#fff;border:1px solid var(--line);border-radius:12px;margin:0 0 18px;overflow:hidden}
#wfconsole *{box-sizing:border-box}
#wfconsole .bar{display:flex;align-items:center;gap:8px;padding:9px 14px;border-bottom:1px solid var(--line);flex-wrap:wrap}
#wfconsole .lbl{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim)}
#wfconsole select{font:inherit;border:1px solid var(--line);border-radius:7px;padding:4px 7px;background:#fff;color:var(--ink);max-width:260px}
#wfconsole select:hover{border-color:#84adff}
#wfconsole .sep{color:var(--dim)}
#wfconsole .sp{flex:1}
#wfconsole .pill{display:inline-flex;align-items:center;gap:5px;padding:2px 9px;border-radius:999px;font-size:11.5px;font-weight:600;white-space:nowrap}
#wfconsole .p-grey{background:var(--soft);color:var(--mut)}#wfconsole .p-blue{background:#eff6ff;color:var(--blue)}
#wfconsole .p-green{background:#ecfdf3;color:var(--green)}#wfconsole .p-red{background:#fef3f2;color:var(--red)}
#wfconsole .p-purple{background:#f4f3ff;color:var(--purple)}#wfconsole .p-amber{background:#fffaeb;color:var(--amber)}
#wfconsole button{font:inherit;border:1px solid #d0d5dd;background:#fff;border-radius:7px;padding:5px 10px;cursor:pointer;font-weight:500}
#wfconsole button:hover:not(:disabled){border-color:#84adff;color:var(--blue)}
#wfconsole button.pri{background:var(--blue);border-color:var(--blue);color:#fff}
#wfconsole button.pri:hover{opacity:.92;color:#fff}
#wfconsole button:disabled{opacity:.45;cursor:not-allowed}
#wfconsole .grid{display:grid;grid-template-columns:minmax(0,1fr) 272px;gap:0}
#wfconsole .main{min-width:0;padding:12px 14px}
#wfconsole .side{border-left:1px solid var(--line);background:#fcfcfd;padding:12px}
#wfconsole h5{margin:0 0 8px;font-size:11.5px;color:var(--mut);letter-spacing:.05em;text-transform:uppercase;font-weight:600}
#wfconsole .meta{font-size:11.5px;color:var(--dim);margin:-4px 0 8px}
/* 链路 */
#wfconsole .chain{display:flex;flex-wrap:wrap;align-items:flex-start;gap:8px 0;padding:16px 2px 6px}
#wfconsole .node{min-width:88px;border:1px solid var(--line);border-radius:9px;padding:7px 9px;background:#fff;cursor:pointer;position:relative;transition:.12s}
#wfconsole .node:hover{border-color:#84adff;box-shadow:0 1px 6px rgba(23,92,211,.13)}
#wfconsole .node .id{font-size:10.5px;color:var(--dim);font-weight:700;letter-spacing:.03em}
#wfconsole .node .nm{font-size:12.5px;font-weight:600;margin:1px 0 3px;white-space:nowrap}
#wfconsole .node .st{font-size:10.5px;color:var(--mut);white-space:nowrap}
#wfconsole .node.pass{border-color:#abefc6;background:#f6fef9}#wfconsole .node.pass .st{color:var(--green)}
#wfconsole .node.red{border-color:#fecdca;background:#fffbfa}#wfconsole .node.red .st{color:var(--red)}
#wfconsole .node.run{border-color:#84adff;background:#f5f8ff;box-shadow:0 0 0 3px rgba(23,92,211,.07)}
#wfconsole .node.idle{opacity:.55}#wfconsole .node.esc{border-color:#d9d6fe;background:#fcfaff}#wfconsole .node.esc .st{color:var(--purple)}
#wfconsole .node.cur{outline:2px solid var(--blue);outline-offset:1px}
#wfconsole .node i.loop{position:absolute;top:-12px;left:6px;font-style:normal;font-size:10px;color:var(--amber);
  background:#fffaeb;border:1px solid #fedf89;border-radius:5px;padding:0 5px;white-space:nowrap}
#wfconsole .arr{width:20px;min-width:20px;text-align:center;color:#d0d5dd;align-self:center;font-size:12px}
/* 时间轴 */
#wfconsole .tl{display:flex;align-items:center;gap:8px;padding:6px 0 8px;border-top:1px solid var(--soft);margin-top:6px}
#wfconsole .tl input[type=range]{flex:1;accent-color:var(--blue);min-width:80px}
#wfconsole .tl .pos{font-size:11.5px;color:var(--mut);font-variant-numeric:tabular-nums;min-width:96px}
#wfconsole .dual{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.15fr);border-top:1px solid var(--soft)}
#wfconsole .ev{max-height:232px;overflow:auto;padding:6px 0;border-right:1px solid var(--soft)}
#wfconsole .ev .row{display:flex;gap:7px;align-items:baseline;padding:3px 9px;font-size:11.5px;cursor:pointer}
#wfconsole .ev .row:hover{background:#f9fafb}
#wfconsole .ev .row.on{background:#eff6ff;box-shadow:inset 2px 0 0 var(--blue)}
#wfconsole .ev .t{color:var(--dim);font-variant-numeric:tabular-nums;min-width:52px}
#wfconsole .eb{padding:8px 10px;max-height:232px;overflow:auto}
#wfconsole .kv{display:grid;grid-template-columns:64px 1fr;gap:3px 8px;font-size:11.5px;margin-bottom:7px}
#wfconsole .kv .k{color:var(--mut)}
#wfconsole .rule{display:flex;gap:6px;font-size:11.5px;padding:2px 0;align-items:flex-start}
#wfconsole .rule b{margin-top:1px}
#wfconsole .ok{color:var(--green)}#wfconsole .no{color:var(--red)}
#wfconsole .fbtn{font-size:11px;padding:2px 7px;border-radius:6px;border:1px solid var(--line);background:#fff;cursor:pointer;margin:0 4px 4px 0}
#wfconsole .fbtn:hover{border-color:#84adff;color:var(--blue)}
#wfconsole pre.body{margin:6px 0 0;background:#0f172a;color:#e2e8f0;border-radius:7px;padding:9px;
  font:11.5px/1.5 ui-monospace,Menlo,monospace;max-height:210px;overflow:auto;white-space:pre-wrap}
/* 右栏 */
#wfconsole .ops{display:grid;gap:6px;margin-bottom:10px}
#wfconsole .ops .r{display:flex;gap:6px}#wfconsole .ops .r button{flex:1}
#wfconsole .note{font-size:11px;color:var(--mut);background:#f9fafb;border:1px dashed var(--line);border-radius:7px;padding:6px 8px;margin:8px 0}
#wfconsole .log{font-size:11px;color:#475467;max-height:132px;overflow:auto}
#wfconsole .log .it{border-left:2px solid #d0d5dd;padding:0 0 6px 7px;margin-left:2px}
#wfconsole .log .it b{color:var(--ink)}
#wfconsole .pend{font-size:11.5px;border:1px solid #fedf89;background:#fffaeb;border-radius:7px;padding:6px 8px;margin-bottom:8px}
#wfconsole .pend a{color:var(--amber);font-weight:600;text-decoration:none}
#wfconsole .dlg{position:fixed;inset:0;background:rgba(16,24,40,.45);display:none;align-items:center;justify-content:center;z-index:99}
#wfconsole .dlg.on{display:flex}
#wfconsole .dlg .box{background:#fff;border-radius:12px;padding:16px;width:420px;max-width:92vw}
#wfconsole .dlg h6{margin:0 0 10px;font-size:14px}
#wfconsole .dlg label{display:block;font-size:11.5px;color:var(--mut);margin:8px 0 3px}
#wfconsole .dlg input,#wfconsole .dlg textarea{width:100%;font:inherit;border:1px solid var(--line);border-radius:7px;padding:6px 8px}
#wfconsole .dlg textarea{height:64px;resize:vertical}
#wfconsole .dlg .r{display:flex;gap:8px;justify-content:flex-end;margin-top:12px}
#wfconsole .empty{padding:14px;color:var(--dim);font-size:12px}
/* 窄容器（3081 侧栏 iframe ≈ 590px / 半屏窗口）：两栏改上下堆叠。
   宽度按**容器**算 —— iframe 里 @media 作用在 iframe 自己的视口，所以这里的 900px 就是 iframe 的宽度。 */
@media (max-width:900px){
  #wfconsole .grid{grid-template-columns:minmax(0,1fr)}
  #wfconsole .side{border-left:0;border-top:1px solid var(--line);background:#fcfcfd}
  #wfconsole .dual{grid-template-columns:minmax(0,1fr)}
  #wfconsole .ev{border-right:0;border-bottom:1px solid var(--soft);max-height:170px}
  #wfconsole .eb{max-height:none}
  #wfconsole .tl{flex-wrap:wrap;row-gap:6px}
  #wfconsole .tl input[type=range]{flex:1 1 100%;order:2}
  #wfconsole .tl .pos{order:1;min-width:0}
  #wfconsole .dlg .box{width:auto;margin:0 8px}
}
@media (max-width:620px){
  /* 定位条改两列网格：左边标签、右边下拉占满 —— 不再出现「导出审计包」被挤到第三行的碎排版 */
  #wfconsole .bar{display:grid;grid-template-columns:auto minmax(0,1fr);align-items:center;
    gap:6px 8px;padding:8px 10px}
  #wfconsole .bar .sep,#wfconsole .bar .sp{display:none}
  #wfconsole .bar select{max-width:none;width:100%;min-width:0}
  #wfconsole .bar .pill{grid-column:auto;justify-self:start}
  #wfconsole #btnreload{grid-column:1/2;justify-self:start}
  #wfconsole #btnexport{grid-column:2/3;justify-self:end}
  #wfconsole .main{padding:10px}
  #wfconsole .side{padding:10px}
  #wfconsole .node{min-width:calc(50% - 8px);flex:1 1 calc(50% - 8px)}
  #wfconsole .arr{display:none}
}
</style>

<div class="bar">
  <span class="lbl">WORKFLOW</span>
  <select id="wfsel" title="选择 WORKFLOW"><option>加载中…</option></select>
  <span class="sep">›</span><span class="lbl">实例</span>
  <select id="runsel" title="选择实例"><option>—</option></select>
  <span class="sep">›</span><span class="lbl">节点</span>
  <select id="nodesel" title="选择节点"><option>全部</option></select>
  <div class="sp"></div>
  <span class="pill p-grey" id="statpill">—</span>
  <span class="pill p-grey" id="refreshpill" title="点一下切换自动刷新">↻ 自动</span>
  <button id="btnreload" title="立即刷新">刷新</button>
  <button class="pri" id="btnexport">导出审计包</button>
</div>

<div class="grid">
  <div class="main">
    <h5>运行链路</h5>
    <div class="meta" id="chainmeta">—</div>
    <div class="chain" id="chain"></div>
    <div class="tl">
      <span class="pos" id="pos">第 0 / 0 步</span>
      <input type="range" id="slider" min="0" max="0" value="0">
      <button id="btnprev" title="上一步">◀</button>
      <button id="btnplay">▶ 播放</button>
      <button id="btnnext" title="下一步">▶|</button>
      <select id="speed" title="播放速度"><option value="400">0.5x</option><option value="200" selected>1x</option><option value="100">2x</option><option value="50">4x</option></select>
    </div>
    <div class="dual">
      <div class="ev" id="events"></div>
      <div class="eb" id="evidence"><div class="empty">点节点或事件看证据</div></div>
    </div>
  </div>

  <div class="side">
    <h5>人工介入</h5>
    <div class="ops">
      <div class="r"><button id="op-pause">⏸ 暂停</button><button id="op-abort">⏹ 终止</button></div>
      <button id="op-resume">▶ 继续</button>
      <button id="op-retry">↻ 重试该节点（带理由）</button>
      <button id="op-release">✔ 放行（只记一笔，不改状态）</button>
    </div>
    <div class="note">放行不影响状态：判据红项一直留在节点上，审计包里留「谁、何时、凭什么」。</div>
    <div id="pendbox"></div>
    <h5>介入台账</h5>
    <div class="log" id="opslog"><div class="empty">本实例无人工介入</div></div>
  </div>
</div>

<div class="dlg" id="dlg"><div class="box">
  <h6 id="dlgtitle">人工介入</h6>
  <label>谁按的（席位）</label><input id="dlgby" value="陈小九-CTO">
  <label>理由（重试/放行必填，会写进审计包）</label><textarea id="dlgreason" placeholder="例：复核驳回原文后确认是开发遗漏，要求带反馈重试"></textarea>
  <div class="r"><button id="dlgcancel">取消</button><button class="pri" id="dlgok">确认</button></div>
</div></div>
</section>

<script>
(function(){
  const API='/api/workflow/engine';
  const $=id=>document.getElementById(id);
  const esc=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
  const S={runs:[],wf:null,run:null,detail:null,step:null,node:null,play:null,follow:true};

  function qs(k,v){const u=new URL(location.href);if(v==null)u.searchParams.delete(k);else u.searchParams.set(k,v);history.replaceState(null,'',u);}
  function qget(k){return new URL(location.href).searchParams.get(k);}

  async function jget(u){const r=await fetch(u,{cache:'no-store'});if(!r.ok)throw new Error(u+' '+r.status);return r.json();}

  // ── 事件重算（纯函数：同一份 chain.json 任何人算都一样）────────────────
  function reduce(events,upto){
    const st={},visits={},reds={},loops=[],esc=[],last={};
    for(let i=0;i<Math.min(upto,events.length);i++){
      const e=events[i];const n=e.node;
      if(e.type==='NODE_START'){visits[n]=(visits[n]||0)+1;st[n]='run';}
      else if(e.type==='BLOCKED'){st[n]=e.verdict==='pass'?'pass':'red';(reds[n]=reds[n]||[]).push(e);}
      else if(e.type==='NODE_END'){st[n]=e.verdict==='pass'?'pass':(st[n]==='red'?'red':'red');}
      else if(e.type==='LOOP'){loops.push(e);}
      else if(e.type==='ESCALATE'){st[n]='esc';(esc.push(e));}
      last[i]=true;
    }
    return {st,visits,reds,loops,esc};
  }
  const STXT={pass:'✓ 通过',red:'✗ 判红',run:'● 跑中',esc:'⇧ 升级',idle:'未跑到'};
  const SCLS={pass:'pass',red:'red',run:'run',esc:'esc',idle:'idle'};

  // ── 渲染 ────────────────────────────────────────────────────────
  function renderChain(){
    const d=S.detail;if(!d){$('chain').innerHTML='';return;}
    const upto=(S.step==null?d.events.length:S.step);
    const r=reduce(d.events,upto);
    const nodes=d.workflow.nodes||[];
    const files=d.files||{};
    let html='';
    nodes.forEach((n,idx)=>{
      const s=r.st[n]||'idle';
      const v=r.visits[n]||0;
      const red=(r.reds[n]||[]).length;
      const fs=(files[n]||[]).map(f=>f.size).reduce((a,b)=>a+b,0);
      const nm={'N1':'设计','N2':'设计评审','N3':'开发','N4':'开发评审','N5':'测试','N6':'测试评审','N7':'上库 CI','N8':'QA','N9':'版本发布','C1':'提交','C2':'复核','C3':'裁决','C4':'归档'}[n]||n;
      const sub=(s==='pass'?'✓ 通过':s==='red'?('✗ 判红'+(red>1?' ×'+red:'')):s==='run'?'● 跑中':s==='esc'?'⇧ 已升级':'未跑到')+(v>1&&s==='pass'?' ×'+v:'');
      const loop=r.loops.filter(l=>l.to===n).length;
      html+=`<div class="node ${SCLS[s]||'idle'}${S.node===n?' cur':''}" data-node="${n}" title="点开看 ${n} 的证据">
        ${loop?`<i class="loop">返工 ${loop} 次</i>`:''}
        <div class="id">${n}</div><div class="nm">${esc(nm)}</div><div class="st">${sub}</div></div>`;
      if(idx<nodes.length-1) html+='<div class="arr">→</div>';
    });
    $('chain').innerHTML=html;
    $('chain').querySelectorAll('.node').forEach(el=>el.onclick=()=>{S.node=el.dataset.node;$('nodesel').value=S.node;renderChain();renderEvidence();qs('node',S.node);});
    // 计数按事件算，不按最终状态算：N3 三次通过后又被升级，按状态算会说"通过 0"，那是骗人的
    const win=d.events.slice(0,upto);
    const passSet=new Set(win.filter(e=>e.type==='NODE_END'&&e.verdict==='pass').map(e=>e.node));
    const redSet=new Set(win.filter(e=>e.type==='BLOCKED'&&e.verdict!=='pass').map(e=>e.node));
    const pass=passSet.size, redN=redSet.size;
    $('chainmeta').textContent=`${d.workflow.name} ${d.workflow.version} · ${nodes.length} 节点 · 到第 ${upto}/${d.events.length} 步：通过 ${pass} · 判红 ${redN} · 返工 ${r.loops.length} · 升级 ${r.esc.length}`;
  }

  function renderTimeline(){
    const d=S.detail;if(!d)return;
    const n=d.events.length;
    $('slider').max=n;$('slider').value=(S.step==null?n:S.step);
    $('pos').textContent=`第 ${$('slider').value} / ${n} 步`+(S.step==null?'（最新）':'');
    let html='';
    d.events.forEach((e,i)=>{
      const p=e.type==='BLOCKED'?'p-red':e.type==='LOOP'?'p-amber':e.type==='ESCALATE'?'p-purple':
        e.type==='NODE_END'&&e.verdict==='pass'?'p-green':e.type==='NODE_START'?'p-blue':'p-grey';
      const t=e.type==='BLOCKED'?'判红':e.type==='LOOP'?'返工':e.type==='ESCALATE'?'升级':
        e.type==='NODE_END'?'通过':e.type==='NODE_START'?'开始':e.type==='INSTANCE_END'?'结束':e.type;
      const txt=e.type==='LOOP'?`${e.from} → ${e.to}`:(e.node||'')+' '+(e.why||e.reason||'');
      html+=`<div class="row${(S.step!=null&&S.step===i+1)?' on':''}" data-i="${i+1}"><span class="t">${esc(e.ts||'--:--:--')}</span><span class="pill ${p}">${t}</span><span>${esc(txt)}</span></div>`;
    });
    const ev=$('events');ev.innerHTML=html||'<div class="empty">无事件</div>';
    ev.querySelectorAll('.row').forEach(el=>el.onclick=()=>{
      S.step=+el.dataset.i;
      const e=d.events[S.step-1];if(e&&e.node){S.node=e.node;$('nodesel').value=e.node;}
      renderChain();renderTimeline();renderEvidence();qs('step',S.step);
    });
  }

  function renderEvidence(){
    const d=S.detail;if(!d){return;}
    const n=S.node;
    if(!n){$('evidence').innerHTML='<div class="empty">点节点或事件看证据</div>';return;}
    const upto=(S.step==null?d.events.length:S.step);
    const ex=(d.exec||[]).filter(x=>x.node===n);
    const last=ex[ex.length-1]||{};
    const files=(d.files&&d.files[n])||[];
    let html=`<div class="kv"><div class="k">节点</div><div><b>${n}</b> · 第 ${(reduce(d.events,upto).visits[n]||0)} 次</div>
      <div class="k">执行</div><div>${esc(last.mode||'—')} · ${last.bytes!=null?esc(last.bytes)+'B':''} · ${last.elapsed_sec!=null?esc(last.elapsed_sec)+'s':''} · ${esc(last.backend||last.session_id||'')}</div>
      <div class="k">交付件</div><div>${files.length?files.map(f=>`<span class="fbtn" data-f="${esc(f.name)}">${esc(f.name)} · ${f.size}B</span>`).join(''):'—'}</div></div>`;
    if(last.judge_out){
      html+='<div style="font-size:11px;color:#667085;margin:2px 0 3px">判据逐条</div>';
      last.judge_out.split('\n').forEach(l=>{
        if(/^\s*[✓✗]/.test(l)){const ok=l.includes('✓');
          html+=`<div class="rule"><b class="${ok?'ok':'no'}">${ok?'✓':'✗'}</b><span>${esc(l.replace(/^\s*[✓✗]\s*/,''))}</span></div>`;}
      });
    }
    const fb=(d.events||[]).filter(e=>e.type==='LOOP'&&e.from===n);
    if(fb.length){
      const cnt={};fb.forEach(e=>cnt[e.to]=(cnt[e.to]||0)+1);
      html+='<div style="font-size:11px;color:#667085;margin:8px 0 3px">返工去向</div>';
      Object.entries(cnt).forEach(([to,c])=>{
        const cap=(fb.find(e=>e.to===to)||{}).cap;
        html+=`<div class="rule"><span>→ ${esc(to)} · 已返工 ${c} 次${cap?'（上限 '+(cap-1)+' 次，超过即升级）':''}</span></div>`;});}
    html+='<div id="filebody"></div>';
    $('evidence').innerHTML=html;
    $('evidence').querySelectorAll('.fbtn').forEach(b=>b.onclick=async()=>{
      const r=await jget(`${API}/file?id=${encodeURIComponent(S.run)}&node=${encodeURIComponent(n)}&name=${encodeURIComponent(b.dataset.f)}`);
      $('filebody').innerHTML=`<pre class="body">${esc(r.body||r.error)}</pre>`;
    });
  }

  function renderOps(){
    const d=S.detail;const ops=(d&&d.ops)||[];
    $('opslog').innerHTML=ops.length?ops.slice().reverse().map(o=>
      `<div class="it"><b>${esc((o.ts||'').slice(11,16))} ${esc(o.by)}</b><br>${esc(o.cmd)} ${esc(o.node||'')}${o.reason?' · '+esc(o.reason):''}</div>`).join('')
      :'<div class="empty">本实例无人工介入</div>';
    renderPending();
  }

  // 裁决 = 第五种人工介入（总裁 2026-12-03 口径）。但裁决的真值只在总裁工作台一处，
  // 本页不另起一套裁决按钮（两处都能改真值 = 必然漂移），只做「列出关联待裁项 + 直达」。
  function renderPending(){
    const pend=(S.detail&&S.detail.pending)||[];
    if(!pend.length){$('pendbox').innerHTML='';return;}
    const dsh=DshURL();
    const head=dsh?`<a href="${esc(dsh)}" target="_blank" rel="noreferrer">去总裁工作台裁 →</a>`
                  :'<span style="color:#b54708">在 3081 侧栏「总裁工作台」裁</span>';
    const rows=pend.slice(0,3).map(p=>
      `<div style="margin-top:3px">· <b>${esc(p.id||'')}</b>${p.severity?' ['+esc(p.severity)+']':''}<br>${esc((p.title||'').slice(0,90))}</div>`).join('');
    $('pendbox').innerHTML=`<div class="pend">待裁决 ${pend.length} 项（与本实例挂钩）：${head}${rows}</div>`;
  }

  // 3081 把令牌放在 URL 里，8300 读不到别人的地址栏；由侧栏容器在 iframe src 上带 ?dshurl= 传进来。
  function DshURL(){
    try{
      const u=new URLSearchParams(location.search).get('dshurl');
      if(!u) return '';
      const p=new URL(u);
      return (p.protocol==='http:'||p.protocol==='https:')?p.href:'';
    }catch(e){return '';}
  }

  function renderPill(){
    const d=S.detail,r=(S.runs||[]).find(x=>x.id===S.run);
    const st=(r&&r.status)||'—';
    const map={running:['p-blue','● 运行中'],finished:['p-green','✓ 已结束'],escalated:['p-purple','⇧ 已升级'],blocked:['p-red','✗ 受阻'],idle:['p-grey','◇ 空']};
    const [c,t]=map[st]||['p-grey',st];
    $('statpill').className='pill '+c;$('statpill').textContent=t;
  }

  // ── 数据 ────────────────────────────────────────────────────────
  function fillSelectors(){
    const wfs=[...new Set(S.runs.map(r=>r.workflow_id))];
    $('wfsel').innerHTML=wfs.map(w=>{const f=S.runs.find(r=>r.workflow_id===w);
      return `<option value="${esc(w)}">${esc(f.workflow)} ${esc(f.version)}（${S.runs.filter(r=>r.workflow_id===w).length} 个实例）</option>`;}).join('')||'<option>无</option>';
    $('wfsel').value=S.wf||wfs[0];
    const runs=S.runs.filter(r=>r.workflow_id===($('wfsel').value||wfs[0]));
    const stxt={running:'●',finished:'✓',escalated:'⇧',blocked:'✗',idle:'◇'};
    $('runsel').innerHTML=runs.map(r=>`<option value="${esc(r.id)}">${stxt[r.status]||''} ${esc(r.id)} · ${esc(r.started||'')} · ${r.steps}步</option>`).join('')||'<option>无实例</option>';
    if(S.run&&runs.some(r=>r.id===S.run))$('runsel').value=S.run;else S.run=runs[0]&&runs[0].id;
  }

  async function loadRuns(keep){
    const d=await jget(API+'/runs');S.runs=d.runs||[];
    if(!keep){S.wf=qget('wf');S.run=qget('run');}
    fillSelectors();
    await loadRun(S.run);
  }
  async function loadRun(id){
    if(!id){$('chain').innerHTML='<div class="empty">没有实例</div>';return;}
    S.run=id;
    const d=await jget(`${API}/run?id=${encodeURIComponent(id)}`);
    S.detail=d.run;S.detail.pending=d.pending||[];
    if(!S.detail.workflow.nodes||!S.detail.workflow.nodes.length){}
    const nodes=S.detail.workflow.nodes||[];
    $('nodesel').innerHTML='<option value="">全部</option>'+nodes.map(n=>`<option value="${n}">${n}</option>`).join('');
    S.node=qget('node')||null;$('nodesel').value=S.node||'';
    const qs_=qget('step');S.step=qs_?+qs_:null;
    qs('wf',S.detail.workflow.id);qs('run',id);
    renderPill();renderChain();renderTimeline();renderEvidence();renderOps();
  }

  // ── 交互 ────────────────────────────────────────────────────────
  $('wfsel').onchange=()=>{S.wf=$('wfsel').value;fillSelectors();loadRun(S.run);qs('wf',S.wf);};
  $('runsel').onchange=()=>{S.step=null;S.node=null;loadRun($('runsel').value);qs('step',null);};
  $('nodesel').onchange=()=>{S.node=$('nodesel').value||null;renderChain();renderEvidence();qs('node',S.node);};
  $('slider').oninput=e=>{const v=+e.target.value;S.step=(v>=S.detail.events.length?null:v);renderChain();renderTimeline();renderEvidence();qs('step',S.step);};
  $('btnprev').onclick=()=>{const c=(S.step==null?S.detail.events.length:S.step);S.step=Math.max(0,c-1);renderChain();renderTimeline();renderEvidence();};
  $('btnnext').onclick=()=>{const c=(S.step==null?S.detail.events.length:S.step);S.step=Math.min(S.detail.events.length,c+1);renderChain();renderTimeline();renderEvidence();};
  $('btnplay').onclick=()=>{
    if(S.play){clearInterval(S.play);S.play=null;$('btnplay').textContent='▶ 播放';return;}
    if(S.step==null)S.step=0;S.step=0;renderChain();renderTimeline();
    $('btnplay').textContent='⏸ 暂停';
    S.play=setInterval(()=>{
      S.step=(S.step==null?0:S.step)+1;
      if(S.step>=S.detail.events.length){S.step=null;clearInterval(S.play);S.play=null;$('btnplay').textContent='▶ 播放';}
      renderChain();renderTimeline();renderEvidence();
    }, +$('speed').value||200);
  };
  $('btnreload').onclick=()=>loadRuns(true);
  $('refreshpill').onclick=()=>{S.follow=!S.follow;$('refreshpill').textContent=S.follow?'↻ 自动':'↻ 手动';};
  $('btnexport').onclick=()=>{
    const d=S.detail;if(!d)return;
    const blob=new Blob([JSON.stringify({run:d.id,workflow:d.workflow,events:d.events,exec:d.exec,
      files:d.files,ops:d.ops,pending:d.pending,exported_at:new Date().toISOString(),
      note:'状态按事件重算（reduce），不是录像；同一份 chain.json 任何人复算结果一致'},null,1)],{type:'application/json'});
    const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download=`audit-${d.id}.json`;a.click();
  };

  // 介入
  let dlgAction=null;
  function openDlg(cmd,title){
    dlgAction=cmd;$('dlgtitle').textContent=title;
    $('dlgreason').value='';$('dlg').classList.add('on');$('dlgreason').focus();
  }
  $('dlgcancel').onclick=()=>{$('dlg').classList.remove('on');dlgAction=null;};
  $('dlgok').onclick=async()=>{
    if(!dlgAction)return;
    const body={run:S.run,cmd:dlgAction,node:S.node||'',reason:$('dlgreason').value,by:$('dlgby').value};
    const r=await fetch(API+'/cmd',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const j=await r.json();
    if(!j.ok){alert('没成：'+(j.error||j.op&&j.op.error||''));return;}
    $('dlg').classList.remove('on');dlgAction=null;await loadRun(S.run);
  };
  $('op-pause').onclick=async()=>{await post({cmd:'pause',by:$('dlgby').value?$('dlgby').value:'陈小九-CTO'});};
  $('op-abort').onclick=async()=>{await post({cmd:'abort',by:'陈小九-CTO'});};
  $('op-resume').onclick=async()=>{await post({cmd:'resume',by:'陈小九-CTO'});};
  $('op-retry').onclick=()=>openDlg('retry','重试节点 '+(S.node||''));
  $('op-release').onclick=()=>openDlg('release','放行（不改状态）'+(S.node?' '+S.node:''));
  async function post(extra){
    const body=Object.assign({run:S.run,node:S.node||'',reason:'',by:'陈小九-CTO'},extra);
    const r=await fetch(API+'/cmd',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const j=await r.json();
    if(!j.ok){alert('没成：'+(j.error||(j.op&&j.op.error)||''));return;}
    await loadRun(S.run);
  }

  // 自动刷新：跑中 3s，其余 20s（只读接口，不写盘）
  setInterval(()=>{
    if(!S.follow)return;
    const r=(S.runs||[]).find(x=>x.id===S.run);
    const every=(r&&r.status==='running')?3000:20000;
    if(Date.now()-(S.lastLoad||0)>every){S.lastLoad=Date.now();loadRuns(true).catch(()=>{});}
  },1500);

  loadRuns(false).catch(e=>{$('chain').innerHTML='<div class="empty">加载失败：'+esc(e.message)+'<br><small>'+esc((e.stack||'').slice(0,400))+'</small></div>';});
})();
</script>
"""
