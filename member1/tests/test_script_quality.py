from types import SimpleNamespace

import pytest

from app.analysis import Registry
from app.llm import InvalidModelOutput
from app.schemas import ModelOutput
from app.text import split_units
from scripts.evaluate import alias_index, evaluate


@pytest.mark.parametrize('source', [
    '他低声说「快走」', '他答道：“收到”', '「快走」他喊道。', '“住手”她说。',
    '「变！」', '「回去。」', '他使用「尚未闭合', '他叫道：「这是『暗号』」',
])
def test_protect_speech_from_term_fallback(source):
    quotes = [u for u in split_units(source) if u.type == 'dialogue']
    assert quotes and all(u.quote_hint is None for u in quotes)


@pytest.mark.parametrize('source', ['他施展了“隐身术”。', '门上写着「平安」。', '他使用"加速术"。',
                                    '她端详着『如意』二字。', '这一招名为「飞星」。'])
def test_terms_keep_offsets_and_are_reviewable(source):
    units = split_units(source, offset=31)
    term, = [u for u in units if u.quote_hint]
    assert term.type == 'narration' and term.prompt_dict()['quote_hint'] == 'term'
    assert term.raw_text == source[term.start-31:term.end-31]
    assert ''.join(u.raw_text for u in units) == source


def registry():
    def role(key, name, kind='person'):
        return SimpleNamespace(id=key, name=name, kind=kind, description='')
    return Registry([role('n', '旁白', 'narrator'), role('u', '未知', 'unknown'),
                     role('a', '林青'), role('b', '夏雨')], [SimpleNamespace(name='阿青', character_id='a')])


def model(aliases=(), name='林先生', key='new', **annotation):
    annotation.setdefault('needs_review', False)
    return ModelOutput.model_validate({
        'characters': [{'name': name, 'key': key, 'aliases': list(aliases)}] if key else [],
        'annotations': [dict(unit_id=0, character_key=key or 'narrator', emotion='neutral',
                             instruction='轻声', intensity=0.1, **annotation)], 'summary': '摘要'})


def test_alias_points_back_to_existing_primary_name():
    reg = registry()
    reg.apply(model(['林青', '老师']), split_units('「早安。」'))
    assert reg.keys['new'] == 'a' and reg.names['林先生'] == 'a' and len(reg.people) == 4
    assert reg.people['a']['name'] == '林青' and set(reg.people['a']['aliases']) == {'阿青', '林先生'}
    reg.apply(model(['林青', '小林'], name='林先生', key='a'), split_units('「你好。」'))
    assert '林青' not in reg.people['a']['aliases'] and reg.names['小林'] == 'a'


@pytest.mark.parametrize('aliases', [['阿青'], ['夏雨', '林青'], ['未知'], ['旁白']])
def test_ambiguous_or_reserved_alias_cannot_merge(aliases):
    reg = registry()
    with pytest.raises(InvalidModelOutput):
        reg.plan(model(aliases), split_units('「你好。」'))
    assert '林先生' not in reg.names


def test_allow_only_reviewed_ambiguous_narration():
    reg = registry()
    raw = split_units('「归途」')
    assert raw[0].quote_hint == 'ambiguous'
    reviewed = model(key=None, needs_review=True, review_reason='作品名')
    reg.plan(reviewed, raw)
    for invalid in (model(key=None), model(key=None, needs_review=True, review_reason=' ')):
        with pytest.raises(InvalidModelOutput):
            reg.plan(invalid, raw)
    with pytest.raises(InvalidModelOutput):
        reg.plan(reviewed, split_units('「快走！」'))


def test_saved_terms_and_ambiguous_narration_are_consistent(environment):
    client, provider, app = environment
    text = '她使用「隐身术」，回望“归途”一眼，喊道：「出发！」'
    book = client.post('/projects/import', json={'title': '名称测试', 'text': text}).json()
    original = app.state.gateway.analyze

    def analyze(payload, validate):
        output, meta = original(payload, lambda _: None)
        for unit, a in zip(payload['units'], output.annotations):
            if unit.get('quote_hint') == 'ambiguous':
                a.character_key, a.needs_review, a.review_reason = 'narrator', True, '题字'
        validate(output)
        return output, meta

    app.state.gateway.analyze = analyze
    route = '/chapters/' + book['chapters'][0]['id']
    response = client.post(route+'/analyze', json={'expected_version': 0})
    assert response.status_code == 200 and len(provider.calls) == 1
    result = client.get(route+'/script').json()
    assert result['analysis_meta']['quoted_terms_for_review'] == 2
    people = client.get(f'/projects/{book["id"]}/characters').json()
    narrator = next(c['id'] for c in people if c['kind'] == 'narrator')
    assert ''.join(s['raw_text'] for s in result['segments']) == text
    for s in result['segments']:
        if s['text'] in ('隐身术', '归途'):
            assert s['character_id'] == narrator and s['type'] == 'narration'
            assert s['needs_review'] and s['review_reason'].strip()
    assert result['segments'][-1]['type'] == 'dialogue'


def test_alias_scoring_prefers_frozen_gold_and_reports_delivery():
    gold = {'source_text': '甲乙丙', 'speaker_aliases': {'林青': ['小林']},
            'segments': [dict(start=i, end=i+1, speaker='林青', type='dialogue', emotion='neutral')
                         for i in range(3)]}
    pred = {'characters': [{'name': '林青', 'id': 'a'}, {'name': '小林', 'id': 'b'}],
            'segments': [dict(start=i, end=i+1, raw_text='甲乙'[i], character_id=cid, type='dialogue',
                              emotion='neutral', needs_review=False) for i, cid in enumerate('ab')]}
    score = evaluate(gold, pred)
    assert score['speaker_correct'] == 2 and score['literal_speaker_correct'] == 1
    assert score['duplicate_role_ids'] == {'林青': ['a', 'b']} and score['delivered_speaker_accuracy'] == 1
    assert score['dialogue_coverage'] == score['speaker_accuracy'] == 0.666667
    pred['characters'][1].update(name='陌生人', aliases=['林青'])
    assert evaluate(gold, pred)['speaker_correct'] == 1
    assert evaluate(gold, pred)['speaker_id_conflicts'] == {'林青': ['a', 'b']}
    pred['segments'][1]['type'] = 'narration'
    assert evaluate(gold, pred)['emotion_accuracy'] == 0.333333


@pytest.mark.parametrize('table', [{'甲': ['同名'], '乙': ['同名']}, {'甲': ['未知']}, {'甲': ['乙'], '乙': []}])
def test_reject_ambiguous_gold(table):
    with pytest.raises(ValueError):
        alias_index({'speaker_aliases': table})
