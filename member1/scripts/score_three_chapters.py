"""对同一测试项目的三章快照做离线评分。只输出位置、身份和统计结果。"""
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from scripts.score_xiyou import read,write
from app.text import split_units

BASE=Path('data/three_chapters')
OUT=Path('reports/three_chapters')
EMOTIONS=Path('samples/three_chapters/emotions.json')


def response_checks(source, section, calls, requests, marks, index, chat):
    """按模型的片段编号核对响应。不混入未通过校验的结果作为存库成绩。"""
    units=split_units(source[section['start']:section['end']], section['start'], chat=chat)
    results=[]
    batch=calls[0]
    for event in requests:
        try:
            answer=json.loads(event.get('content') or '{}')
            by_id={x['unit_id']:x for x in answer['annotations']}
        except (ValueError,KeyError,TypeError):
            answer,by_id={},{}
        if by_id:
            batch=next((c for c in calls if c['first']<=min(by_id)<=c['last']),batch)
        names={c['key']:c['name'] for c in batch['known']}
        names.update({c['key']:c['name'] for c in answer.get('characters',[])})
        names.update(narrator='旁白',unknown='未知')
        matches=[]
        for r in marks:
            if r['role']=='旁白':
                continue
            hits=[u for u in units if u.start<r['end'] and u.end>r['start']]
            if not hits or not all(batch['first']<=u.unit_id<=batch['last'] for u in hits):
                continue
            keys={by_id.get(u.unit_id,{}).get('character_key','') for u in hits}
            key=next(iter(keys)) if len(keys)==1 else ''
            name=names.get(key,'未定义')
            emotions={by_id.get(u.unit_id,{}).get('emotion') for u in hits}
            emotion=next(iter(emotions)) if len(emotions)==1 else None
            matches.append(dict(start=r['start'],role=r['role'],name=name,kind=r['kind'],
                                correct=index.get(name,name)==r['role'],key=key,emotion=emotion,
                                expected_emotion=r['expected_emotion'],
                                emotion_correct=emotion==r['expected_emotion'] and key not in ('','narrator')))
        results.append(dict(chapter=section['ordinal'],batch=batch['first'],error=event.get('validation_error'),
                            total=len(matches),correct=sum(x['correct'] for x in matches),items=matches))
    return results


def audit(base=BASE):
    book=(BASE/'book.txt').read_bytes()
    ref=read(BASE/'reference.json')
    run=read(base/'run.json')
    if sha256(book).hexdigest()!=run['source'] or sha256((BASE/'reference.json').read_bytes()).hexdigest()!=run['reference']:
        raise ValueError('输入或标注指纹不一致')
    emotions=read(EMOTIONS)
    assert emotions['reference_sha256']==run['reference']
    if 'emotions' in run:
        assert sha256(EMOTIONS.read_bytes()).hexdigest()==run['emotions']
    source=book.decode()
    events=read(base/'trace.json')
    prompts=read(base/'context.json')
    index={v:k for k,aliases in ref['aliases'].items() for v in [k,*aliases]}
    chapters,records,memory,responses=[],[],[],[]
    prev_people={}
    history=[]
    cursor=0
    project=None
    for i in range(1,4):
        snapshot=read(base/f'chapter{i}.json')
        section=snapshot['chapter']
        script=snapshot['script']
        parts=script['segments']
        project=project or script['project_id']
        assert project==script['project_id'] and section['start']==cursor
        cursor=section['end']
        pos=section['start']
        for s in parts:
            assert s['start']==pos and s['end']>pos and s['raw_text']==source[pos:s['end']]
            pos=s['end']
        if script['status']=='ready':
            assert pos==cursor and script['analysis_meta']['prompt_version']==run['prompt']
        refs=[r for r in ref['marks'] if r['chapter']==i]
        for r,emotion in zip((r for r in refs if r['role']!='旁白'),emotions[str(i)],strict=True):
            r['expected_emotion']=emotion
        people={p['id']:p for p in snapshot['characters'] if p['kind']=='person'}
        names={p['id']:p['name'] for p in snapshot['characters']}
        calls=[c for c in prompts if c['chapter']==i]
        assert calls
        for c in calls:
            known={p['key']:p for p in c['known']}
            expected=all(cid in known and known[cid]['name']==p['name'] and
                         set(known[cid]['aliases'])==set(p['aliases']) for cid,p in prev_people.items())
            memory.append(dict(chapter=i,batch=[c['first'],c['last']],prior_characters=len(prev_people),
                               prior_roles_passed=expected,summaries=[t for t,h in c['summaries']],
                               summary_hash_match=c['summaries']==history,previous_batch=c['batch_summary'],
                               before=c['before'],after=c['after']))
        if script['status']=='ready':
            history.append([section['title'],sha256(script['summary'].encode()).hexdigest()])
        prev_people=people
        for n,r in enumerate(refs,1):
            matches=[s for s in parts if s['start']<r['end'] and s['end']>r['start']]
            ids=sorted({s['character_id'] for s in matches})
            kind={s['type'] for s in matches}
            status='未保存' if not matches else ('旁白' if kind=={'narration'} else
                                         '对白' if kind=={'dialogue'} else '混合')
            who=[names[x] for x in ids]
            ok=(status=='旁白' if r['role']=='旁白' else status=='对白' and len(ids)==1 and
                index.get(who[0],who[0])==r['role'])
            saved_emotions={s['emotion'] for s in matches}
            records.append(r|dict(no=n,status=status,names=who,ids=ids,correct=ok,
                                  emotion_correct=status=='对白' and saved_emotions=={r.get('expected_emotion')},
                                  review=any(s['needs_review'] for s in matches)))
        turns=[r for r in records if r['chapter']==i and r['role']!='旁白']
        req=[e for e in events if e['section']==i]
        responses.extend(response_checks(source,section,calls,req,refs,index,run['prompt']!='script-v1.5'))
        chapters.append(dict(title=section['title'],length=cursor-section['start'],state=script['status'],
                             covered=pos-section['start'],segments=len(parts),speeches=len(turns),
                             recognized=sum(r['status']=='对白' for r in turns),correct=sum(r['correct'] for r in turns),
                             to_review=sum(s['needs_review'] for s in parts),requests=len(req),
                             conflicts=(script.get('analysis_meta') or {}).get('context_conflicts',0),
                             errors=[e['validation_error'] for e in req if e.get('validation_error')],
                             tokens=sum(e.get('usage',{}).get('total_tokens',0) for e in req),
                             seconds=round(sum(e['seconds'] for e in req),3)))
    assert cursor==len(source)
    cross=[]
    for role in ref['repeat_roles']:
        rows=[r for r in records if r['role']==role]
        first=rows[0]
        for i in sorted({r['chapter'] for r in rows}):
            hits=[r for r in rows if r['chapter']==i]
            consistent=sum(r['correct'] and first['correct'] and r['ids']==first['ids'] for r in hits)
            cross.append(dict(role=role,chapter=i,total=len(hits),same=consistent,
                              ids=sorted({cid for r in hits for cid in r['ids']}),
                              later=i>first['chapter'],passed=consistent==len(hits)))
    return dict(run=run,chapters=chapters,context=memory,cross=cross,labels=records,responses=responses)


if __name__=='__main__':
    result=audit()
    OUT.mkdir(exist_ok=True,parents=True)
    write(OUT/'metrics.json',result)
    for k in ('chapters','context','cross'):
        print(k,result[k])
    print(Counter((r['kind'],r['status'],r['correct']) for r in result['labels']))
