"""由已评分的标签生成本地逐项复核页，正文可由操作者按需在浏览器内载入。"""
import argparse
import json
from pathlib import Path
from scripts.score_generalization import GOLD,OUT,read

TEMPLATE="""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>四部白话小说 · 跨作品测试与复核</title>
<style>
*{box-sizing:border-box}body{margin:0;color:#203835;background:#f4f5f0;font:15px/1.7 system-ui,"Microsoft YaHei",sans-serif}
header{background:#133d3c;color:white;padding:31px 0;border-bottom:4px solid #cfab67}
header div,main{width:min(1140px,94%);margin:auto}h1{font:700 clamp(25px,4vw,37px)/1.5 SimSun,serif;margin:4px 0}
h2{font-size:21px;margin:22px 0 8px}p{margin:8px 0}small{font-size:13px;color:#566960}header small{color:#daeee6}
.panel,article{background:white;padding:16px 21px;border:1px solid #dbe3db;border-radius:10px;margin:14px auto}
.panel{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap}td,th{text-align:center;border-bottom:1px solid #e4e8e2;padding:9px}td:first-child,th:first-child{text-align:left}
td:last-child{background:#f3f8f6}tfoot{font-weight:bold}.ok,a{color:#08665a}.bad{color:#aa421e}
input,button,select{max-width:100%;font:inherit;color:inherit;padding:7px;border:1px solid #bfccc6;border-radius:6px;background:white}
button,select,label{cursor:pointer}button{padding:7px 12px}button.primary{background:#146759;color:white}input[type=checkbox]{width:17px;height:17px;vertical-align:-3px;accent-color:#146759}
nav,.bar{display:flex;flex-wrap:wrap;align-items:center;gap:10px}nav{padding:10px 0;position:sticky;top:0;background:#f4f5f0;border-bottom:1px solid #ccd9d0}
.grow{flex:1}.tag{font-size:13px;border-radius:5px;padding:3px 8px;background:#ebf1ee}.bad.tag{background:#fff0e6}
.g2{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:11px 0}.g2 div{border-radius:6px;padding:10px 14px;background:#f4f7f5}.g2 div:last-child{background:#f6f4ee}
blockquote{font:18px/1.8 SimSun,serif;margin:12px 0}mark{background:#fae0ab}#msg{color:#a64520}#rows{margin-bottom:40px}
@media(max-width:690px){nav{position:static}.g2{grid-template-columns:1fr}.panel,article{padding:12px}input.grow{flex-basis:100%}}
</style><header><div><small>文字剧本后端　 /　 qwen4-max　 /　 script-v1.3</small><h1>四部白话小说 · 泛化测试</h1>
新作品独立建库，逐项检查发言归属、情绪和实际保存情况</div></header>
<main><section id="overview" class="panel"></section>
<h2>逐项核对</h2>
<p>初标在调用千问前固定，尚未经真人签审。每本书的序号单独计算。点击“载入原文”选择对应的本地 sample.txt，校验通过后会显示上下文。原文不会上传。未单列的部分按旁白处理。</p>
<p>可隐藏模型列进行复核。修改只保留在当前页面，关闭或刷新前请导出。导出包含四部作品的标签和确认状态，不覆盖原始评分。下方筛选和统计始终使用最初答案。</p>
<nav><select id="book" aria-label="作品"></select><select id="mode" aria-label="筛选"><option value="all">全部条目</option><option value="who">发言归属不符</option><option value="emotion">情绪未匹配</option><option value="term">非发言</option><option value="miss">未保存</option><option value="review">首轮标记复核</option><option value="todo">人工待核</option></select>
<label><input type="checkbox" id="blind"> 隐藏模型</label><b id="count"></b><span class="grow"></span>
<button id="load">载入原文</button><input hidden type="file" id="file" accept=".txt">
<button id="save" class="primary">导出复核 JSON</button></nav>
<p id="msg" role="status"></p><div id="rows"></div></main>
<script type="application/json" id="payload">@@DATA@@</script>
<script>
const $=x=>document.getElementById(x),data=JSON.parse($('payload').textContent),books=data.books;
const emo={neutral:'中性',happy:'喜悦',angry:'愤怒',sad:'悲伤',surprised:'惊讶',fearful:'害怕'};
const html=v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const source={},edits={};
const opts=(pairs,v)=>pairs.map(([k,t])=>'<option value="'+html(k)+'" '+(v===k?'selected':'')+'>'+html(t)+'</option>').join('');
const id=(b,r)=>b.code+'-'+r.no;
for(const b of books)for(const r of b.rows)edits[id(b,r)]={speaker:r.speaker,emotion:r.emotion,confirmed:false,note:''};
$('book').innerHTML=opts([['','全部作品'],...books.map(b=>[b.code,b.title])],'');
function results(b,total=false){
 const f=b.first,s=b.saved;
 return '<tr><td>'+(total?'总体':'<a href="'+html(b.url)+'" target="_blank" rel="noreferrer">'+html(b.title)+'</a>')+'</td><td>'+f.n+'</td><td>'+f.correct+'/'+f.n+'</td><td>'+f.emotion+'/'+f.n+'</td><td>'+f.joint+'/'+f.n+'</td><td>'+s.handled+'/'+s.n+'</td><td>'+(total?b.success+'/'+b.books:(b.state==='ready'?'成功':'失败'))+'</td></tr>';
}
$('overview').innerHTML='<table><thead><tr><th>作品</th><th>发言</th><th>首轮身份一致</th><th>首轮情绪一致</th><th>两项均一致</th><th>保存为对白</th><th>整段保存</th></tr></thead><tbody>'+books.map(b=>results(b)).join('')+'</tbody><tfoot>'+results(data.summary,true)+'</tfoot></table><p>首轮结果含未通过后端校验的回答。按事先登记的别名评估人物。情绪以全部参考发言为分母，错误判为旁白的发言也计为未匹配。</p>';
function show(r){
 switch($('mode').value){
 case 'who':return r.type==='dialogue'&&!r.match;
 case 'emotion':return r.ematch===false;
 case 'term':return r.type==='narration';
 case 'miss':return r.post.kind==='missing';
 case 'review':return r.review;
 default:return true;
 }}
function card(b,r){
 const key=id(b,r),v=edits[key],s=source[b.code],hidden=$('blind').checked;
 const context=s?'<blockquote>'+html(s.slice(Math.max(0,r.start-50),r.start))+'<mark>'+html(s.slice(r.start,r.end))+'</mark>'+html(s.slice(r.end,r.end+35))+'</blockquote>':'';
 const reason=r.type==='narration'?(r.detected?'非发言被判成对白':'非发言'):(!r.match?'发言归属不符':!r.ematch?'情绪不符':'两项一致');
 const label=(who,kind,e)=>kind==='missing'?'整节未保存':html(who)+(kind==='dialogue'?' · '+html(emo[e]||e):'');
 return '<article data-key="'+key+'"><div class="bar"><strong>'+html(b.title)+'　#'+String(r.no).padStart(2,'0')+'</strong><small>'+r.form+'　字符区间 ['+r.start+', '+r.end+')</small>'+
 (hidden?'':'<span class="tag '+(!r.match||r.ematch===false?'bad':'ok')+'">'+reason+'</span>'+(r.review?'<span class="tag">模型建议复核</span>':''))+'</div>'+context+
 '<div class="g2"><div><small>独立初标</small>　<b>'+label(r.speaker,r.type,r.emotion)+'</b><br>'+html(r.note)+'</div>'+
 (hidden?'':'<div><small>千问首轮</small>　<b>'+label(r.who,r.kind,r.pred_emo)+'</b><br><small>实际保存</small>　'+label(r.post.who,r.post.kind,r.post.pred_emo)+'</div>')+'</div>'+
 '<div class="bar">人工复核 <input aria-label="说话人" size="9" data-f="speaker" value="'+html(v.speaker)+'"><select data-f="emotion" aria-label="情绪">'+opts(Object.entries(emo),v.emotion)+'</select><input class="grow" data-f="note" aria-label="备注" placeholder="复核意见" value="'+html(v.note)+'"><label><input type="checkbox" data-f="confirmed" '+(v.confirmed?'checked':'')+'> 已确认</label></div></article>';
}
function counter(){$('count').textContent='显示 '+document.querySelectorAll('article').length+' · 已核 '+Object.values(edits).filter(x=>x.confirmed).length+'/'+Object.keys(edits).length}
function render(){
 $('rows').innerHTML=books.filter(b=>!$('book').value||b.code===$('book').value).map(b=>b.rows.filter(r=>show(r)&&($('mode').value!=='todo'||!edits[id(b,r)].confirmed)).map(r=>card(b,r)).join('')).join('')||'无匹配项';
 counter();
}
for(const k of ['book','mode','blind'])$(k).onchange=render;
$('rows').oninput=e=>{const v=edits[e.target.closest('article').dataset.key];v[e.target.dataset.f]=e.target.type==='checkbox'?e.target.checked:e.target.value;counter();};
$('load').onclick=()=>$('file').click();
$('file').onchange=async e=>{
 try{
 const f=e.target.files[0];if(!f)return;
 const s=(await f.text()).replaceAll(String.fromCharCode(13),'').trim();
 const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(s)))).map(b=>b.toString(16).padStart(2,'0')).join('');
 const book=books.find(b=>b.hash===hash);if(!book)throw Error('原文指纹与固定样本不一致。');
 source[book.code]=s;$('book').value=book.code;render();$('msg').textContent='已载入 '+book.title;
 }catch(err){$('msg').textContent=err.message}finally{e.target.value=''}
};
function exportData(){return books.map(b=>({title:b.title,source_sha256:b.hash,labels:b.rows.map(r=>{
 const v=edits[id(b,r)];return {no:r.no,start:r.start,end:r.end,...v,type:v.speaker.trim()==='旁白'?'narration':'dialogue'};
})}))}
$('save').onclick=()=>{
 const a=document.createElement('a');a.download='人工复核记录.json';
 a.href=URL.createObjectURL(new Blob([JSON.stringify(exportData(),null,2)],{type:'application/json'}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
};
render();
</script></html>"""


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',choices=['script-v1.4','script-v1.5'])
    run=parser.parse_args().run
    directory=OUT/run if run else OUT
    data=read(directory/'results.json')
    for book in data['books']:
        book['hash']=read(GOLD/(book['code']+'.json'))['source_sha256']
    payload=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    page=TEMPLATE.replace('script-v1.3',run or 'script-v1.3').replace('@@DATA@@',payload)
    (directory/'四部小说逐项复核.html').write_bytes(page.encode())
