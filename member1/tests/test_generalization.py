"""覆盖公告、书写、通信与群体提示。使用独立例句和本地模型替身。"""
import json
from types import SimpleNamespace

import pytest

from app.analysis import Registry, contextual_key
from app.llm import InvalidModelOutput
from app.schemas import ModelOutput
from app.text import split_units
from scripts.score_xiyou import decode_responses


@pytest.mark.parametrize('source, hints', [
    ('系统提示：“甲方”与“乙方”已加入房间。', ['notice','notice']),
    ('平台公告：「青山」和「绿水」结成搭档。', ['notice','notice']),
    ('她在纸上写了一个“雪”字。', ['written']),
    ('他在沙上刻下“晴”字。', ['written']),
    ('“砰！”玻璃破碎了。', ['sound']),
    ('“噗！”他把茶水喷在衣服上。', ['sound']),
    ('她给小文发了一条消息。\n-我到了。\n次日。', ['message']),
    ('老周发来短信：\r\n— 后门见。\r\n', ['message']),
])
def test_new_hints_preserve_offsets_and_types(source, hints):
    units = split_units(source, offset=99)
    assert ''.join(u.raw_text for u in units) == source
    assert all(u.raw_text == source[u.start-99:u.end-99] for u in units)
    assert [u.quote_hint for u in units if u.quote_hint] == hints
    for u in units:
        if u.quote_hint:
            assert u.type == ('dialogue' if u.quote_hint=='message' else 'narration')
            assert u.prompt_dict()['quote_hint'] == u.quote_hint
            if u.quote_hint=='message':
                assert not u.text.startswith(('-', '—'))


@pytest.mark.parametrize('source', [
    '她大喊：“雪！”', '他答道：“砰！”他砸了一下桌子。',
    '“走”他喊道。', '他喊了一声：“哥”', '“噗！”她笑着模仿这个音。',
    '他写下“好', '她说：“甲方”与“乙方”都是人名。',
])
def test_plain_speech_not_forced_to_narration(source):
    assert all(u.quote_hint not in ('written','sound','notice') for u in split_units(source))
    assert any(u.type=='dialogue' for u in split_units(source))


@pytest.mark.parametrize('source', [
    '备忘录\n- 明天开会\n- 买菜', '一封信\n-今天见', '她没有发消息。\n-第二项',
    '她发来短信。\n下一天的清单\n- 明天开会', '他收到一条短信。\n---\n正文',
])
def test_dash_alone_is_not_a_message(source):
    assert not any(u.type=='dialogue' for u in split_units(source))


def test_group_and_individual_are_distinct_cues():
    source = '众人齐声道：“好。”一位旅客接着问道：“再来吗？”'
    cues = [u.speaker_hint for u in split_units(source) if u.type=='dialogue']
    assert cues==['群体：众人','个体：旅客']
    assert not any(u.speaker_hint for u in split_units(source,extended=False))


def test_local_issue_does_not_allow_missing_ids_or_undefined_people():
    reg = Registry([SimpleNamespace(id='n',kind='narrator',name='旁白',description='')],[])
    units = split_units('他写了一个“喜”字。')
    with pytest.raises(InvalidModelOutput,match='编号'):
        reg.plan(ModelOutput(characters=[],annotations=[],summary='空'),units)
    term = next(u for u in units if u.quote_hint)
    with pytest.raises(InvalidModelOutput,match='角色未定义'):
        contextual_key(term,SimpleNamespace(character_key='missing'),reg.keys,reg.people)


def test_recover_local_conflict_and_mark_mixed_identity(environment):
    client, provider, app = environment
    text = '众人齐声道：“好。”一位旅客问道：“再来吗？”他在纸上写了一个“雨”字。\n她发来短信。\n-明早见。'
    book = client.post('/projects/import',json={'title':'测试','text':text}).json()
    analyze=app.state.gateway.analyze

    def disagreement(payload,validate):
        output,meta=analyze(payload,lambda _: None)
        for unit,a in zip(payload['units'],output.annotations):
            if unit.get('quote_hint')=='written':
                a.character_key='new_1'
            elif unit.get('quote_hint')=='message':
                a.character_key='narrator'
        validate(output)
        return output,meta

    app.state.gateway.analyze=disagreement
    route='/chapters/'+book['chapters'][0]['id']
    response=client.post(route+'/analyze',json={'expected_version':0})
    assert response.status_code==200 and len(provider.calls)==1
    data=client.get(route+'/script').json()
    assert data['analysis_meta']['context_conflicts']==2
    assert len(data['analysis_meta']['mixed_speaker_ids'])==1
    assert ''.join(s['raw_text'] for s in data['segments'])==text
    names={c['id']:c['name'] for c in client.get('/projects/'+book['id']+'/characters').json()}
    by_text={s['text']:s for s in data['segments']}
    for key in ('好。','再来吗？','雨','明早见。'):
        assert by_text[key]['needs_review'] and by_text[key]['review_reason']
    assert names[by_text['雨']['character_id']]=='旁白'
    assert names[by_text['明早见。']['character_id']]=='未知'
    payload = json.loads(json.loads(provider.calls[0].content)['messages'][1]['content'])
    assert payload['annotation_count']==len(payload['units'])
    assert payload['last_unit_id']==payload['units'][-1]['unit_id']


def test_indirect_thought_conflict_requires_specific_evidence():
    keys={'new':'a','narrator':'n'}
    people={'a':{'kind':'person'},'n':{'kind':'narrator'}}
    unit,=split_units('怎么会呢，他还记得。')
    a=SimpleNamespace(needs_review=True,review_reason='可能是无引号内心独白',character_key='new')
    key, reason=contextual_key(unit,a,keys,people)
    assert key=='narrator' and reason
    a.review_reason='我不确定'
    with pytest.raises(InvalidModelOutput):
        contextual_key(unit,a,keys,people)


def test_first_response_is_not_backfilled_by_retry():
    utterance = dict(unit_id=0,character_key='unknown',emotion='neutral',intensity=0,
                     instruction='简短',needs_review=True,review_reason='说话人不明')
    def event(rows):
        return dict(section=1,content=json.dumps(dict(characters=[],annotations=rows,summary='简要')))
    trace=[event([utterance]),event([utterance,utterance|{'unit_id':1}])]
    source='“早。”“晚安。”'
    report=decode_responses(source,trace,[],classify_quotes=True,extended=True,allow_missing=True)
    assert [s['raw_text'] for s in report['segments']]==['“早。”']
    with pytest.raises(ValueError):
        decode_responses(source,trace,[],classify_quotes=True)
    with pytest.raises(ValueError):
        decode_responses(source,[event([utterance,utterance])],[],classify_quotes=True,allow_missing=True)
