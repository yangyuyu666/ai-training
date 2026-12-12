"""用三轮本地快照生成逐句对照页及可复算指标。禁止在这里发起模型请求。"""
import hashlib
import json
from html import escape
from pathlib import Path

from scripts.evaluate import evaluate
from scripts.score_xiyou import read, write

ROOT = Path('reports/xiyouji')
SAMPLE = Path('samples/xiyouji')
RUNS = ('baseline', 'optimized', 'identity_v13')
EMO = dict(neutral='中性', happy='喜悦', fearful='害怕', surprised='惊讶', sad='悲伤', angry='愤怒')
CHANGE = {(False, True): '转为一致', (True, False): '新增分歧',
          (False, False): '持续分歧', (True, True): '保持一致', (None, None): '引号术语'}


def load_run(name, gold, original):
    path = ROOT / name
    manifest = read(path / 'manifest.json')
    if {k: v for k, v in manifest.items() if k != 'prompt'} != {k: v for k, v in original.items() if k != 'prompt'}:
        raise ValueError('样本、模型或运行配置不一致')
    stored = read(path / 'prediction.json')
    first = read(path / 'first_response.json')
    metrics = read(path / 'metrics.json')
    table = read(path / 'comparison.json')
    trace = read(path / 'trace.json')
    if any(e.get('model') != manifest['model'] for e in trace if e.get('content')):
        raise ValueError('模型标识不一致')
    usage = sum(e.get('usage', {}).get('total_tokens', 0) for e in trace)
    if metrics['requests'] != len(trace) or usage != metrics['usage']['total_tokens']:
        raise ValueError('调用次数或用量不一致')
    delivered = evaluate(gold, stored)
    response = evaluate(gold, first)
    actual = {(s['start'], s['end']): s for s in stored['segments']}
    returned = {(s['start'], s['end']): s for s in first['segments']}
    refs = [x for x in gold['segments'] if x.get('quote_id')]
    if len(table) != len(refs):
        raise ValueError('引语数与参考答案不一致')
    for ref, row in zip(refs, table):
        span = ref['start'], ref['end']
        if (ref['raw_text'] != row['quote'] or ref['quote_id'] != row['number']
                or ref['emotion'] != row['emotion'] or ref['speaker'] != row['speaker']
                or row['predicted_emotion'] != returned[span]['emotion']
                or row['predicted_speaker'] != returned[span]['speaker']
                or (span in actual) != row['saved']):
            raise ValueError('逐句记录与快照不一致')
        row['stored_type'] = actual[span]['type'] if span in actual else None
        row['stored_review'] = actual[span]['needs_review'] if span in actual else None
    detail = metrics['first_response_detail']
    return dict(version=manifest['prompt'], requests=len(trace), tokens=usage, seconds=metrics['http_seconds'],
                ready=sum(s['status']=='ready' for s in stored['chapters']),
                literal=response['literal_speaker_correct'], correct=response['speaker_correct'],
                emotion=detail['emotion_agreement'][0], explicit=detail['explicit_emotion'][0],
                conflicts=detail['type_conflict'], chapters=metrics['sections'], delivery=delivered), table


def compare():
    original = read(ROOT / RUNS[0] / 'manifest.json')
    for file, key in [('gold.json', 'gold_sha256'), ('三打白骨精.txt', 'sample_sha256')]:
        if hashlib.sha256((SAMPLE / file).read_bytes()).hexdigest() != original[key]:
            raise ValueError('样本已改变，停止对照')
    gold = read(SAMPLE / 'gold.json')
    stats, tables = zip(*(load_run(name, gold, original) for name in RUNS))
    transitions = {k: [] for k in CHANGE.values()}
    groups = list(zip(*tables))
    for before, _, final in groups:
        transitions[CHANGE[before['emotion_match'], final['emotion_match']]].append(before['number'])
    return {'runs': dict(zip(RUNS, stats)), 'emotion_changes': transitions,
            'retest_tokens': sum(s['tokens'] for s in stats[1:])}, groups


def table_rows(runs):
    columns = [
        ('成功保存章节', lambda m: f'{m["ready"]} / 5'),
        ('保存发言', lambda m: f'{m["delivery"]["delivered_dialogue_count"]} / 76'),
        ('原文覆盖', lambda m: f'{m["delivery"]["text_coverage"]:.1%}'),
        ('姓名逐字一致', lambda m: f'{m["literal"]} / 76'),
        ('身份一致 · 归一别名', lambda m: f'{m["correct"]} / 76'),
        ('保存且身份一致', lambda m: f'{m["delivery"]["speaker_correct"]} / 76'),
        ('已保存且无需复核的发言', lambda m: f'{m["delivery"]["automatic_count"]} / 76'),
        ('主情绪一致', lambda m: f'{m["emotion"]} / 76'),
        ('明确情绪一致', lambda m: f'{m["explicit"]} / 13'),
        ('API 请求次数', lambda m: str(m['requests'])),
        ('总 token 数', lambda m: f'{m["tokens"]:,}'),
        ('请求耗时合计', lambda m: f'{m["seconds"]:.1f} 秒'),
    ]
    return ''.join('<tr><th>'+label+'</th>'+''.join('<td>'+getter(r)+'</td>' for r in runs)+'</tr>'
                   for label, getter in columns)


def card(group):
    a, b, c = group
    change = CHANGE[a['emotion_match'], c['emotion_match']]
    flags = [change]
    if c['emotion_match'] is False:
        flags.append('全部分歧')
    if c['stored_review']:
        flags.append('待复核')
    if not a['saved'] and c['saved']:
        flags.append('恢复保存')
    if not b['match']:
        flags.append('化身拆分')
    color = 'bad' if c['emotion_match'] is False else ('ok' if change == '转为一致' else '')
    panels = ''
    for r, label in zip(group, ['原版 · 1.1', '中间版 · 1.2', '最终版 · 1.3']):
        stamp = ('未保存' if not r['saved'] else ('已保存 · 待复核' if r['stored_review'] else '已保存'))
        panels += (f'<div><small>{label}　{stamp}</small>'
                   f'<b>{escape(r["predicted_speaker"])} · {EMO[r["predicted_emotion"]]}</b>'
                   f'<span>{escape(r["instruction"])}</span></div>')
    reason = (f'<p class="review">最终版复核提示　{escape(c["reason"])}</p>' if c['stored_review'] else '')
    return f'''<article data-section="{a["section"]}" data-kind="{" ".join(flags)}">
    <div class="line"><strong>#{a["number"]:02}　 第 {a["section"]} 节</strong>
    <span class="tag {color}">{change}</span><small>初标依据 · {a["evidence"]}</small></div>
    <p class="context">…{escape(a["context"])}</p><div class="quote">{escape(a["quote"])}</div>
    <p class="gold">初标　<b>{escape(a["speaker"])} · {EMO[a["emotion"]]}</b>　{escape(a["note"])}</p>
    <div class="panels">{panels}</div>{reason}</article>'''


def render(summary, groups):
    runs = list(summary['runs'].values())
    a, _, c = runs
    before, after = a['emotion']/76, c['emotion']/76
    changes = summary['emotion_changes']
    saved = [s['delivery']['delivered_dialogue_count'] for s in (a, c)]
    recovered = sum(not x['saved'] and y['saved'] and y['emotion_match'] is not None for x, _, y in groups)
    split = c['delivery']['speaker_id_conflicts']
    return (PAGE.replace('@@RESULT@@', f'{before:.1%} → {after:.1%}')
            .replace('@@SAVED@@', f'{saved[0]} → {saved[1]}').replace('@@RESTORED@@', str(recovered))
            .replace('@@RIGHT@@', str(c['correct'])).replace('@@SPLIT@@', str(len(split)))
            .replace('@@UP@@', str(len(changes['转为一致']))).replace('@@DOWN@@', str(len(changes['新增分歧'])))
            .replace('@@STILL@@', str(len(changes['持续分歧'])))
            .replace('@@DELTA@@', f'{100*(after-before):+.1f}').replace('@@TOTAL@@', f'{summary["retest_tokens"]:,}')
            .replace('@@ROWS@@', table_rows(runs)).replace('@@CARDS@@', '\n'.join(map(card, groups))))


PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>三打白骨精 · 千问优化对比</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f5f4ee;color:#182f31;font:15px/1.75 "Microsoft YaHei",system-ui,sans-serif}
header{background:#113a3b;color:#fff;padding:36px 0;border-bottom:4px solid #c6995c}
main,header>div{width:min(1080px,92%);margin:auto}
header small{color:#daecdf}h1,h2,.quote{font-family:STSong,SimSun,serif}h1{font-size:clamp(26px,4vw,40px);line-height:1.35;margin:10px 0}
h2{font-size:24px;margin:26px 0 10px}p{margin:7px 0}.overview,.panels{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.overview{margin:22px 0 16px}.overview>div,article,details{background:white;padding:18px 22px;border:1px solid #d9e2db;border-radius:10px}
.overview b{display:block;font-size:clamp(20px,2.8vw,28px);color:#086356}small,.context,.panels span{color:#53676a;font-size:14px}
summary{cursor:pointer;font-weight:700;color:#155e54}table{border-collapse:collapse;width:100%;margin:12px 0}th,td{text-align:right;border-bottom:1px solid #e4e6e0;padding:7px}
th:first-child{text-align:left}td:last-child{background:#f0f8f4;color:#075e54;font-weight:700}
nav,.line{display:flex;align-items:center;gap:9px;flex-wrap:wrap}nav{position:sticky;top:0;background:#f5f4ee;padding:12px 0;border-bottom:1px solid #d0dad5}
select,input{font:inherit;padding:7px 10px;border:1px solid #bdceca;border-radius:6px;color:inherit;background:white}select{cursor:pointer}input{min-width:120px;flex:1}
article{margin:13px 0}.tag{font-size:13px;padding:2px 9px;background:#eaece9;border-radius:5px}.bad{background:#fceae0;color:#973819}.ok{background:#d4f1e7;color:#045949}
.quote{font-size:19px;line-height:1.8}.gold{margin:14px 0}.panels>div{background:#f5f6f4;padding:12px 14px;border-radius:7px}.panels>div:last-child{background:#edf6f3}
.panels b{display:block;margin:3px 0}.review{color:#835326;font-size:14px;overflow-wrap:anywhere}
footer{padding:16px 0 50px;color:#53676a}#count{font-weight:700}a{color:#086356}
@media(max-width:730px){.overview,.panels{grid-template-columns:1fr}.overview>div,article,details{padding:12px}.overview{gap:6px}table{font-size:13px}td,th{padding:5px}nav{position:static}input{width:100%}}
@media print{nav{display:none}article{break-inside:avoid}header{background:white;color:black}}
</style></head>
<body><header><div><small>小说处理与剧本后端　 /　 qwen4-max　 /　同一样本三轮实测</small>
<h1>三打白骨精 · 优化前后对照</h1>5 节　·　5,416 字符　·　76 段发言　·　1 处引号术语</div></header>
<main><div class="overview"><div>后端成功保存<b>@@SAVED@@ 段</b>共恢复 @@RESTORED@@ 段发言</div>
<div>主情绪与初标一致<b>@@RESULT@@</b>@@DELTA@@ 个百分点</div>
<div>最终版说话人匹配<b>@@RIGHT@@ / 76</b>对应多个 ID 的参考人物有 @@SPLIT@@ 位</div></div>
<details open><summary>三轮指标与统计口径</summary>
<table><thead><tr><th>指标</th><th>原版 1.1</th><th>中间版 1.2</th><th>最终版 1.3</th></tr></thead><tbody>@@ROWS@@</tbody></table>
<p>身份、姓名和情绪比较每节第一次返回，包含原版未能保存的第二节。保存类指标读取各轮实际数据库导出。角色身份评分使用测试前固定的作品内别名，姓名逐字一致要求名称完全相同。中间版使用了别称，还把同一人物的化身拆成了两条记录。</p>
<p>原始参考答案为 Codex 在首次测试前独立初标，未经真人复核。三轮用同一文本、同一参考答案、同一模型。两次复测共用 @@TOTAL@@ 个 token。结果仅说明这份回归样本的表现。</p></details>
<h2>逐句对照</h2><p>情绪有 @@UP@@ 段转为一致，@@DOWN@@ 段新增分歧，@@STILL@@ 段持续分歧。下方按原版和最终版的变化筛选，术语不计入发言评分。</p>
<nav><select id="filter" aria-label="变化类型"><option value="">全部引语</option><option>全部分歧</option><option>新增分歧</option><option>持续分歧</option><option>转为一致</option><option>保持一致</option><option>恢复保存</option><option>化身拆分</option><option>引号术语</option><option>待复核</option></select>
<select id="part" aria-label="分节"><option value="">全部章节</option><option value="1">第一节</option><option value="2">第二节</option><option value="3">第三节</option><option value="4">第四节</option><option value="5">第五节</option></select>
<input type="search" id="search" placeholder="搜索原文、人物或语气" aria-label="搜索"><span id="count" aria-live="polite">77 项</span></nav>
<section>@@CARDS@@</section>
<footer>逐句卡片展示模型首轮回答。保存状态与复核标记来自后端。可在原始<a href="逐句复核.html">复核页</a>隐藏模型列并导出修订版参考答案。</footer>
</main>
<script>
const id=k=>document.getElementById(k),cards=[...document.querySelectorAll('article')];
function refresh(){
 const f=id('filter').value,p=id('part').value,t=id('search').value.trim();let n=0;
 for(const a of cards){
  a.hidden=!!((f&&!a.dataset.kind.split(' ').includes(f))||(p&&p!==a.dataset.section)||(t&&!a.textContent.includes(t)));
  if(!a.hidden)n++;
 }
 id('count').textContent=n+' 项';
}
for(const k of ['filter','part','search'])id(k).addEventListener('input',refresh);
</script></body></html>"""


if __name__ == '__main__':
    summary, groups = compare()
    write(ROOT / 'comparison_summary.json', summary)
    (ROOT / '优化前后逐句对照.html').write_bytes(render(summary, groups).encode())
    print(json.dumps(summary['emotion_changes'], ensure_ascii=False))
