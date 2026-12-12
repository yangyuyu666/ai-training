"""独立例句，检查频道格式、引号语境与单条纠错边界。"""
import pytest

from app.text import split_units
from app.llm import InvalidModelOutput


@pytest.mark.parametrize('line', [
    '  『队伍』[小星9]：跟我说“走”！\r\n', '【公会】【小星9】: 跟我说“走”！\n',
    '[附近] [小星9]：跟我说“走”！',
])
def test_channel_offsets_and_embedded_quotes(line):
    msg, = split_units(line, 17)
    assert msg.type == 'dialogue' and msg.quote_hint == 'channel'
    assert msg.speaker_hint == '账号：小星9' and msg.text == '跟我说“走”！'
    assert msg.raw_text == line and (msg.start, msg.end) == (17, 17+len(line))


def test_long_chat_does_not_swallow_following_prose():
    body = '天气不错。' * 70
    text = '【聊天】[阿星]：' + body + '\n她关掉电脑。'
    units = split_units(text, max_chars=60)
    assert ''.join(u.raw_text for u in units) == text
    assert all(len(u.raw_text) <= 60 for u in units)
    assert all(u.speaker_hint == '账号：阿星' for u in units[:-1])
    assert ''.join(u.text for u in units[:-1]) == body
    assert units[-1].type == 'narration'


def test_labels_and_real_speech():
    source = ('这个“猫66”是新队友。\n『本地』[猫66]：早！\n他发了个“笑”的表情。'
              '她看见“进阶A组”几个大字。她喊道：“快来！”他答道：“进阶A组”')
    units = split_units(source)
    assert [u.text for u in units if u.quote_hint == 'label'] == ['猫66', '笑', '进阶A组']
    assert [u.text for u in units if u.type == 'dialogue'] == ['早！', '快来！', '进阶A组']
    assert ''.join(u.raw_text for u in units) == source


@pytest.mark.parametrize('text', ['她提到『公会』[小星]：来了。', '【备注】说明', '[猫]：早',
                                 '“示例：\n『队伍』[小星]：来吧。”', '『队伍』[小星]：\n'])
def test_channel_needs_two_markers_and_message(text):
    assert not any(u.quote_hint == 'channel' for u in split_units(text))


def test_channel_sender_overrides_wrong_role_and_reuses_id(environment):
    client, provider, app = environment
    text = '第一章\n【附近】[小星]：张三来了。\n第二章\n『队伍』[小星]：早！'
    book = client.post('/projects/import', json={'title':'测试', 'text':text}).json()
    ids = []
    for ch in book['chapters']:
        res = client.post('/chapters/'+ch['id']+'/analyze', json={'expected_version':0})
        assert res.status_code == 200
        segment = res.json()['segments'][-1]
        ids.append(segment['character_id'])
        assert segment['needs_review'] and '署名' in segment['review_reason']
    people = client.get('/projects/'+book['id']+'/characters').json()
    assert ids[0] == ids[1] == next(p['id'] for p in people if p['name']=='小星')
    assert len(provider.calls) == 2


@pytest.mark.parametrize('bad', ['dialogue','narration','many','undefined'])
def test_local_repairs_do_not_override_structure_checks(environment, bad):
    client, provider, app = environment
    text = '张三说：“早！”他起身道：“再见！”'
    book = client.post('/projects/import', json={'title':'测试', 'text':text}).json()
    original = app.state.gateway.analyze

    def analyze(payload, validate):
        output, meta = original(payload, lambda _: None)
        for n, a in enumerate(output.annotations):
            if bad == 'many' or (bad == 'dialogue' and n==1):
                a.character_key = 'narrator'
            elif bad == 'narration' and n==0:
                a.character_key = 'new_1'
            elif bad == 'undefined' and n==0:
                a.character_key = 'missing'
        validate(output)
        return output, meta

    app.state.gateway.analyze = analyze
    route = '/chapters/'+book['chapters'][0]['id']
    if bad in ('many','undefined'):
        with pytest.raises(InvalidModelOutput):
            client.post(route+'/analyze',json={'expected_version':0})
        assert not client.get(route+'/script').json()['segments']
        return
    res = client.post(route+'/analyze',json={'expected_version':0})
    assert res.status_code==200 and len(provider.calls)==1
    data = res.json()
    assert data['analysis_meta']['context_conflicts']==1
    assert ''.join(s['raw_text'] for s in data['segments'])==text
    fixed = data['segments'][int(bad=='dialogue')]
    assert fixed['needs_review'] and fixed['review_reason']
    people = client.get('/projects/'+book['id']+'/characters').json()
    assert next(p['kind'] for p in people if p['id']==fixed['character_id']) == (
        'unknown' if bad=='dialogue' else 'narrator')
