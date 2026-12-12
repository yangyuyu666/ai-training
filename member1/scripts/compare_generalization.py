"""离线核对三轮原始数据，输出验收指标和逐项前后对照，无模型请求。"""
from html import escape
from pathlib import Path
from scripts.score_generalization import EMO, GOLD, OUT, SOURCE, overview, read, score_book, write

RUNS = (None, 'script-v1.4', 'script-v1.5')
TARGET = OUT / 'script-v1.5'


def checks(data):
    s=data['summary']
    ok=[b for b in data['books'] if b['state']=='ready']
    complete=sum(b['saved_metrics']['text_coverage']==1 and not any(
        b['saved_metrics'][k] for k in ['raw_text_mismatches','duplicate_characters','out_of_bounds_segments'])
        for b in ok)
    criteria=[
        ('首轮人物归属',s['first']['correct'],s['first']['n'],90,95),
        ('首轮主情绪',s['first']['emotion'],s['first']['n'],80,90),
        ('章节成功保存',s['success'],s['books'],95,100),
        ('成功剧本原文完整',complete,len(ok),100,100),
        ('保存且人物正确',s['saved']['correct'],s['saved']['n'],90,95),
    ]
    return [dict(name=name,n=n,total=d,minimum=low,excellent=high,
                 result='优秀' if d and n*100>=high*d else '合格' if d and n*100>=low*d else '未达标')
            for name,n,d,low,high in criteria]


def compare():
    locks=read(GOLD/'manifest.json')
    rounds=[]
    for run in RUNS:
        books=[]
        for k,lock in locks.items():
            original=read(SOURCE/k/'run.json')
            d=SOURCE/run/k if run else SOURCE/k
            settings=read(d/'run.json')
            if original | {'prompt':settings['prompt']} != settings:
                raise ValueError('测试输入或服务配置发生变化')
            b=score_book(k,lock,run)
            if b['state']=='ready':
                p=read(d/'prediction.json')
                if any(s['annotation_source']!='llm' or s['version']!=1 for s in p['segments']):
                    raise ValueError('存在人工修改过的片段')
                if p['chapter']['analysis_meta']['prompt_version']!=settings['prompt']:
                    raise ValueError('提示词版本与结果不符')
            books.append(b)
        data=dict(summary=overview(books),books=books)
        path=OUT/run if run else OUT
        if data!=read(path/'results.json'):
            raise ValueError(f'快照与离线复算不符，请检查 {path}')
        rounds.append(data)
    return rounds


def fmt(n,d):
    return f'{n}/{d}（{n/d:.1%}）' if d else '—'


def label(row):
    if row['kind']=='missing':
        return '缺失'
    return escape(row['who'])+(' · '+EMO.get(row['pred_emo'],'其他') if row['kind']=='dialogue' else '')


def render(rounds):
    criteria=[checks(x) for x in rounds]
    rows=[]
    for a,b,c in zip(*criteria):
        rows.append(f'<tr><th>{a["name"]}</th><td>≥ {a["minimum"]}%</td>'+
                    ''.join('<td>'+fmt(r['n'],r['total'])+'</td>' for r in (a,b,c))+
                    f'<td><b>{c["result"]}</b></td></tr>')
    for what,get in [
        ('两项一致且已保存',lambda s:fmt(s['saved']['joint'],s['saved']['n'])),
        ('原文总覆盖',lambda s:fmt(s['saved_chars'],s['chars'])),
        ('实际请求次数',lambda s:s['requests']),
        ('用量（tokens）',lambda s:f'{s["tokens"]:,}'),
    ]:
        rows.append(f'<tr><th>{what}</th><td>—</td>'+''.join(f'<td>{get(v["summary"])}</td>' for v in rounds)+'<td>—</td></tr>')
    cards=[]
    for books in zip(*(x['books'] for x in rounds)):
        title=escape(books[0]['title'])
        for rr in zip(*(book['rows'] for book in books)):
            a,b,c=rr
            if len({(r['no'],r['start'],r['end'],r['speaker'],r['emotion']) for r in rr})!=1:
                raise ValueError('参考答案不一致')
            marks=[]
            if a['post']['kind']=='missing' and c['post']['kind']!='missing':
                marks.append('恢复保存')
            if c['post']['review']:
                marks.append('待复核')
            if c['type']=='narration':
                marks.append('非发言')
            else:
                if not c['post']['match']:
                    marks.append('归属不符')
                if not c['post']['ematch']:
                    marks.append('情绪分歧')
                if c['ematch'] and not a['ematch']:
                    marks.append('情绪改善')
                if not c['ematch'] and a['ematch']:
                    marks.append('新增分歧')
            gold=escape(c['speaker'])+(' · '+EMO[c['emotion']] if c['type']=='dialogue' else '')
            panels=''.join(f'<div><small>版本 1.{i}　首轮</small><br>{label(r)}<br><small>保存</small>　{label(r["post"])}</div>'
                           for i,r in enumerate(rr,3))
            cards.append(f'''<article data-title="{title}" data-mark="{' '.join(marks)}">
            <b>{title}　#{c["no"]:02}</b>　<small>原文 [{c["start"]}, {c["end"]})</small>　
            {''.join('<span>'+m+'</span>' for m in marks)}
            <p>初标　<b>{gold}</b>　{escape(c["note"])}</p><section>{panels}</section></article>''')
    return (HTML.replace('@@SCORES@@',''.join(rows)).replace('@@ARTICLES@@',''.join(cards))
            .replace('@@BOOKS@@',''.join('<option>'+escape(b['title'])+'</option>' for b in rounds[0]['books'])))


HTML="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>四部小说 · 优化前后对照</title><style>
*{box-sizing:border-box}body{margin:0;background:#f6f5ef;color:#183c37;font:15px/1.75 system-ui,"Microsoft YaHei",sans-serif}
main,header div{width:min(1150px,94%);margin:auto}header{padding:30px 0;background:#123b37;border-bottom:4px solid #ca9951;color:white}
h1{font:700 clamp(24px,4vw,36px)/1.5 SimSun,serif;margin:7px 0}article,.panel{background:white;border:1px solid #dbe4de;border-radius:10px;margin:16px 0;padding:16px 20px}
.panel{overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap}td,th{padding:7px 12px;border-bottom:1px solid #e3e9e4;text-align:center}th:first-child{text-align:left}td:nth-child(5),section div:last-child{background:#e7f5ef}
nav{position:sticky;top:0;padding:12px 0;background:#f6f5ef;display:flex;gap:8px;flex-wrap:wrap;align-items:center}
select{padding:7px;border-radius:5px;border:1px solid #bdccc6;font:inherit;background:white}
small{font-size:14px;color:#5c726e}span{color:#90401b;background:#fff0da;padding:3px 7px;margin-right:5px;font-size:13px;border-radius:6px}
section{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}section div{background:#f6f7f6;padding:10px 13px;border-radius:5px}
p{margin:10px 0}a{color:#155848}@media(max-width:720px){section{grid-template-columns:1fr}nav{position:static}}@media print{nav{display:none}article{break-inside:avoid}}
</style><header><div>AI 多角色有声小说平台　 /　 文字后端　 /　 qwen4-max
<h1>四部小说 · 优化与验收对照</h1>4 篇节选　·　5,037 个字符　·　85 段发言　·　10 处特殊非发言</div></header><main>
<div class="panel"><table><thead><tr><th>指标</th><th>建议合格线</th><th>原版 1.3</th><th>中间版 1.4</th><th>最终版 1.5</th><th>最终判定</th></tr></thead>
<tbody>@@SCORES@@</tbody></table>
<p>首轮只用每篇第一次返回，缺失项保留在分母中。保存结果取后端完成重试后实际写入的剧本。原文完整按已成功保存的篇数统计，总覆盖以全部字符为分母。</p>
<small>参考答案为首次测试前独立初标，尚未经真人签审。建议合格线用于组内自查。本次是同一批作品的回归测试，未覆盖长篇跨章记忆、人工修改及团队联调。</small></div>
<h2>逐项追踪</h2>情绪变化比较原版与最终版的首轮回答。待复核和归属不符按最终保存结果筛选。可在<a href="四部小说逐项复核.html">复核页</a>加载本地原文核对。
<nav><select id="book" aria-label="作品"><option value="">四部作品</option>@@BOOKS@@</select>
<select id="tag" aria-label="筛选"><option value="">全部项目</option><option>恢复保存</option><option>情绪分歧</option><option>情绪改善</option><option>新增分歧</option><option>待复核</option><option>归属不符</option><option>非发言</option></select><b id="total">95 项</b></nav>
@@ARTICLES@@</main><script>
const el=id=>document.getElementById(id),cards=document.querySelectorAll('article');
function filter(){let n=0;const b=el('book').value,t=el('tag').value;for(const c of cards){
 c.hidden=Boolean((b&&b!==c.dataset.title)||(t&&!c.dataset.mark.split(' ').includes(t)));if(!c.hidden)n++;
}el('total').textContent=n+' 项'}
for(const k of ['book','tag'])el(k).onchange=filter;
filter();
</script></html>"""

if __name__=='__main__':
    runs=compare()
    output=[dict(prompt=d['books'][0]['prompt'],summary=d['summary'],criteria=checks(d)) for d in runs]
    write(TARGET/'acceptance.json',output)
    (TARGET/'优化前后对照.html').write_bytes(render(runs).encode())
    for r in output:
        print(r['prompt'],[(x['name'],x['n'],x['total'],x['result']) for x in r['criteria']])
