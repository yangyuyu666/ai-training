"""按相同原文位置和同一份初标，离线复算两轮真实调用。"""
from scripts.score_three_chapters import BASE, OUT, audit, read, write
from scripts.review_three_chapters import render


def summarize(result):
    chapters = result['chapters']
    rows = result['labels']
    turns = [r for r in rows if r['role'] != '旁白']
    cross = [r for r in result['cross'] if r['later']]
    batches = {}
    for response in result['responses']:
        batches.setdefault((response['chapter'], response['batch']), response)
    first = [item for b in batches.values() for item in b['items']]
    assert len({r['start'] for r in first}) == len(first)
    for n, ch in enumerate(chapters, 1):
        marks = {r['start'] for r in turns if r['chapter'] == n}
        matched = [r for r in first if r['start'] in marks]
        ch['first_speaker'] = sum(r['correct'] for r in matched)
        ch['first_emotion'] = sum(r['emotion_correct'] for r in matched)
    channels = [r for r in rows if r['kind'] == '频道消息']
    nonspeech = [r for r in rows if r['role'] == '旁白']
    ready = [ch for ch in chapters if ch['state']=='ready']
    totals = {k:sum(c[k] for c in chapters) for k in
              ('first_speaker','first_emotion','correct','speeches','requests','tokens',
               'length','covered','seconds','conflicts','to_review')}
    totals.update(
        ready=len(ready), complete=sum(c['covered']==c['length'] for c in ready),
        delivered_emotion=sum(r['emotion_correct'] for r in turns),
        both=sum(r['correct'] and r['emotion_correct'] for r in turns),
        review_speech=sum(r['review'] for r in turns),
        channel=sum(r['correct'] for r in channels), channel_count=len(channels),
        nonspeech=sum(r['correct'] for r in nonspeech), nonspeech_count=len(nonspeech),
        false_speech=sum(r['status']=='对白' for r in nonspeech),
        cross=sum(r['same'] for r in cross), cross_count=sum(r['total'] for r in cross),
        batches=len(result['context']),
        all_summaries=all(c['summary_hash_match'] and len(c['summaries'])==c['chapter']-1
                          for c in result['context']),
        all_roles=all(c['prior_roles_passed'] for c in result['context']))
    totals['seconds'] = round(totals['seconds'],3)
    n = totals['speeches']
    totals['thresholds'] = dict(speaker=totals['first_speaker']>=0.9*n,
                                emotion=totals['first_emotion']>=0.8*n,
                                saved=len(ready)>=0.95*len(chapters),
                                complete=bool(ready) and totals['complete']==len(ready),
                                delivered=totals['correct']>=0.9*n)
    return totals


def main():
    old = audit()
    new = audit(BASE/'script-v1.6')
    assert all(old['run'][k]==new['run'][k] for k in ('source','reference','model'))
    original = read(OUT/'metrics.json')
    assert original['run'] == old['run']
    for prior, recalculated in zip(original['labels'], old['labels'], strict=True):
        assert all(recalculated[k]==v for k,v in prior.items())
    for prior, recalculated in zip(original['responses'], old['responses'], strict=True):
        assert (prior['total'],prior['correct']) == (recalculated['total'],recalculated['correct'])
    for x in (old, new):
        x['summary'] = summarize(x)
        print(x['run']['prompt'], x['summary'])
    write(OUT/'comparison.json',dict(before=old,after=new))
    (OUT/'逐项复核.html').write_text(render(old,new),encoding='utf-8')


if __name__ == '__main__':
    main()
