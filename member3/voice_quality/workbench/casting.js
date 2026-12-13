'use strict';
// C11. Local inference over cached CAM++ similarities, measured prosody and A's scene.
const Casting=(()=>{
 const emotions={angry:'愤怒',fearful:'害怕',sad:'悲伤',happy:'开心',surprised:'惊讶',neutral:'平静'};
 function parse(task,scene,voices){
  if(!task||typeof task.project_id!=='string'||!task.project_id.trim()||!Array.isArray(task.segments)||!task.segments.length)
   throw Error('请选择含 project_id 和 segments 的 A 模块任务 JSON');
  if(scene&&scene.project_id!==task.project_id)throw Error('角色表与任务的项目不同');
  if(!scene&&task.roles&&!Array.isArray(task.roles))throw Error('角色表格式错误');
  const meta=new Map((scene?.roles||task.roles||[]).map(r=>[r.character_id,r]));
  const roles=new Map();
  for(const line of task.segments){
   const id=line.character_id;
   if(typeof id!=='string'||!id.trim()||typeof line.text!=='string')throw Error('片段缺少角色 ID 或台词');
   if(!roles.has(id)){
    const m=meta.get(id)||{},prior=voices.find(v=>v.voice_id&&v.voice_id===m.voice_id);
    const name=String(m.name||line.role||id.slice(0,10));
    const gender=new Map([['male','男声'],['female','女声'],['男声','男声'],['女声','女声']]).get(m.gender);
    roles.set(id,{id,name,narrator:m.kind==='narrator'||name==='旁白',
     gender:gender||prior?.gender||'',prior:prior?.id||'',description:String(m.description||'').slice(0,200),lock:'',lines:[]});
   }
   roles.get(id).lines.push({text:line.text,emotion:line.emotion,level:Number.isFinite(line.intensity)?Math.max(0,Math.min(1,line.intensity)):.5,
    hint:String(line.delivery?.instruction||'')});
  }
  if(roles.size>32)throw Error('当前试听页最多处理 32 个角色，请分章导入');
  return {project:task.project_id,title:String(task.title||'导入的配音任务'),roles:[...roles.values()]};
 }
 function traits(r){
  const d=r.description;
  const fit=(s,low,high)=>low.test(s)?-1:high.test(s)?1:0;
  const cue=s=>[fit(s,/低沉|低音(?!量)|低声线|压低音调|浑厚|低缓|低音调/,/高音(?!量)|高亢|清亮|尖细|明亮/),
   fit(s,/沉稳|平缓|冷静|内敛|胆怯|怯怯|温柔|柔和|平静|克制/,/激动|质问|严厉|厉声|强势|活泼|开朗|急躁|愤怒|夸张/),
   fit(s,/慢|缓|从容|沉稳|迟疑/,/快(?!乐)|急|活泼|干脆/)];
  const agg=[0,0,0];
  for(const l of r.lines){
   const values=cue(l.hint);
   const mood=Object.hasOwn(emotions,l.emotion)?({angry:1,happy:.7,surprised:.8,fearful:-.35,sad:-.8,neutral:0})[l.emotion]:0;
   agg[0]+=values[0];agg[1]+=values[1]*(.5+.5*l.level)||mood*l.level;agg[2]+=values[2]||mood*l.level*.6;
  }
  const target=cue(d).map((x,i)=>x||(r.narrator?[0,-.4,-.25][i]:agg[i]/Math.max(1,r.lines.length)));
  const gender=/女声|女性|女子|少女|女孩|女主/.test(d)?'女声':/男声|男性|男子|少年|男孩|男主/.test(d)?'男声':r.gender;
  const age=/老年|年迈|长者|老人/.test(d)?'D':/中年|成熟/.test(d)?'C':/青年|年轻|少年|少女/.test(d)?'B':'';
  const labels=[['音高偏低','音高偏高'],['平稳','起伏明显'],['偏慢','偏快']];
  const tags=target.map((x,i)=>Math.abs(x)>.12?labels[i][+(x>0)]:'').filter(Boolean);
  return {gender,age,target,tags:[gender,...tags].filter(Boolean)};
 }
 function rank(roles,voices,ready){
  const goals=roles.map(traits);
  const allowed=roles.map((r,i)=>voices.filter(v=>r.lock?v.id===r.lock:
   (!ready||v.voice_id)&&(!goals[i].gender||v.gender===goals[i].gender)&&(r.narrator||v.voice_id!=='narrator')));
  const base=roles.map((r,i)=>allowed[i].map(v=>{
   const f=v.features,g=goals[i],ref=v.gender==='男声'?140:218;
   const features=[(f.hz-ref)/35,(f.span-5)/3,(f.pace-3.6)/.6].map(x=>Math.max(-1,Math.min(1,x)));
   let score=100;
   g.target.forEach((x,k)=>{score-=[22,19,14][k]*Math.abs(x-features[k])*(x===0 ? .18 : 1)});
   if(r.anchor)score-=32*(1-(r.anchor===v.id?1:f.similarity[r.anchor]||0));
   if(g.age&&g.age!==v.age)score-=18;
   if(r.narrator&&v.voice_id==='narrator')score+=24;
   return {v,score};
  }));
  // Expand the most constrained roles first. Keep alternatives for later speakers.
  const order=roles.map((_,i)=>i).sort((a,b)=>Number(!!roles[b].lock)-Number(!!roles[a].lock)||base[a].length-base[b].length);
  const penalty=(v,other)=>Math.max(0,v.features.similarity[other.id]-.12)*48;
  let beam=[{chosen:[],total:0}];
  for(const i of order){
   const next=[];
   for(const state of beam){
    const used=state.chosen.filter(Boolean);
    const options=base[i].filter(({v})=>!used.includes(v));
    if(!options.length){next.push({...state,total:state.total-1000});continue}
    for(const {v,score} of options){
     const chosen=state.chosen.slice();chosen[i]=v;
     next.push({chosen,total:state.total+score-used.reduce((sum,o)=>sum+penalty(v,o),0)});
    }
   }
   beam=next.sort((a,b)=>b.total-a.total).slice(0,64);
  }
  const chosen=beam[0].chosen;
  return roles.map((r,i)=>{
   const others=chosen.filter((v,k)=>v&&k!==i),v=chosen[i];
   const options=base[i].filter(x=>!others.includes(x.v)).map(x=>({...x,
    score:x.score-others.reduce((s,o)=>s+penalty(x.v,o),0),
    maxSim:others.length?Math.max(...others.map(o=>x.v.features.similarity[o.id])):null
   })).sort((a,b)=>Number(b.v===v)-Number(a.v===v)||b.score-a.score);
   return {goal:goals[i],voice:v,options};
  });
 }
 function plan(state,result){
  return {project_id:state.project,source:'C11',roles:state.roles.map((r,i)=>{
   const v=result[i].voice;
   return {character_id:r.id,name:r.name,voice_id:v?.voice_id||null,sample_id:v?.id||null,
    status:!v?'unassigned':!v.voice_id?'needs_profile':r.local?'needs_character_id':'proposal',
    local_role:!!r.local,locked:!!r.lock,reference_sha256:v?.voice_id?v.features.hashes[0]:null,
    audition_sha256:v?.features.hashes[0]||null,preferences:{gender:r.gender,description:r.description,anchor:r.anchor||null}};
  })};
 }
 // UI
 let state,index=0,ready=false,result,expanded=false;
 const ages={B:'14–25 岁组',C:'26–40 岁组',D:'41 岁以上组'};
 const storageKey=()=> 'yunsong.casting.v1.'+state.project;
 function restore(){
  try{
   const saved=new Map(JSON.parse(localStorage.getItem(storageKey())||'[]'));
   const taken=new Set();
   for(const r of state.roles){
    const id=saved.get(r.id);
    if(snap.voices.some(v=>v.id===id)&&!taken.has(id)){r.lock=id;taken.add(id)}
   }
  }catch{}
 }
 function persist(){
  try{
   const locks=new Map(JSON.parse(localStorage.getItem(storageKey())||'[]'));
   for(const r of state.roles)r.lock?locks.set(r.id,r.lock):locks.delete(r.id);
   localStorage.setItem(storageKey(),JSON.stringify([...locks]))
  }catch{toast('声音只在本次页面中锁定')}
 }
 function tag(v){return !v?'待分配':v.voice_id?'已建档':'待建档'}
 function optionsFor(r,row){
  if(!row.voice)return '<div class="note warn">符合要求的声音已用完。可放宽声音类型、切换到全部音色，或解锁其他角色。</div>';
  const choices=expanded?row.options:row.options.slice(0,3);
  return choices.map(({v,score,maxSim},i)=>{
   const c=v.clips[0],f=v.features;
   samples.push({v,c});
   const contrast=maxSim===null?'':' · 与其他角色最高相似度 '+maxSim.toFixed(2);
   return `<div class="proposal ${i===0?'top-choice':''}">
    <div class="between"><button class="pick-sound" data-sample="${i}" aria-label="试听 ${E(v.id)}">
     <span class="listen-icon">${icon('play',12)}</span><b>${E(v.id)}</b></button>
     <div class="row">${badge(i===0?(r.lock?'已锁定':'推荐'):'备选 '+i,i===0?'ok':'neutral')}
     <button class="link" data-pin="${E(v.id)}">${r.lock?'解锁':i===0?'锁定':'改用并锁定'}</button></div></div>
    <div class="small">${E([v.gender,ages[v.age],tag(v)].filter(Boolean).join(' · '))} · ${f.hz} Hz · 起伏 ${f.span.toFixed(1)} 半音 · 约 ${f.pace.toFixed(1)} 字/秒</div>
    <div class="small">相对匹配分 ${Math.round(score)}${contrast}</div></div>`
  }).join('')+(row.options.length>3?`<button class="link" id="moreChoices">${expanded?'收起备选':'查看全部 '+row.options.length+' 个可选声音'}</button>`:'');
 }
 function show(tabs){
  if(!state){state=parse(snap.casting,snap.casting,snap.voices);restore()}
  result=rank(state.roles,snap.voices,ready);
  const r=state.roles[index],row=result[index],goal=row.goal;
  const cues=[...new Set(r.lines.map(l=>[emotions[l.emotion],l.hint].filter(Boolean).join(' · ')).filter(Boolean))];
  const count=result.filter(x=>x.voice?.voice_id).length;
  const pinExtra=state.roles.some(x=>x.lock&&!snap.voices.find(v=>v.id===x.lock)?.voice_id);
  const left=state.roles.map((role,i)=>{
   const match=result[i],v=match.voice;
   return `<button data-role-index="${i}" class="role-option ${i===index?'active':''}" aria-pressed="${i===index}">
    <span class="grow"><b class="break">${E(role.name)}</b><small>${E(match.goal.tags.join(' · ')||'不限声线')}</small></span>
    <span class="voice-code">${E(v?.id||'—')}<small>${role.lock?'已锁定 · ':''}${tag(v)}</small></span>${icon('next',14)}</button>`
  }).join('');
  const text=r.lines[0]?.text;
  $('#main').innerHTML=`<div class="between heading wrap"><div class="row"><h1>智能选声</h1>${badge('CAM++ · 本地匹配','ok')}</div>
   <div class="row wrap"><button class="btn" id="importTask" title="选择 A 模块的 job JSON，可同时选中 scene.json">${icon('file',16)}导入剧本</button>
   <input id="castFiles" type="file" hidden multiple accept=".json">
   <button class="btn primary" id="saveCast">${icon('download',16)}导出方案</button></div></div>
   ${tabs}
   <div class="between wrap cast-head"><div class="row wrap"><h2 class="break">${E(state.title)}</h2>
   <span class="small">${state.roles.length} 个角色 · ${count} 个已建档音色</span></div>
   <div class="row wrap"><button class="link" id="example">载入《迟到》</button>
   <select id="castPool" aria-label="选择候选音色库">${opt('all','全部 21 种音色',!ready)}${opt('ready','仅用 B 已建档的 5 种',ready)}</select></div></div>
   <div class="casting">
   <div class="stack">
    <div class="card"><div class="cardtop"><h2>角色分配</h2><button class="link" id="newRole">＋ 添加角色</button></div>
     <div class="role-scroll">${left}</div></div>
    <div class="card pad cast-edit"><div class="between"><h2 class="break">${E(r.name)} · 选声要求</h2>
    ${r.local?'<button id="dropRole" class="link">移除</button>':''}</div>
    ${text?`<p class="break sample-line">“${E(text.slice(0,100))}”</p>`:''}
    <p class="small break">${E(cues.slice(0,2).join(' / ')||'可自行描述声音风格')}${cues.length>2?' 等':''}</p>
    <form id="roleForm"><label>声音类型<select id="castGender">${['','男声','女声'].map(g=>opt(g,g||'不限',g===r.gender)).join('')}</select></label>
    <label>偏好相似声线<select id="anchor">${opt('','不指定',!r.anchor)}${snap.voices.map(v=>opt(v.id,v.id+(starred.has(v.id)?' ★':''),v.id===r.anchor)).join('')}</select></label>
    <textarea id="description" maxlength="200" rows="2" aria-label="声音偏好" placeholder="如低沉、沉稳、语速慢，或清亮、开朗、语速快">${E(r.description)}</textarea>
    <div class="between wrap"><small>${r.lock?'先解锁再重新匹配':r.prior?'原配音 '+E(r.prior):'描述中的声别优先'}</small>
    <button class="btn primary" ${r.lock?'disabled':''}>重新匹配</button></div></form>
    </div>
   </div>
   <div class="stack cast-right">
    <div class="deck" id="preview" aria-label="候选音色试听" ${row.voice?'':'hidden'}></div>
    <div class="card pad"><div class="between wrap"><h2 class="break">${E(r.name)} · 参考音试听</h2><small>已排除其他角色的用声</small></div>
     <div class="note cast-explain">${E([goal.gender,ages[goal.age],...goal.tags.filter(t=>t!==goal.gender)].filter(Boolean).join('、')||'声音类型不限')}。${r.lock?'保留手动选择，解锁后可听其他候选。':r.narrator?'旁白优先沿用叙述音色。':'根据参考录音的音高、起伏和语速匹配，声纹越相似扣分越多。'}</div>
     <div class="v8">${optionsFor(r,row)}</div>
    </div>
   </div></div>
   <div class="footer">导入时请选择 A 模块的任务 JSON，可同时选中 scene.json 获取角色名及已有音色。试听播放参考录音。匹配分仅供排序，年龄组来自语料标注。锁定按项目和角色保存在此浏览器。待建档音色仅供试听，导出不会提交到 B。</div>`;
  if(samples.length)chooseSample(0,false);
  $('#castPool').onchange=e=>{
   if(e.target.value==='ready'&&pinExtra){e.target.value='all';toast('请先解锁待建档的音色');return}
   ready=e.target.value==='ready';refresh()
  };
  $('#roleForm').onsubmit=e=>{
   e.preventDefault();if(r.lock)return;
   r.gender=$('#castGender').value;r.description=$('#description').value.trim();r.anchor=$('#anchor').value;refresh();
   toast('已重新匹配未锁定的角色')
  };
  $('#anchor').disabled=$('#castGender').disabled=$('#description').disabled=!!r.lock;
  $('#importTask').onclick=()=>$('#castFiles').click();
  $('#castFiles').onchange=importFiles;
  $('#example').onclick=()=>{state=null;index=0;ready=false;refresh()};
  $('#newRole').onclick=()=>{
   if(state.roles.length>=32)return toast('当前最多支持 32 个角色');
   modal('添加试听角色','<label>角色名称<input type="search" maxlength="36" id="newName" placeholder="如 老管家"></label><label>声音描述<textarea id="newDesc" maxlength="200" placeholder="如 年迈的男性，低沉、稳重、语速慢"></textarea></label>',
    '<button class="btn primary" id="addVoiceRole">加入选声</button>');
   $('#addVoiceRole').onclick=()=>{
    const name=$('#newName').value.trim();
    if(!name||state.roles.some(x=>x.name===name))return toast('请填写未重复的角色名');
    state.roles.push({name,id:'local:'+Date.now(),local:true,narrator:name==='旁白',gender:'',prior:'',description:$('#newDesc').value.trim(),lock:'',lines:[]});
    $('#modal').close();index=state.roles.length-1;refresh()
   }
  };
  if($('#dropRole'))$('#dropRole').onclick=()=>{r.lock='';persist();state.roles.splice(index,1);index=0;refresh()};
  $('#saveCast').onclick=()=>{
   const blob=new Blob([JSON.stringify(plan(state,result),null,2)],{type:'application/json'});
   const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='韵诵千言_选声方案.json';
   a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000)
  };
  $('#main').onclick=e=>{
   const el=e.target.closest('[data-role-index],[data-pin],#moreChoices');
   if(page!=='sound'||section!=='cast'||!el)return;
   if(el.id==='moreChoices'){expanded=!expanded;showLibrary();return}
   if(el.dataset.pin){r.lock=r.lock?'':el.dataset.pin;persist()}
   else index=+el.dataset.roleIndex;
   refresh()
  };
 }
 function refresh(){expanded=false;showLibrary()}
 async function importFiles(e){
  try{
   const files=[...e.target.files];
   if(!files.length)return;
   if(files.length>2||files.some(f=>f.size>5*1024*1024))throw Error('请选择一个任务文件和可选的角色表，每份不超过 5 MB');
   const docs=await Promise.all(files.map(async f=>JSON.parse(await f.text())));
   const jobs=docs.filter(d=>Array.isArray(d?.segments));
   const scene=docs.find(d=>Array.isArray(d?.roles));
   if(jobs.length!==1||(docs.length===2&&(!scene||scene===jobs[0])))throw Error('请选择一份 job JSON，可同时选择 scene.json');
   state=parse(jobs[0],scene,snap.voices);restore();index=0;ready=false;refresh()
  }catch(err){toast(err instanceof SyntaxError?'无法解析 JSON 文件':err.message)}
 }
 return {parse,traits,rank,plan,show};
})();
