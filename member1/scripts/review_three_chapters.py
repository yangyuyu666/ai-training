"""生成单文件复核表。仅显示位置和判定，无小说正文或联网依赖。"""
from html import escape


MOOD = dict(neutral='平静', happy='开心', sad='悲伤', angry='生气', fearful='害怕', surprised='惊讶')


def render(old, new):
    first = {}
    for response in new['responses']:
        for item in response['items']:
            first.setdefault(item['start'], item)
    rows = []
    issues = 0
    for a, b in zip(old['labels'], new['labels'], strict=True):
        assert (a['start'], a['end']) == (b['start'], b['end'])
        expected = b.get('expected_emotion')
        answer = first.get(b['start'], {})
        disagree = bool(expected and not answer.get('emotion_correct'))
        issue = not b['correct'] or disagree
        issues += int(issue)
        def cell(value, bad=False):
            return '<td class="{}">{}</td>'.format('bad' if bad else '', escape(value))
        old_name = '、'.join(a['names']) or '未保存'
        name = '、'.join(b['names']) or '未保存'
        cols = [cell(f"{b['chapter']} · {b['no']:02d}"),cell(f"{b['start']}–{b['end']}"),
                cell(b['kind']),cell(b['role']),cell(old_name,not a['correct']),cell(name,not b['correct']),
                cell(MOOD.get(expected,'—')),cell(MOOD.get(answer.get('emotion'),'—'),disagree),
                cell('待复核' if b['review'] else '—')]
        rows.append(f"""<tr data-ch="{b['chapter']}" data-issue="{int(issue)}" data-review="{int(b['review'])}">{''.join(cols)}</tr>""")
    before, after = old['summary'], new['summary']
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>连续三章 · 逐项复核</title>
<style>
*{{box-sizing:border-box}}body{{font:15px/1.6 "Microsoft YaHei",sans-serif;background:#f1f4f1;color:#172e2a;margin:0}}
main{{max-width:1160px;margin:auto;padding:28px 18px}}header{{background:#143f39;color:white;padding:26px;border-radius:16px}}
h1{{margin:8px 0 16px;font:700 clamp(23px,4vw,34px) SimSun,serif}}header span{{display:inline-block;margin-right:34px;color:#cdede3}}
b{{display:block;font-size:23px;color:white}}section{{background:white;border-radius:12px;overflow:auto;max-height:65vh}}
table{{width:100%;border-collapse:collapse;white-space:nowrap;font-size:14px}}th,td{{padding:10px 12px;text-align:left;border-bottom:1px solid #e3e9e6}}
th{{background:#d7e7df;position:sticky;top:0}}tr:hover{{background:#f0f7f4}}.bad{{color:#963d18;background:#fff0db;font-weight:bold}}
nav{{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:18px 0}}select{{padding:8px;border:1px solid #9cb8ac;border-radius:7px;font:inherit}}p{{color:#425b52}}small{{color:#c8e8df}}
@media print{{section{{max-height:none;overflow:visible}}nav{{display:none}}td,th{{padding:4px;font-size:11px}}}}
</style><main>
<header><small>文字后端 A　／　qwen4-max　／　v1.5 → v1.6</small>
<h1>《微微一笑很倾城》连续三章复核</h1>
<span>保存且发言人正确<b>{before['correct']} → {after['correct']} / {after['speeches']}</b></span>
<span>新版首次主情绪一致<b>{after['first_emotion']} / {after['speeches']}</b></span>
<span>新版跨章 ID 一致<b>{after['cross']} / {after['cross_count']}</b></span></header>
<nav><select id="ch" aria-label="选择章节"><option value="">全部章节</option><option value="1">第一章</option><option value="2">第二章</option><option value="3">第三章</option></select>
<select id="mode" aria-label="选择范围"><option value="">全部标注</option><option value="issue">新版与初标不一致（{issues}）</option><option value="review">新版标记待复核</option></select><output id="count"></output></nav>
<section><table><thead><tr><th>章 · 序号</th><th>原文位置</th><th>类型</th><th>初标身份</th><th>旧版保存</th><th>新版保存</th><th>初标情绪</th><th>新版首次</th><th>新版标记</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></section>
<p>按原文位置对齐。下标从 0 开始，右端不计入。橙色标出未保存或与初标不一致的项。系统待复核标记由模型和后端规则产生，与初标差异分开统计。只列选定的发言和非发言，省略普通旁白。情绪由 Codex 初标，仍需人工复核。</p></main>
<script>
const ch=document.querySelector('#ch'), mode=document.querySelector('#mode');
function filterRows(){{
let n=0;
for(const tr of document.querySelectorAll('tbody tr')){{
tr.hidden=!!((ch.value && tr.dataset.ch!==ch.value)||(mode.value && tr.dataset[mode.value]!=='1'));
if(!tr.hidden)n++;
}}
document.querySelector('#count').textContent='显示 '+n+' 项';
}}
ch.onchange=mode.onchange=filterRows;
filterRows();
</script></html>"""
