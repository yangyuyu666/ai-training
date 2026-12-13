'use strict';
const $=s=>document.querySelector(s), snap=JSON.parse($('#snapshot').textContent);
const E=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths={
 dashboard:'M3 3h7v8H3z M14 3h7v5h-7z M3 15h7v6H3z M14 12h7v9h-7z',
 list:'M9 5h12M9 12h12M9 19h12M3 5h1M3 12h1M3 19h1',
 matrix:'M3 3h18v18H3zM3 9h18M3 15h18M9 3v18M15 3v18',
 retry:'M3 11a9 9 0 1 1 3 8M3 4v7h7M12 7v6l4 2',
 drift:'M3 3v18h18M6 15l5-6 4 3 6-8',
 help:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 5 2.2c-1 .7-2 1-2 2.8M12 17h.01',
 download:'M12 3v12M7 10l5 5 5-5M4 15v5h16v-5',
 next:'M9 6l6 6-6 6',arrow:'M4 12h16m-6-6 6 6-6 6',menu:'M3 6h18M3 12h18M3 18h18',
 check:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M8 12l3 3 5-6',
 warn:'M12 3L2 20h20L12 3zM12 9v5M12 17h.01', x:'M6 6l12 12M6 18L18 6',
 wave:'M3 10v4M7.5 6v12M12 3v18M16.5 7v10M21 10v4',
 sound:'M4 13v-2a8 8 0 1 1 16 0v2M4 12h4v8H6a2 2 0 0 1-2-2zM20 12h-4v8h2a2 2 0 0 0 2-2z',
 file:'M5 3h10l4 4v14H5zM14 3v5h5M9 12h6M9 16h4',
 play:'M6 4l14 8L6 20z',pause:'M6 5h4v14H6zM14 5h4v14h-4z',
 prev:'M5 5v14M19 5L8 12l11 7z',skip:'M19 5v14M5 5l11 7-11 7z',
 pen:'M4 20l1-5L17 3l4 4L9 19zM14 6l4 4',
 refresh:'M20 5v6h-6M4 19v-6h6M20 11a8 8 0 0 0-15-3M4 13a8 8 0 0 0 15 3',
 db:'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0',
 target:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0'
};
function icon(name,size=18){return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="${['play','pause','skip','prev'].includes(name)?'currentColor':'none'}" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`}
const nav={dashboard:'项目总览',list:'片段复核',matrix:'音色矩阵',retry:'重试追踪',drift:'跨章趋势'};
if(snap?.voices?.length)nav.sound='音色试听';
const actions={accept:'建议通过',retry:'建议重试',manual:'建议复核'};
const issueNames={pass:'双检一致',insufficient_audio:'音频不足',role_confusion:'疑似串角',repetition:'重复朗读',omission:'疑似漏读',voice_drift:'音色偏移',script_changed:'文本改动',substitution:'转写差异',input_error:'输入异常',uncalibrated:'尚未标定',content_unavailable:'内容待查',audio_quality:'音频异常'};
const contexts={consistent:'历史声纹支持',role_conflict:'角色冲突',uncertain:'一致性不足',insufficient_context:'历史录音不足',unusable_probe:'短句不可测',missing_configuration:'缺少对照配置',context_error:'辅助判断失败'};
const driftLabels={baseline:'建立基准',watch:'观察偏移',persistent_drift:'持续漂移',stable:'稳定',role_conflict:'疑似串角',recovered:'恢复稳定',review:'需复核',insufficient:'证据不足',isolated_anomaly:'单句异常'};
const colors=['#0c9d83','#d68a46','#8272c4','#5087c4','#ad6894'];
const palettes=[['#dcf3eb','#0a7867'],['#ffebd8','#a55b19'],['#e8e7ff','#6254a1'],['#e5effd','#3a68ad']];
let jobs=[],job=null,segments=[],page='dashboard',projectList=[],roleMap=new Map(),trend=[],driftRole='',pos=0,attempt=0,filter='',search='',roleFilter='',loading=0,roleOptions=[],atDrift=false;
let player=null, speed=1,toastTimer,notes={},audioContext=null;
const storeKey='yunsong.workbench.notes.v1';
try{notes=JSON.parse(localStorage.getItem(storeKey)||'{}')||{}}catch{}
const noteId=(s,t)=>JSON.stringify([job.job_id,s.position,t.attempt,t.hash]);
const noteFor=(s,t)=>t?notes[noteId(s,t)]:null;
const current=s=>s?.takes.find(t=>t.attempt===s.attempt);
const selected=()=>segments.find(s=>s.position===pos);
const chosen=()=>selected()?.takes.find(t=>t.attempt===attempt);
const num=x=>String(x+1).padStart(2,'0');
const fmt=(v,n=3)=>Number.isFinite(v)?v.toFixed(n):'—';
const percent=x=>Number.isFinite(x)?(x*100).toFixed(1).replace(/\.0$/,'')+'%':'—';
const role=id=>roleMap.get(id)||(id?String(id).slice(0,10):'未绑定');
const words=s=>current(s)?.candidate.text||s.takes[0]?.candidate.text||'暂无台词';
const groupJobs=()=>jobs.filter(j=>j.group===job?.group);
const replay=()=>job?.mode==='replay';
const badge=(text,tone='neutral')=>`<span class="pill ${tone}">${E(text)}</span>`;
const opt=(v,t,on)=>`<option value="${E(v)}" ${on?'selected':''}>${E(t)}</option>`;
const call=(url)=>fetch(url,{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('读取报告失败（HTTP '+r.status+'）');return r.json()});
function control(act,name,label,cls='icon'){return `<button class="${cls}" data-act="${act}" aria-label="${label}" title="${label}">${icon(name)}</button>`}
function link(view,text){return `<button class="link" data-view="${view}">${text}${icon('next',15)}</button>`}
function empty(msg,extra=''){return `<div class="empty">${icon('db',28)}<h3>${E(msg)}</h3>${extra}</div>`}
function toast(msg){$('#toast').textContent=msg;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').textContent='',3100)}
function status(s){
 const t=current(s);
 if(s.state==='accepted')return ['已通过','ok'];
 if(s.state==='manual')return ['待复核','warn'];
 if(t?.error)return ['异常','bad'];
 if(job.experiment)return t?.identity.margin<=0?['疑串角','bad']:t?.identity.status==='identity_flagged'?['需关注','warn']:['已检测','neutral'];
 const a=t?.suggestion.action;
 return [actions[a]||'待检测',({accept:'ok',manual:'warn',retry:'bad'})[a]||'neutral'];
}
function avatar(id){let [bg,fg]=palettes[Math.max(0,roleOptions.indexOf(id))%4];return `<span class="who"><span class="avatar" style="--bgc:${bg};--fg:${fg}">${E(role(id).slice(-1))}</span><span class="ellipsis">${E(role(id))}</span></span>`}
function loadRoles(){
 roleMap=new Map(Object.entries(snap?.roles?.[job.group]||{}));
 roleOptions=[...new Set(segments.map(s=>s.role).filter(Boolean))];
 for(const s of segments){
  const c=s.takes[0]?.candidate;
  if(s.role&&!roleMap.has(s.role))roleMap.set(s.role,c?.role||c?.voice_id||String(s.role).slice(0,9));
 }
}
function initSelection(s,n){
 if(!s){pos=-1;attempt=-1;return}
 pos=s.position;attempt=n??current(s)?.attempt??s.takes.at(-1)?.attempt??-1;
}
function resetFilters(){filter='';search='';roleFilter=''}
async function start(refresh=false){
 try{
  if(snap?.listenOnly){
   document.title='韵诵千言 · '+(snap.castFirst?'智能选声':'角色音色试听');
   document.body.classList.add('listen-only');
   page='sound';render();return
  }
  const prev=job?.job_id;
  jobs=(snap??await call('/api/quality/workbench')).jobs;
  projectList=[...new Map(jobs.map(j=>[j.group,j.name])).entries()];
  if(!jobs.length){job=null;segments=[];shell();$('#main').innerHTML=empty('暂无质检任务','<p>将已有扫描报告导入当前报告库后，点击刷新。</p>');return}
  await openJob(jobs.find(j=>j.job_id===prev)||jobs[0],refresh?page:'dashboard',refresh?pos:null);
 }catch(err){shell();$('#main').innerHTML=empty(err.message,'<button class="btn" data-act="refresh">重新加载</button>')}
}
async function openJob(j,view='dashboard',position=null){
 const ticket=++loading;
 stop();resetFilters();trend=[];atDrift=false;
 document.body.classList.remove('show');
 $('#main').innerHTML='<div class="empty">正在读取质检数据…</div>';
 try{
  const data=snap?snap.data[j.job_id]:await call('/api/quality/workbench/jobs/'+encodeURIComponent(j.job_id));
  if(ticket!==loading)return;
  if(job?.group!==j.group)driftRole='';
  job=j;page=view;segments=data.segments;loadRoles();
  const first=segments.find(s=>s.position===position)||
    (view==='retry'?segments.find(s=>s.takes.length>1):null)||
    segments.find(s=>['warn','bad'].includes(status(s)[1]))||segments[0];
  initSelection(first);
  if(view==='drift')await loadTrend(ticket);
  if(ticket===loading){render();window.scrollTo(0,0)}
 }catch(err){if(ticket===loading)$('#main').innerHTML=empty(err.message,'<button class="btn" data-act="refresh">重新加载</button>')}
}
async function loadTrend(ticket){
 if(!job.project_id||!job.ordinal)return;
 if(!roleOptions.includes(driftRole))driftRole=selected()?.role||roleOptions[0];
 if(!driftRole)return;
 const list=snap?snap.drift[job.project_id]?.[driftRole]:
   (await call('/api/quality/projects/'+encodeURIComponent(job.project_id)+'/characters/'+encodeURIComponent(driftRole)+'/drift')).chapters;
 if(ticket!==loading)return;
 trend=list||[];atDrift=trend.some(c=>c.job_id===job.job_id);
 if(atDrift){
  const chapter=trend.find(c=>c.job_id===job.job_id);
  initSelection(segments.find(s=>s.role===driftRole&&s.position===chapter.review_positions[0])||segments.find(s=>s.role===driftRole));
 }
}
function shell(){
 if(snap?.listenOnly){
  $('#bar').innerHTML=`<div class="row green">${icon('wave',23)}<b>韵诵千言</b></div><small>本地离线试听 · 仅供组内使用</small>`;
  return
 }
 const count=segments.filter(s=>['warn','bad'].includes(status(s)[1])).length;
 $('#side').innerHTML=`<div class="logo"><span class="symbol">${[9,18,25,15,8].map(h=>'<i style="height:'+h+'px"></i>').join('')}</span>韵诵千言</div>
 <div class="section">质检工作台</div>
 ${Object.entries(nav).map(([key,title])=>`<button class="nav ${page===key?'on':''}" data-view="${key}" ${page===key?'aria-current="page"':''}>${icon(key,19)}${title}${key==='list'&&count?'<span class="n">'+count+'</span>':''}</button>`).join('')}
 <div class="rule"></div><div class="section">项目列表</div>
 ${projectList.map(([key,name],i)=>`<button data-project="${i}" class="nav project ${job?.group===key?'on':''}" title="${E(name)}"><i class="dot" style="--color:${colors[i%5]}"></i><span class="ellipsis">${E(name)}</span></button>`).join('')}
 <div class="railfoot"><div class="footnote"><div class="row"><i class="dot"></i><b>${snap?'本地离线版':'报告库已连接'}</b></div><small>${jobs.length} 个任务 · 只读质检</small></div></div>`;
 if(page==='sound'){
  $('#bar').innerHTML=`<div class="row">${control('menu','menu','展开导航','mobile icon')}${icon('sound')}音色试听</div>${link('dashboard','返回质检')}`;
  return
 }
 $('#bar').innerHTML=`<div class="row crumbs">${control('menu','menu','展开导航','mobile icon')}<span class="home">质检工作台</span>${icon('next',14)}<b class="ellipsis">${E(job?.name||'项目列表')}</b></div>
 <div class="row actions">${!snap?control('refresh','refresh','刷新数据'):''}${control('help','help','指标说明')}
 ${job?`<button data-act="export" class="btn primary">${icon('download',16)}导出<span class="wide" style="margin-left:-7px">报告</span></button>`:''}</div>`;
}
function heading(){
 const mode=job.experiment?'受控实验':replay()?'队列演练':job.mode==='offline'?'离线质检':'在线归档';
 return `<div class="between heading"><div class="row"><h1>${nav[page]}</h1>${badge(mode,replay()||job.experiment?'info':'ok')}</div>
 <div class="row"><select id="job" aria-label="选择任务">${groupJobs().map((j,i)=>opt(i,j.title,j===job)).join('')}</select>${control('info','file','项目任务一览')}</div></div>`
}
function metrics(){
 const all=segments.flatMap(s=>s.takes), counts=t=>segments.filter(s=>status(s)[1]===t).length;
 const n=segments.length,pass=counts('ok'),warn=counts('warn')+counts('bad'),offline=job.mode==='offline';
 const defs=[
 ['剧本片段',n,roleOptions.length+' 个角色','file','#476eb4','#edf2ff'],
 [job.experiment?'有音色分数':offline?'建议通过':'审核通过',job.experiment?segments.filter(s=>Number.isFinite(current(s)?.identity.self_similarity)).length:pass,job.experiment?'仅供比对':'占当前片段 <b>'+percent(n?pass/n:null)+'</b>','check','#0b876e','#e0f6ee'],
 [job.experiment?'待关注':offline?'建议复核 / 重试':'待处理',warn,segments.filter(s=>current(s)?.issue==='insufficient_audio'&&status(s)[1]==='warn').length+' 段音频不足','sound','#b87422','#fff1de'],
 ['音频候选',all.filter(t=>t.hash).length,offline?'含历史候选':segments.flatMap(s=>s.reviews).filter(r=>r.action==='retry'&&r.status==='submitted').length+' 次重试回执','wave','#7862bd','#f1edfe']];
 return `<div class="metrics">${defs.map(([title,v,detail,ic,tone,tint])=>`<div class="metric" style="--tone:${tone};--tint:${tint}"><span class="badge">${icon(ic,20)}</span><p>${title}</p><strong>${v}</strong><small>${detail}</small></div>`).join('')}</div>`
}
function available(){
 const query=search.trim().toLowerCase();
 return segments.filter(s=>(!query||[words(s),role(s.role),...s.takes.map(t=>t.content.transcript)].join(' ').toLowerCase().includes(query))
 &&(!roleFilter||roleFilter===s.role)
 &&(!filter||(filter==='flag'?['warn','bad'].includes(status(s)[1]):filter==='more'?s.takes.length>1:filter==='noted'?s.takes.some(t=>noteFor(s,t)):status(s)[1]===filter)));
}
function lineRows(rows){
 if(!rows.length)return empty('没有匹配的片段','<button class="link" data-act="clear">重置筛选</button>');
 return rows.map(s=>`<button data-pos="${s.position}" class="linerow ${pos===s.position?'selected':''}" title="${E(words(s))}">
 <span class="num">${num(s.position)}</span>${avatar(s.role)}<span class="ellipsis">${s.takes.some(t=>noteFor(s,t))?'✎ ':''}${E(words(s))}</span>
 ${badge(...status(s))}<span class="playmark" data-listen="${s.position}">${icon('play',12)}</span></button>`).join('')
}
function list(full){
 return `<div class="card list"><div class="cardtop"><h2>片段质检<span class="count" id="count">${available().length}</span></h2>${full?'<button class="link" data-act="clear">重置筛选</button>':link('list','查看全部')}</div>
 ${full?`<div class="filters"><input type="search" placeholder="搜索台词或转写" aria-label="搜索台词或转写" id="search" value="${E(search)}">
 <select id="roles" aria-label="筛选角色"><option value="">全部角色</option>${roleOptions.map(id=>opt(id,role(id),id===roleFilter)).join('')}</select>
 <select id="filter" aria-label="筛选状态">${[['','全部状态'],['flag','待处理'],['ok','通过'],['more','多个候选'],['noted','已有笔记']].map(([id,v])=>opt(id,v,filter===id)).join('')}</select></div>`:''}
 <div class="linerow labels"><span>#</span><span>角色</span><span>${job.experiment?'录音':'剧本原文'}</span><span>质检状态</span><span></span></div>
 <div class="lines" id="lines">${lineRows(available())}</div>
 ${full?'<div class="bottom small">点选片段查看转写、历史候选和复核笔记。</div>':''}</div>`
}

function takeName(t){return t.attempt?'重录 '+Number(t.attempt)+(Number.isFinite(t.candidate.speed)&&t.candidate.speed!==1?' · '+t.candidate.speed+'×':''):'初次录音'}
function time(v){return (v||0).toFixed(2)+' s'}
function source(t){return snap?(snap.audio[t.hash]?'data:audio/wav;base64,'+snap.audio[t.hash]:''):t.url||''}
function deck(){
 const s=selected(),t=chosen();
 if(!s||!t)return `<div class="card">${empty('暂无可试听候选')}</div>`;
 const has=!!source(t),c=t.candidate,canCompare=s.takes.length>1||relatedJobs(s).length>1;
 return `<section class="deck" aria-label="片段试听">
 <div class="between"><b class="row kicker">${icon('wave',19)}片段试听</b>
 ${s.takes.length>1?`<select id="attempt" aria-label="切换试听候选">${s.takes.map(a=>opt(a.attempt,takeName(a)+(a===current(s)?' · 当前':''),a===t)).join('')}</select>`:`<span class="meta">${takeName(t)}</span>`}</div>
 <div><div class="meta">${num(s.position)}　/　${E(role(s.role))}${t!==current(s)?'　·　历史候选':''}${c.cache_hit?'　·　缓存复用':''}</div>
 <div class="spoken">${E(c.text||words(s))}</div></div>
 ${transport(t,has,canCompare)}</section>`
}
function transport(t,has,canCompare=false){
 return `<div class="wave"><canvas id="wave" aria-hidden="true" hidden></canvas><div class="hint">${has?'正在读取波形…':'暂无可用音频'}</div>
 <input type="range" aria-label="播放进度" min="0" max="1000" step="1" value="0" id="seek" ${has?'':'disabled'}></div>
 <div class="between control"><div class="row control">${control('prev','prev','上一片段','transport')}
 <button class="mainplay" data-act="play" aria-label="播放" ${has?'':'disabled'}>${icon('play',20)}</button>
 ${control('next','skip','下一片段','transport')}<span class="time"><b id="time">0.00</b> / <span id="duration">${time(t.duration)}</span></span></div>
 <div class="row playback-options">${canCompare?'<button class="speed" data-act="versions">版本对听</button>':''}<button class="speed" data-act="speed" title="切换播放速度">${speed}×</button></div></div>`
}
function heat(){
 const ids=[...new Set([...roleOptions,...segments.flatMap(s=>Object.keys(current(s)?.identity.reference_scores||{}))])];
 if(!ids.length)return empty('暂无音色分数');
 return `<div class="card"><div class="cardtop"><h2>角色音色矩阵</h2>${page==='dashboard'?link('matrix','详细分析'):'<span class="small">当前候选 × 参考角色</span>'}</div>
 <div class="tablewrap"><table><thead><tr><th>片段</th>${ids.map(id=>'<th title="'+E(id)+'">'+E(role(id))+'</th>').join('')}</tr></thead><tbody>
 ${segments.map(s=>{
 const scores=current(s)?.identity.reference_scores||{};
 return `<tr><td><button class="heatname ${s.position===pos?'on':''}" data-pos="${s.position}"><span class="num">${num(s.position)}</span> ${E(role(s.role))}</button></td>
 ${ids.map(id=>{
 const v=scores[id];
 if(!Number.isFinite(v))return '<td class="tile none" title="缺少可用音色证据">—</td>';
 const risk=id!==s.role&&v>=scores[s.role];
 const color=v>.6?'#117d6f':v>.45?'#46ac97':v>.3?'#91d2be':v>.15?'#c7eade':v>0?'#e2f2ec':'#f0f5f4';
 return `<td class="tile ${id===s.role?'target':''} ${risk?'risk':''}" style="background:${color};color:${v>.6?'white':'#174f48'}"><button data-pos="${s.position}" title="${E(role(s.role))} 对比 ${E(role(id))}">${fmt(v)}</button></td>`
 }).join('')}</tr>`
 }).join('')}</tbody></table></div>
 <div class="legend"><span class="row">低 <i class="scale"></i> 高</span><span><i class="key"></i>目标音色</span><span>— 证据不足</span></div></div>`
}
function diff(cont,which){
 const ref=which==='ref',raw=cont[ref?'normalized_expected':'normalized_transcript'];
 if(!raw)return ref?'—':'未识别到文字';
 const chars=Array.from(raw), flags=[];
 for(const d of cont.differences||[]){
  for(let i=Math.max(0,d[which+'_start']);i<Math.min(chars.length,d[which+'_end']);i++)flags[i]=d.type;
 }
 return chars.map((ch,i)=>flags[i]?`<mark class="${E(flags[i])}">${E(ch)}</mark>`:E(ch)).join('');
}
const datum=(name,html)=>`<div class="datum"><span>${name}</span><span>${html}</span></div>`;
const stat=(label,val)=>`<div><small>${label}</small><b>${val}</b></div>`;
function evidence(full=false){
 const s=selected(),t=chosen();
 if(!s||!t)return '';
 const q=t.identity,c=t.content,ctx=t.context,sug=t.suggestion,ref=t.candidate.synthesis_text||t.candidate.text;
 const score=q.self_similarity,issue=issueNames[t.issue]||'待核对',brief=noteFor(s,t);
 const title=job.experiment?'音色证据':'质检详情';
 const reason=t.error?'候选读取或模型推理失败，请检查录音。':sug.reason||(job.experiment?'受控声纹实验，仅核对音色。':'暂无审核建议');
 const tone=sug.action==='accept'?'ok':sug.action==='manual'?'warn':sug.action==='retry'?'bad':'neutral';
 return `<div class="card pad"><div class="between"><h2>${title}</h2>${badge(job.experiment?'未做转写':issue,tone)}</div>
 <div class="row note ${tone} space">${icon(tone==='ok'?'check':'sound',17)}<span>${E(reason)}</span></div>
 ${!job.experiment?`<div class="compare">
 ${datum('合成文本',c.differences?.length?diff(c,'ref'):E(ref||'—'))}
 ${datum('语音转写',c.differences?.length?diff(c,'hyp'):E(c.transcript||'未转写'))}
 ${c.differences?.length?datum('差异类型',c.differences.map(d=>E(({deletion:'缺少',insertion:d.possible_repeat?'疑似重复':'多出',substitution:'替换'})[d.type]||'差异')+' '+E(d.expected||'')+(d.type==='substitution'?' → ':'')+E(d.recognized||'')).join('　')):''}
 </div>`:''}
 <div class="statrow">${stat('音色相似度',fmt(score))}${stat('角色差值',fmt(q.margin))}${job.experiment?stat('有效时长',time(t.active)):stat('字符错误率',percent(c.cer))}</div>
 ${c.diagnostic_only?'<p class="small space">短句转写仅供试听定位，不能据此确认错读。</p>':''}
 ${ctx.status?`<div class="compare">${datum('短句辅助',E(contexts[ctx.status]||ctx.status)+' · '+t.anchors+' 条历史录音'+(ctx.pooled_similarity!=null?' · '+fmt(ctx.pooled_similarity):''))}</div>`:''}
 ${full?`<div class="compare">
 ${t.candidate.instruction?datum('朗读指令',E(t.candidate.instruction)):''}
 ${datum('合成语速',t.candidate.speed?E(t.candidate.speed)+'×':'未提供')}
 ${q.thresholds?datum('音色门槛','相似度 ≥ '+fmt(q.thresholds.self_min)+'　差值 ≥ '+fmt(q.thresholds.margin_min)):''}
 ${t.candidate.voice_id?datum('声音档案',E(t.candidate.voice_id)):''}
 ${brief?datum('我的记录',E(brief.state)+' · '+E(brief.text)):''}
 </div>`:''}
 <div class="bottom between"><button class="link" data-act="note">${icon('pen',15)}${brief?'查看复核笔记':'添加复核笔记'}</button>
 ${page==='list'?link('retry','候选对比'):link('list','逐句复核')}</div></div>`
}
function events(){
 const s=selected();if(!s)return '';
 const first=s.takes[0],last=s.takes.at(-1), retries=s.reviews.filter(r=>r.action==='retry'&&r.status==='submitted');
 const delta=(v,w)=>Number.isFinite(v)&&Number.isFinite(w)?(w>v?'+':'')+fmt(w-v):'—';
 return `<div class="card pad"><div class="between"><h2>候选与回执</h2>${badge(retries.length+' 次重试回执','info')}</div>
 <p class="small space">建议由 C 生成。下方仅把有提交回执的动作计为已执行。${replay()?'此任务使用本地回放。':''}</p>
 ${first&&last!==first?`<div class="statrow">${stat('首版 → 末版 CER',percent(first.content.cer)+' → '+percent(last.content.cer))}${stat('音色变化量',delta(first.identity.self_similarity,last.identity.self_similarity))}</div>`:''}
 <div class="timeline space">${s.takes.map(t=>`<div class="event ${t.attempt===attempt?'on':''}">
 <div class="between"><button data-attempt="${t.attempt}" class="link">${icon('sound',16)}${takeName(t)}</button>${badge(t===current(s)?'当前候选':'历史候选',t===current(s)?'ok':'neutral')}</div>
 <p>${E(actions[t.suggestion.action]||'未给出建议')} · ${time(t.duration)} · CER ${percent(t.content.cer)}</p>
 <p class="muted">${E(t.suggestion.reason||'无质检意见')}</p>
 ${s.reviews.filter(r=>r.attempt===t.attempt).map(r=>`<div class="note"><b>${r.status==='submitted'?'已提交':'提交冲突'} · ${E(({retry:'重试',manual:'转人工',accept:'通过'})[r.action])} · ${r.source==='operator'?'操作员':'策略'}</b><br>${E(r.reason)}${r.instruction?'<br>指令　'+E(r.instruction):''}${r.speed?'<br>语速　'+E(r.speed)+'×':''}${r.synthesis_text?'<br>合成文本　'+E(r.synthesis_text):''}${r.selected_attempt!=null?'<br>选用候选　'+E(r.selected_attempt):''}</div>`).join('')}
 </div>`).join('')}</div>
 ${!s.reviews.length?'<p class="note">没有审核回执。历史录音不代表由 C 触发了重试。</p>':''}</div>`
}
function driftPanel(){
 const options=jobs.filter(j=>j.ordinal&&j.script_version).sort((a,b)=>(b.experiment||0)-(a.experiment||0));
 if(!job.ordinal||!trend.length)return `<div class="card">${empty('当前任务没有可用的跨章档案',
 '<p>请先通过 chapter-index 建档，或选择已有档案。</p>'+(options.length?'<button data-track="'+jobs.indexOf(options[0])+'" class="btn primary">查看 '+E(options[0].name)+'</button>':''))}</div>`;
 const color=c=>c.status==='persistent_drift'?'#c94d41':c.status==='watch'||c.status==='role_conflict'?'#c27924':'#098472';
 const label=c=>c.reset_reason==='voice_changed'?'换声重建':driftLabels[c.status]||c.status;
 let prev=null;
 const min=Math.min(0,...trend.map(c=>c.median_reference??0));
 const y=v=>184-(v-min)/(1-min)*148;
 const svg=`<svg viewBox="0 0 640 229" aria-label="按章节显示参考音相似度中位数">
 ${[0,.25,.5,.75,1].map(v=>`<path d="M48 ${y(v)}H625" stroke="#e4ecec"/><text x="25" y="${y(v)+4}">${v}</text>`).join('')}
 ${trend.map((c,i)=>{
 const v=c.median_reference,x=trend.length===1?335:75+(i/(trend.length-1))*525,ok=Number.isFinite(v);
 const join=prev&&ok&&!c.reset_reason&&trend[i-1].ordinal+1===c.ordinal?`<path d="M${prev}L${x} ${y(v)}" fill="none" stroke="#83b6ab" stroke-width="2.5"/>`:'';
 prev=ok?x+' '+y(v):null;
 return `${join}<g data-chapter="${i}" class="point">${ok?`<circle cx="${x}" cy="${y(v)}" r="6" stroke="${color(c)}" stroke-width="3" fill="${job.job_id===c.job_id?color(c):'white'}"/><text x="${x}" y="${y(v)-15}">${fmt(v)}</text>`:''}<text x="${x}" y="211">第 ${c.ordinal} 章</text></g>`
 }).join('')}</svg>`
 return `<div class="grid"><div class="card pad"><div class="between"><h2>跨章声纹趋势</h2><select id="trendRole" aria-label="趋势角色">${roleOptions.map(k=>opt(k,role(k),k===driftRole)).join('')}</select></div>
 <div class="graph">${svg}</div><p class="small">纵轴为与参考音的相似度中位数。串角单独标记，角色档案变化时重建基准。</p>
 ${trend.length===1?'<div class="note space">目前仅有一章。不同剧本版本不会计作多个章节。</div>':''}
 ${trend.length===1&&options[0]?.experiment?'<button class="link space" data-track="'+jobs.indexOf(options[0])+'">查看六章演练 '+icon('arrow',16)+'</button>':''}
 <div class="v8 space">${trend.map((c,i)=>`<button class="chapter ${c.job_id===job.job_id?'on':''}" data-chapter="${i}"><b>第 ${c.ordinal} 章</b><span class="grow small">有效 ${c.usable} 句 · 偏移 ${c.shift_count} 句</span>${badge(label(c),c.status==='persistent_drift'?'bad':c.review_positions.length?'warn':'ok')}</button>`).join('')}</div></div>
 <div class="stack detail">${atDrift?`${deck()}<div class="card pad"><h2>本章证据</h2><div class="v8 space">${trend.find(c=>c.job_id===job.job_id).lines.map(l=>`<button class="chapter ${pos===l.position?'on':''}" data-pos="${l.position}"><b>${num(l.position)}</b><span class="grow">参考音 ${fmt(l.reference_similarity)} · 基准 ${fmt(l.baseline_similarity)}</span>${badge(({shift:'偏移',eligible:'基准样本',consistent:'稳定',role_conflict:'疑似串角',insufficient_audio:'证据不足',duplicate:'已排重',flagged:'待复核'})[l.status]||'未计入',l.status==='shift'||l.status==='role_conflict'?'warn':'neutral')}</button>`).join('')}</div></div>`:`<div class="card">${empty('当前版本已被替换，请选择最新章节')}</div>`}
 </div></div>`
}
function render(){
 stop();shell();
 if(page==='sound'){showLibrary();return}
 const content=page==='drift'?driftPanel():!segments.length?empty('此任务暂无片段'):page==='dashboard'?`${metrics()}<div class="grid summary">${list(false)}${deck()}${heat()}${evidence()}</div>`:
 `<div class="grid"><div class="stack">${page==='matrix'?heat():list(true)}${page==='retry'?events():''}
 ${page==='matrix'?'<div class="note">每行对应当前选用的一条录音，每列对应一份角色参考音。数值为余弦相似度，橙色边框提示其他角色得分不低于目标。</div>':''}</div>
 <div class="stack detail">${deck()}${evidence(true)}</div></div>`;
 $('#main').innerHTML=heading()+content+`<div class="footer">${job.experiment?'AISHELL-3 受控演练，使用不同说话人模拟音色偏移。':replay()?'隔离队列演练 · 录音来自回放，操作员审核为模拟动作。':job.mode==='offline'?'离线质检 · 模型建议仅供复核，未向 B 服务提交审核。':'任务归档 · 以实际回执为准。'}　复核笔记仅保存在当前浏览器。</div>`;
 prepare();
}

let peaks=null;
function stop(){
 if(player){player.pause();player.removeAttribute('src');player.load();player=null}
 peaks=null;
}
function wave(){
 const cv=$('#wave');if(!cv||!peaks)return;
 if(cv.hidden){cv.hidden=false;$('.hint').hidden=true}
 const w=cv.clientWidth,h=cv.clientHeight,d=window.devicePixelRatio||1;
 cv.width=w*d;cv.height=h*d;
 const ctx=cv.getContext('2d');ctx.scale(d,d);
 const progress=player?.currentTime/(player?.duration||1);
 const bars=Math.max(1,Math.floor(w/4)),step=w/bars;
 ctx.lineWidth=2.4;ctx.lineCap='round';
 for(let k=0;k<bars;k++){
  const start=Math.floor(k*peaks.length/bars),end=Math.ceil((k+1)*peaks.length/bars);
  let level=0;for(let i=start;i<end;i++)level=Math.max(level,peaks[i]);
  const size=Math.max(1,Math.pow(level,.72)*(h-6)/2);
  ctx.strokeStyle=k/bars<=progress?'#ffffff':'#7be3c3';
  ctx.beginPath();ctx.moveTo(k*step+2,h/2-size);ctx.lineTo(k*step+2,h/2+size);ctx.stroke();
 }
}
function prepare(t=chosen()){
 if(!t||!$('.deck')||!source(t))return;
 const local=!!snap||t.url.startsWith('/');
 const audio=player=new Audio();audio.preload=local?'metadata':'none';audio.playbackRate=speed;
 function sync(){
  if(audio!==player)return;
  const dur=audio.duration||t.duration||1;
  $('#duration').textContent=time(dur);$('#time').textContent=audio.currentTime.toFixed(2);
  $('#seek').value=audio.currentTime/dur*1000;
  $('.mainplay').innerHTML=icon(audio.paused?'play':'pause',20);$('.mainplay').setAttribute('aria-label',audio.paused?'播放':'暂停');wave()
 }
 audio.ontimeupdate=audio.onplay=audio.onpause=audio.onloadedmetadata=audio.onended=sync;
 audio.onerror=()=>{if(audio===player){$('.hint').hidden=false;$('.hint').textContent='音频无法读取，请检查来源';$('#wave').hidden=true;peaks=null;$('.mainplay').disabled=true}};
 audio.src=source(t);
 if(!local){$('.hint').textContent='点击播放从 B 服务读取录音';return}
 (async()=>{
  audioContext??=new OfflineAudioContext(1,1,16000);
  const response=await fetch(audio.src);
  if(!response.ok)throw Error();
  const buf=await audioContext.decodeAudioData(await response.arrayBuffer());
  if(player!==audio)return;
  const arr=buf.getChannelData(0);
  peaks=new Float32Array(1024);let max=.00001;
  for(let i=0;i<arr.length;i++){
   const k=Math.floor(i/arr.length*1024),a=Math.abs(arr[i]);peaks[k]=Math.max(peaks[k],a);max=Math.max(max,a)
  }
  for(let k=0;k<peaks.length;k++)peaks[k]/=max;
  wave()
 })().catch(()=>{if(player===audio)$('.hint').textContent='波形暂不可用'});
}
function play(){if(player)player.paused?player.play().catch(()=>toast('无法播放这条录音')):player.pause()}
function selectLine(n,a,listen=false){
 const s=segments.find(s=>s.position===n);if(!s)return;
 const lineScroll=$('#lines')?.scrollTop||0;
 initSelection(s,a);render();if($('#lines'))$('#lines').scrollTop=lineScroll;
 if(listen)play();
 if(window.innerWidth<=820)$('.deck')?.scrollIntoView({behavior:'smooth',block:'nearest'})
}
function modal(title,body,footer=''){
 const dialog=$('#modal');
 dialog.innerHTML=`<div class="between"><h2>${title}</h2>${control('close','x','关闭')}</div>${body}<div class="modalfoot">${footer||'<button class="btn primary" data-act="close">知道了</button>'}</div>`;
 if(!dialog.open)dialog.showModal()
}
function relatedJobs(s){
 if(!s?.segment_id||!s.role||!job.project_id||!job.chapter_id)return [job];
 return groupJobs().filter(j=>j.mode===job.mode&&j.project_id===job.project_id&&j.chapter_id===job.chapter_id)
  .sort((a,b)=>String(a.script_version).localeCompare(String(b.script_version),'zh',{numeric:true}));
}
let versionTicket=0;
$('#modal').addEventListener('close',()=>{
 versionTicket++;
 $('#modal').querySelectorAll('audio').forEach(a=>{a.pause();a.removeAttribute('src');a.load()});
 $('#modal').replaceChildren()
});
async function versions(){
 player?.pause();
 const s=selected(),ticket=++versionTicket,container=$('#modal'),entries=[],seen=new Map();
 modal('版本对听','<p>正在对齐同一片段的候选…</p>');
 let skipped=0;
 for(const j of relatedJobs(s)){
  if(ticket!==versionTicket)return;
  try{
   const lines=j===job?segments:(snap?snap.data[j.job_id]:await call('/api/quality/workbench/jobs/'+encodeURIComponent(j.job_id))).segments;
   const found=j===job?[s]:lines.filter(x=>x.segment_id===s.segment_id&&x.role===s.role);
   if(found.length!==1){skipped++;continue}
   for(const t of found[0].takes){
    const label='V'+(j.script_version??'?')+' · '+takeName(t);
    const reuse=t.hash&&seen.get(t.hash);
    if(t.hash&&!reuse)seen.set(t.hash,label);
    entries.push({j,t,label,reuse,line:found[0]})
   }
  }catch{skipped++}
 }
 if(!container.open||ticket!==versionTicket)return;
 const changed=entries.some(r=>r.t.candidate.text!==words(s));
 const cards=entries.map(({j,t,label,reuse,line},i)=>{
  const thisTake=j===job&&t.attempt===attempt;
  const c=t.candidate;
  return `<article class="version-card ${thisTake?'focus':''}">
   <div class="between wrap"><b>${E(label)}</b>${thisTake?badge('正在查看','ok'):badge(t===current(line)?'该版当前候选':'历史候选')}</div>
   ${changed?'<p class="break">'+E(c.text)+'</p>':''}
   <p class="break">${E(c.instruction||'未记录指令')}　·　${time(t.duration)}</p>
   <div class="between wrap"><span class="break">转写　${t.content.differences?.length?diff(t.content,'hyp'):E(t.content.transcript||'未转写')}</span><span class="small">CER　${percent(t.content.cer)}</span></div>
   ${reuse?'<small class="green">与 '+E(reuse)+' 为同一段录音</small>':''}
   ${source(t)?`<audio data-clip="${i}" aria-label="${E(label)}" controls preload="none"></audio>`:'<p>音频不可用</p>'}
   </article>`
 }).join('');
 modal('版本对听',`<p class="break">${E(role(s.role))}　·　${E(words(s))}</p>
  <div class="between wrap small"><span>${entries.length} 条候选　·　${seen.size} 段独立录音</span>
  <span>${skipped?skipped+' 个任务未匹配':'按剧本版本和尝试号排序'}</span></div>
  <div class="version-list">${cards}</div>
  ${entries.some(r=>r.t.content.diagnostic_only)?'<small>短句转写只供定位，请试听确认发音和重音。</small>':''}`,
  '<button class="btn" data-act="close">返回</button><button id="sequence" class="btn primary">连续播放</button>');
 const players=[...container.querySelectorAll('audio')],queued=new Set(),playlist=[];
 let sequence=false;
 const button=$('#sequence');
 const stopAll=()=>{sequence=false;button.textContent='连续播放';players.forEach(a=>a.pause())};
 function startAt(n){
  const a=playlist[n];
  if(!a){stopAll();return}
  a.currentTime=0;
  a.closest('article').scrollIntoView({block:'nearest'});
  a.play().catch(()=>{stopAll();button.textContent='播放失败，重试'})
 }
 for(const a of players){
  const t=entries[+a.dataset.clip].t;
  if(snap||t.url?.startsWith('/'))a.preload='metadata';
  a.src=source(t);
  if(!queued.has(t.hash)){playlist.push(a);queued.add(t.hash)}
  a.onplay=()=>{players.forEach(other=>{if(other!==a)other.pause()});a.closest('article').classList.add('playing')};
  a.onpause=()=>a.closest('article').classList.remove('playing');
  a.onended=()=>{if(sequence&&ticket===versionTicket)startAt(playlist.indexOf(a)+1)};
  a.onerror=()=>{if(ticket===versionTicket){stopAll();button.textContent='音频不可用'}}
 }
 button.disabled=!playlist.length;
 button.onclick=()=>{
  if(sequence){stopAll();return}
  sequence=true;button.textContent='停止播放';startAt(0)
 };
}
function projectInfo(){
 const group=groupJobs();
 const rows=group.map((j,i)=>`<button class="chapter ${job===j?'on':''}" data-job-index="${i}">
 <span class="grow"><b class="break">${E(j.title)}</b>
 <small style="display:block">${j.segment_count} 个片段　${j.candidate_count} 条候选　${j.retry_count} 次重试回执</small></span>
 ${j.experiment?badge('声纹实验','info'):badge(j.attention_count+' 个待处理',j.attention_count?'warn':'neutral')}${icon('next',15)}</button>`).join('');
 modal('项目任务一览',`<p>${E(job.name)} · ${group.length} 个任务。按任务分开统计，避免将同一章的不同版本当成独立章节。</p>
 <div class="v8" style="max-height:37vh;overflow:auto">${rows}</div>
 <h3 class="space">当前任务</h3><div class="compare">${datum('任务 ID',E(job.job_id))}${datum('项目 ID',E(job.project_id||'未提供'))}${datum('章节 ID',E(job.chapter_id||'未建档'))}${datum('任务状态',E(job.state))}${datum('剧本版本',E(job.script_version??'未提供'))}</div>
 <p>页面片段从 01 起显示，导出报告和 B 接口中的位置、尝试号均从 0 开始。</p>`);
}
function note(){
 const old=noteFor(selected(),chosen());
 modal('复核笔记',`<p class="break">${num(pos)} · ${E(role(selected().role))} · ${takeName(chosen())}</p><p class="break">${E(words(selected()))}</p>
 <label>试听结论<select id="verdict">${['待确认','试听无误','建议重录','需核对角色'].map(v=>opt(v,v,old?.state===v)).join('')}</select></label>
 <label>备注<textarea id="remarks" placeholder="记录发音、语速、情绪或音色问题…" maxlength="800" rows="4">${E(old?.text)}</textarea></label>
 <small>按任务和候选单独保存。不会修改 B 的审核状态，清除浏览器数据后记录会丢失。</small>`,
 `${old?'<button class="btn" data-act="remove">删除笔记</button>':''}<button class="btn primary" data-act="save">保存笔记</button>`)
}
function save(remove=false){
 const key=noteId(selected(),chosen());
 const copy={...notes};if(remove)delete copy[key];else copy[key]={state:$('#verdict').value,text:$('#remarks').value.trim()};
 try{localStorage.setItem(storeKey,JSON.stringify(copy))}catch{return toast('浏览器禁止本地存储，笔记未保存')}
 notes=copy;$('#modal').close();if(remove&&filter==='noted')resetFilters();render();toast(remove?'已删除本地笔记':'已保存到当前浏览器')
}
function download(){
 const rows=[['项目','任务','任务 ID','模式','位置','片段 ID','角色','原文','合成文本','候选','当前候选','片段状态','转写','CER','仅供诊断','相似度','差值','建议','原因','回执','试听结论','笔记']];
 for(const s of segments)for(const t of s.takes){
  const n=noteFor(s,t);
  rows.push([job.name,job.title,job.job_id,job.mode,s.position,s.segment_id,role(s.role),t.candidate.text,t.candidate.synthesis_text,t.attempt,t===current(s)?'是':'否',s.state,t.content.transcript,t.content.cer,t.content.diagnostic_only?'是':'否',t.identity.self_similarity,t.identity.margin,t.suggestion.action,t.suggestion.reason,s.reviews.filter(r=>r.attempt===t.attempt).map(r=>r.status+' / '+r.action+' / '+(r.source||'')).join(' | '),n?.state,n?.text]);
 }
 const escapeCell=v=>'"'+(typeof v==='string'&&/^\s*[=+@-]/.test(v)?"'":'')+String(v??'').replaceAll('"','""')+'"';
 const file=new Blob(['\uFEFF'+rows.map(r=>r.map(escapeCell).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8;'});
 const a=document.createElement('a');a.href=URL.createObjectURL(file);
 a.download=('质检报告_'+job.name+'_'+job.title+'.csv').replace(/[\\/:*?"<>|]/g,'_');
 a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000);$('#modal').close()
}
function updateFilters(){
 const rows=available(),s=selected();
 if(!rows.includes(s)&&rows.length||!rows.length&&s){
  const id=document.activeElement?.id,k=$('#search')?.selectionStart;
  initSelection(rows[0]);render();
  if(id){document.getElementById(id)?.focus();if(id==='search')$('#search').setSelectionRange(k,k)}
 }else{
  $('#lines').innerHTML=lineRows(rows);$('#count').textContent=rows.length
 }
}
async function navigate(next){
 if(!job)return;
 page=next;document.body.classList.remove('show');resetFilters();
 if(!selected())initSelection(segments[0]);
 if(next==='retry'&&!(selected()?.takes.length>1))initSelection(segments.find(s=>s.takes.length>1)||selected());
 const ticket=++loading;
 if(next==='drift'){
  try{await loadTrend(ticket)}catch{trend=[];toast('没有可用的跨章数据')}
 }
 if(ticket!==loading)return;
 render();window.scrollTo(0,0);
}
const handlers={
 menu:()=>document.body.classList.toggle('show'),
 refresh:()=>start(true),help:()=>modal('工作台说明',`<p><b>项目总览</b>　统计当前任务选用的片段。候选数包含不同尝试号，缓存复用也会占用候选记录。切换右上方的任务可查看另一版。</p>
 <p><b>音色相似度</b>　CAM++ 余弦分数，越高越接近对应参考音。角色差值为目标分数减去最接近的其他角色分数。短句可能无法独立判定音色，空值表示证据不足或没有检测。</p>
 <p><b>字符错误率（CER）</b>　识别文本与规范化合成文本之间的编辑距离除以目标字数。高亮显示替换、缺少或多出的字，转写差异需要试听确认。</p>
 <p><b>审核状态</b>　模型建议、实际回执和个人笔记分开记录。音色分数和转写无法判断朗读情绪。</p>
 <p>空格键播放或暂停，左右方向键切换片段。导出 CSV 可保存当前任务的全部候选和本地笔记。仅供组内联调。</p>`),
 close:()=>$('#modal').close(),versions,note,save:()=>save(),remove:()=>save(true),play,
 prev:()=>step(-1),next:()=>step(1),clear:()=>{resetFilters();if(!selected())initSelection(segments[0]);render()},
 speed:()=>{const choices=[1,1.25,1.5,2,.75];speed=choices[(choices.indexOf(speed)+1)%choices.length];if(player)player.playbackRate=speed;$('.speed').textContent=speed+'×'},
 info:projectInfo,
 export:()=>modal('导出质检报告',`<p>${E(job.name)} · ${E(job.title)}</p><p>导出当前任务的全部 ${segments.reduce((n,s)=>n+s.takes.length,0)} 条候选记录，包含台词、转写、评分、审核回执和当前浏览器的复核笔记，不含音频。筛选条件不会减少导出条数。</p>`,'<button class="btn" data-act="close">取消</button><button class="btn primary" data-act="download">下载 CSV</button>'),download
};
function step(by){
 if(page==='sound'){advanceSample(by);return}
 const pool=page==='drift'?segments.filter(s=>s.role===driftRole):available();
 if(!pool.length)return;
 const i=pool.indexOf(selected());selectLine(pool[(i+by+pool.length)%pool.length].position)
}
document.addEventListener('click',e=>{
 const el=e.target.closest('[data-act],[data-view],[data-project],[data-pos],[data-attempt],[data-chapter],[data-track],[data-job-index]');
 if(!el)return;
 const d=el.dataset;
 if(d.act)handlers[d.act]?.();
 else if(d.jobIndex!==undefined){$('#modal').close();openJob(groupJobs()[+d.jobIndex],page)}
 else if(d.view)navigate(d.view);
 else if(d.project!==undefined)openJob(jobs.find(j=>j.group===projectList[+d.project][0]));
 else if(d.pos!==undefined)selectLine(+d.pos,undefined,!!e.target.closest('[data-listen]'));
 else if(d.attempt!==undefined){selectLine(pos,+d.attempt);play()}
 else if(d.chapter!==undefined){const c=trend[+d.chapter];openJob(jobs.find(j=>j.job_id===c.job_id),'drift')}
 else if(d.track!==undefined)openJob(jobs[+d.track],'drift')
});
document.addEventListener('input',e=>{
 if(e.target.id==='seek'&&player&&player.duration)player.currentTime=player.duration*e.target.value/1000;
 if(e.target.id==='search'){search=e.target.value;updateFilters()}
});
document.addEventListener('change',e=>{
 const id=e.target.id,v=e.target.value;
 if(id==='job')openJob(groupJobs()[+v],page);
 if(id==='roles'){roleFilter=v;updateFilters()}
 if(id==='filter'){filter=v;updateFilters()}
 if(id==='attempt')selectLine(pos,+v);
 if(id==='trendRole'){driftRole=v;navigate('drift')}
});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape')document.body.classList.remove('show');
 if($('#modal').open||(!job&&!snap?.listenOnly)||e.target.closest('textarea,input,button,select')||e.ctrlKey||e.metaKey||e.altKey)return;
 if(e.code==='Space'){e.preventDefault();play()}
 if(e.key==='ArrowRight')step(1);if(e.key==='ArrowLeft')step(-1)
});
const starKey='yunsong.auditions.stars.v1';
let starred=new Set(),section=snap?.castFirst?'cast':'same',samples=[],sampleIndex=0,playingList=false;
try{starred=new Set(JSON.parse(localStorage.getItem(starKey)||'[]'))}catch{}
const sections={
 ...(snap?.casting?{cast:['智能选声','按角色分配不同音色。修改角色要求后自动重排，锁定的声音会保留。']}:{}),
 same:['同句对听','四种音色读同一句话，留意哪种声音更适合角色。这里使用 B 的普通朗读样音。'],
 pair:['参考音与配音','先听参考原音，再听同一音色的 CosyVoice 合成结果。已导入的小说录音也会列在对应音色下。'],
 male:['更多男声','每人两段 AISHELL-3 真人录音，已调整试听音量。还没有用这些声音合成小说。'],
 female:['更多女声','每人两段 AISHELL-3 真人录音，已调整试听音量。还没有用这些声音合成小说。'],
 stars:['我的收藏','每种收藏的声音保留一条原音，方便连续对听。收藏仅保存在当前浏览器，不修改角色绑定。']
};
function clipsFor(v){
 if(section==='same')return v.clips.filter(c=>c.kind==='same');
 if(section==='stars')return starred.has(v.id)?v.clips.slice(0,1):[];
 const extra=v.clips[0].kind==='extra';
 if(section==='pair')return extra?[]:v.clips;
 return extra&&v.gender===(section==='male'?'男声':'女声')?v.clips:[]
}
function starLabel(v){
 return starred.has(v.id)?'★ 已收藏':'☆ 收藏'
}
function showLibrary(){
 stop();playingList=false;samples=[];sampleIndex=0;
 const voices=snap.voices;
 const tabs=`<div class="pills sound-tabs">${Object.entries(sections).map(([id,[name]])=>`<button class="tab ${section===id?'on':''}" data-section="${id}" aria-pressed="${section===id}">${name}${id==='stars'?'<span id="starCount">'+starred.size+'</span>':''}</button>`).join('')}</div>`;
 if(section==='cast'){Casting.show(tabs);return}
 const items=voices.map(v=>{
  const clips=clipsFor(v);
  if(!clips.length)return '';
  const buttons=clips.map(c=>{
   const i=samples.push({v,c})-1;
   const name=c.kind==='extra'?'真人录音 '+c.label.slice(-1):c.text;
   return `<button class="audition" data-sample="${i}" aria-label="${E(v.id+' '+c.label+' '+name)}">
    <span class="listen-icon">${icon('play',12)}</span><span class="grow">${c.kind==='extra'?'':badge(c.label,c.kind==='ref'?'info':'ok')}${E(name)}</span>
    <small>${c.duration.toFixed(2)} s</small></button>`
  }).join('');
  return `<article class="card sample-card"><div class="between"><div class="row wrap"><h2>${E(v.id)}</h2>
   ${v.gender?badge(v.gender):''}${v.role?'<b class="green">《迟到》'+E(v.role)+'</b>':''}</div>
   <button class="star" data-star="${E(v.id)}" aria-pressed="${starred.has(v.id)}">${starLabel(v)}</button></div>
   ${buttons}</article>`
 }).join('');
 $('#main').innerHTML=`<div class="between heading wrap"><div class="row"><h1>角色音色试听</h1>${badge(voices.length+' 种声音 · '+voices.reduce((n,v)=>n+v.clips.length,0)+' 段音频','ok')}</div></div>
 ${tabs}
 <p class="muted sound-tip">${sections[section][1]}</p>
 ${items?`<div class="grid library"><div class="stack">${items}</div><div class="listening"><section class="deck" id="preview" aria-label="音色播放器"></section>
 <div class="between wrap small under-player"><span>空格播放或暂停　← → 切换</span><span>本组 ${samples.length} 段</span></div></div></div>`:
 empty('还没有收藏声音','<button class="btn" data-section="same">去听同句对比</button>')}
 <div class="footer">音频来源为 B 模块的 CosyVoice 合成样音、CosyVoice 旁白示例和 AISHELL-3 语料。仅供组内试听。</div>`;
 if(samples.length)chooseSample(0,false)
}
function chooseSample(i,autoplay=true,sequence=false){
 const previous=$('[data-sample][aria-current=true] .listen-icon');
 if(previous)previous.innerHTML=icon('play',12);
 stop();sampleIndex=i;playingList=sequence;
 const {v,c}=samples[i];
 const text=c.kind==='extra'?'真人录音 · '+c.label:'“'+c.text+'”';
 $('#preview').innerHTML=`<div class="between"><b class="row kicker">${icon('sound')}${E(v.id)} · ${E(section==='cast'?(v.gender||'旁白'):v.role||v.gender)}</b>
 <button id="queue" class="speed">${sequence?'停止连播':'从头连播'}</button></div>
 <div aria-live="polite"><div class="meta">${num(i)} / ${samples.length}　·　${E(c.kind==='extra'?'AISHELL-3　'+c.text:c.label)}</div>
 <div class="spoken">${E(text)}</div></div>${transport(c,true)}`;
 document.querySelectorAll('[data-sample]').forEach(el=>el.setAttribute('aria-current',String(+el.dataset.sample===i)));
 prepare(c);
 const active=player;
 function showPlayState(){
  if(active!==player)return;
  const mark=$('[data-sample="'+i+'"] .listen-icon');
  if(mark)mark.innerHTML=icon(active.paused?'play':'pause',12)
 }
 active.addEventListener('play',showPlayState);
 active.addEventListener('pause',showPlayState);
 active.addEventListener('ended',()=>{
  if(active!==player||!playingList)return;
  if(i+1<samples.length)chooseSample(i+1,true,true);
  else{playingList=false;$('#queue').textContent='从头连播'}
 });
 if(autoplay)play()
}
function advanceSample(by){
 if(samples.length)chooseSample((sampleIndex+by+samples.length)%samples.length,true,playingList)
}
document.addEventListener('click',e=>{
 if(page!=='sound')return;
 const el=e.target.closest('button');
 if(!el)return;
 const d=el.dataset;
 if(d.section){section=d.section;showLibrary()}
 else if(d.sample!==undefined){
  if(+d.sample===sampleIndex)play();else chooseSample(+d.sample)
 }else if(el.id==='queue'){
  if(playingList){playingList=false;player.pause();el.textContent='从头连播'}
  else chooseSample(0,true,true)
 }else if(d.star){
  const v=snap.voices.find(x=>x.id===d.star);
  if(starred.has(v.id))starred.delete(v.id);else starred.add(v.id);
  try{localStorage.setItem(starKey,JSON.stringify([...starred]))}catch{toast('浏览器禁止本地存储，本次收藏仅在页面打开期间有效')}
  if(section==='stars'){showLibrary();return}
  el.textContent=starLabel(v);el.setAttribute('aria-pressed',String(starred.has(v.id)));
  $('#starCount').textContent=starred.size
 }
});
window.addEventListener('resize',wave);
start();
