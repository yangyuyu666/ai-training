import json
from pathlib import Path

import pytest

from scripts.export_b_job import build_job


def test_real_script_mapping_and_mute(environment):
    client, _, _ = environment
    project = client.post('/projects/import',json={'title':'联调','text':'张三说：“来吧。”\n'}).json()
    path = '/chapters/'+project['chapters'][0]['id']
    script = client.post(path+'/analyze',json={'expected_version':0}).json()
    people = client.get('/projects/'+project['id']+'/characters').json()
    before = build_job(script,people)
    spoken = [s for s in script['segments'] if s['speakable']]
    assert len(before['segments'])==len(spoken)==2
    assert before['segments'][0]['character_id']==next(p['id'] for p in people if p['kind']=='narrator')
    for a, b in zip(spoken,before['segments']):
        assert a['id']==b['segment_id'] and b['text']==a['text']
        assert a['instruction']==b['delivery']['instruction']
    client.patch('/segments/'+spoken[1]['id'],json={'expected_script_version':1,'text':''}).raise_for_status()
    updated = client.get(path+'/script').json()
    after = build_job(updated,people)
    assert after['script_version']==2 and after['segments']==before['segments'][:1]
    with pytest.raises(ValueError):
        build_job(updated | {'status':'failed'},people)
    with pytest.raises(ValueError):
        build_job(updated,[])


def test_two_demo_requests_differ_in_one_instruction():
    path = Path('demo')
    first,second,scene = [json.loads((path/f).read_bytes()) for f in ('job-v1.json','job-v2.json','scene.json')]
    assert first['project_id']==second['project_id']==scene['project_id']
    assert first['script_version']==1 and second['script_version']==2
    assert first['require_review'] and second['require_review']
    assert {s['character_id'] for s in first['segments']}=={c['character_id'] for c in scene['roles']}
    assert len(first['segments'])==len(second['segments'])==4
    changes = [(i,x,y) for i,(x,y) in enumerate(zip(first['segments'],second['segments'])) if x!=y]
    (i,x,y), = changes
    assert i==scene['changed_position']==1 and scene['changed_segment_ids']==[x['segment_id']]
    assert x | {'delivery':y['delivery']} == y
    assert x['delivery']['instruction']!=y['delivery']['instruction']
