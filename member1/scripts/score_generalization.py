"""离线评分。对首次返回与真实落库使用相同的固定答案。只导出标签与位置。"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from scripts.evaluate import alias_index, evaluate
from scripts.score_xiyou import decode_responses, read, write

SOURCE = Path('data/generalization')
GOLD = Path('samples/generalization')
OUT = Path('reports/generalization')
EMO = dict(neutral='中性', happy='喜悦', fearful='害怕', sad='悲伤', surprised='惊讶', angry='愤怒')


def aggregate(rows):
    speech = [r for r in rows if r['type']=='dialogue']
    other = [r for r in rows if r['type']=='narration']
    tagged = [r for r in speech if r['detected']]
    automatic = [r for r in tagged if not r['review'] and r['who'] not in ('未知','未定义','旁白','')]
    return dict(n=len(speech), handled=len(tagged), correct=sum(r['match'] for r in speech),
                literal=sum(r['speaker']==r['who'] and r['detected'] for r in speech),
                emotion=sum(r['ematch'] for r in speech),
                joint=sum(r['match'] and r['ematch'] for r in speech),
                unknown=sum(r['who'] in ('未知','未定义') for r in speech),
                automatic=len(automatic), auto_correct=sum(r['match'] for r in automatic),
                review=sum(r['review'] for r in rows), terms=len(other),
                false_dialogue=sum(r['detected'] for r in other),
                missed=sum(r['kind']=='narration' for r in speech),
                term_correct=sum(r['kind']=='narration' for r in other),
                absent=sum(r['kind']=='missing' for r in speech),
                baseline_neutral=sum(r['emotion']=='neutral' for r in speech),
                non_neutral_correct=sum(r['emotion']!='neutral' and r['ematch'] for r in speech))


def align(gold, pred):
    aliases = alias_index(gold)
    names = {c['id']:c['name'] for c in pred.get('characters',[])}
    rows=[]
    for g in gold['segments']:
        if 'no' not in g:
            continue
        hits = [s for s in pred['segments'] if s['start'] < g['end'] and s['end'] > g['start']]
        if hits:
            assert hits[0]['start']<=g['start'] and hits[-1]['end']>=g['end']
            assert all(x['end']==y['start'] for x,y in zip(hits,hits[1:]))
        def unique(v):
            return '/'.join(dict.fromkeys(v))
        who = unique(names.get(s.get('character_id'),s.get('speaker','未定义')) for s in hits)
        emo = unique(s['emotion'] for s in hits)
        kind = unique(s['type'] for s in hits) or 'missing'
        same = g['type']==kind and all(aliases.get(x,x)==g['speaker'] for x in who.split('/'))
        rows.append({k:v for k,v in g.items() if k!='raw_text'} | dict(
            who=who, pred_emo=emo, kind=kind, match=same, detected=kind=='dialogue',
            ematch=kind=='dialogue' and emo==g['emotion'] if g['type']=='dialogue' else None,
            review=any(s['needs_review'] for s in hits)))
    metrics = evaluate(gold,pred)
    total = aggregate(rows)
    assert metrics['speaker_correct']==total['correct']
    assert metrics['delivered_dialogue_count']==total['handled']
    assert metrics['emotion_accuracy']==round(total['emotion']/total['n'],6)
    return rows, metrics


def score_book(k,lock,run=None):
    base=SOURCE/k
    d=SOURCE/run/k if run else base
    for key,f in [('gold',base/'gold.json'), ('source',base/'sample.txt'), ('labels',GOLD/(k+'.json'))]:
        if hashlib.sha256(f.read_bytes()).hexdigest()!=lock[key]:
            raise ValueError('与跑测前固定的文件指纹不一致')
    meta = read(d/'run.json')
    assert meta['fingerprints']==lock
    golden=read(base/'gold.json')
    stored=read(d/'prediction.json')
    trace=read(d/'trace.json')
    assert stored['source_text']==golden['source_text']==(base/'sample.txt').read_bytes().decode()
    assert meta['prompt']==(run or 'script-v1.3')
    assert all(e.get('model')==meta['model'] for e in trace if e.get('content'))
    assert trace[0].get('content') and trace[0].get('finish')=='stop'
    first=decode_responses(stored['source_text'],trace,stored['characters'],classify_quotes=True,
                           extended=meta['prompt']!='script-v1.3',allow_missing=True)
    raw,rm=align(golden,first)
    saved,sm=align(golden,stored)
    for r,s in zip(raw,saved):
        r['post']={key:s[key] for key in ('who','pred_emo','kind','match','ematch','review')}
    tally=Counter()
    for e in trace:
        tally.update({key:e.get('usage',{}).get(key,0) for key in ('prompt_tokens','completion_tokens','total_tokens')})
    state=stored['chapter']['status']
    if state=='ready':
        assert ''.join(x['raw_text'] for x in stored['segments'])==golden['source_text']
    return {key:golden[key] for key in ('title','author','code','url','genre','part','length')} | dict(
        model=meta['model'],prompt=meta['prompt'],state=state,http=stored['http_status'],attempts=len(trace),
        seconds=round(sum(e['seconds'] for e in trace),3),usage=dict(tally),
        failures=[e['validation_error'] for e in trace if e.get('validation_error')],
        first=aggregate(raw),saved=aggregate(saved),raw_metrics=rm,saved_metrics=sm,
        rows=raw,changes=[dict(id=u['unit_id'],start=u['start'],end=u['end'],from_type=u['program_type'],to_type=u['type'])
                           for u in first['segments'] if u['program_type']!=u['type']])


def overview(books):
    return dict(books=len(books),success=sum(b['state']=='ready' for b in books),
                requests=sum(b['attempts'] for b in books),tokens=sum(b['usage']['total_tokens'] for b in books),
                seconds=round(sum(b['seconds'] for b in books),3),
                chars=sum(b['length'] for b in books),saved_chars=sum(b['length'] for b in books if b['state']=='ready'),
                **{k:{field:sum(b[k][field] for b in books) for field in books[0][k]} for k in ['first','saved']})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', choices=['script-v1.4','script-v1.5'], help='默认重算原版 1.3')
    run=parser.parse_args().run
    books=[score_book(k,lock,run) for k,lock in read(GOLD/'manifest.json').items()]
    out=OUT/run if run else OUT
    out.mkdir(exist_ok=True,parents=True)
    total=overview(books)
    for b in books:
        print(b['code'],b['state'],b['first'],b['saved']['correct'])
    print(total)
    write(out/'results.json',dict(summary=total,books=books))
    lines=['# 四部白话小说 · 逐项参考答案','',
           'Codex 根据原文在调用千问前独立初标，尚待真人复核。每个位置从零起算，含起点不含终点。原文按段去除排版缩进和空行，段间保留一个 LF。未单列的文字按旁白处理。人物通信包含游戏消息与单列短信。','',
           '旁白行只评是否被误认成发言，情绪不参与评分。情绪按六类选择主项，讥讽、玩笑、惋惜与无奈可有不同读法。按作品顺序从公开原文核对编号，或将本地样本文本载入复核页。']
    for b in books:
        lines+=['',f"## {b['author']}《{b['title']}》",'',f"[{b['part']}]({b['url']})　·　{b['length']} 字符　·　{b['first']['n']} 段发言",'',
                '| 编号 | 位置 | 归属 | 主情绪 | 依据 |','|---:|---|---|---|---|']
        for r in b['rows']:
            emo=EMO[r['emotion']] if r['type']=='dialogue' else '—'
            lines.append(f"| {r['no']:02} | {r['start']}–{r['end']} | {r['speaker']} | {emo} | {r['note']} |")
    (out/'逐项参考答案.md').write_bytes(('\n'.join(lines)+'\n').encode())


if __name__=='__main__':
    main()
