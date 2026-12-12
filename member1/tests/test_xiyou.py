"""只使用已落盘的样本与响应，不联网。"""
import json
from pathlib import Path
from shutil import copyfile

from app.schemas import ModelAnnotation
from app.text import split_chapters, split_units
from scripts.compare_xiyou import compare, render
from scripts.replay_xiyou import candidate, replay
from scripts.score_xiyou import calculate, read


SAMPLE = Path('samples/xiyouji')
BASE = Path('reports/xiyouji/baseline')


def test_gold_covers_source_once():
    gold = read(SAMPLE / 'gold.json')
    source = (SAMPLE / '三打白骨精.txt').read_bytes().decode()
    assert source == gold['source_text']
    assert gold['sections'] == split_chapters(source)
    cursor = 0
    for seg in gold['segments']:
        assert seg['start'] == cursor and seg['end'] > cursor
        assert source[cursor:seg['end']] == seg['raw_text']
        cursor = seg['end']
    assert cursor == len(source)
    quotes = [s for s in gold['segments'] if 'quote_id' in s]
    assert [s['quote_id'] for s in quotes] == list(range(1, 78))
    assert [s['raw_text'] for s in quotes if s['type'] != 'dialogue'] == ['「解尸法」']
    assert quotes[74]['speaker'] == '孙悟空'


def test_baseline_separates_first_responses_and_stored_results(tmp_path):
    for name in ('manifest.json', 'trace.json', 'prediction.json'):
        copyfile(BASE / name, tmp_path / name)
    original = calculate(tmp_path)
    assert original == read(BASE / 'metrics.json')
    assert original['backend']['identity']['speaker_correct'] == 62
    assert original['first_response']['identity']['speaker_correct'] == 76
    assert original['first_response_detail']['emotion_agreement'] == [55, 76]
    # 修改重试结果，不应影响首轮指标。
    events = read(tmp_path / 'trace.json')
    events[2]['content'] = '{}'
    (tmp_path / 'trace.json').write_text(json.dumps(events), encoding='utf-8')
    assert calculate(tmp_path) == original


def test_replay_only_touches_flagged_short_narration():
    changed = [r for r in replay(BASE) if r['changed']]
    assert len(changed) == 3
    assert all(r['section'] == 2 and r['trial'] == '通过' and r['changed'] == ['「解尸法」'] for r in changed)
    annotation = ModelAnnotation(unit_id=0, character_key='narrator', emotion='neutral', intensity=0,
                                 needs_review=True, review_reason='术语', instruction='随旁白连读')
    for word in ['「变！」', '「快走。」', '「好」']:
        unit, = split_units(word)
        assert candidate(unit, annotation) == unit
    term, = split_units('「隐身术」')
    assert candidate(term, annotation).type == 'narration'
    for update in [{'needs_review': False}, {'review_reason': ''}, {'character_key': 'unknown'}]:
        assert candidate(term, annotation.model_copy(update=update)) == term


def test_three_frozen_runs_and_comparison_page():
    summary, groups = compare()
    assert len(groups) == 77 and summary['retest_tokens'] == 73345
    assert summary['emotion_changes']['新增分歧'] == [3, 49, 51]
    baseline, middle, final = summary['runs'].values()
    assert [r['emotion'] for r in (baseline, middle, final)] == [55, 64, 65]
    assert set(middle['delivery']['speaker_id_conflicts']) == {'白骨精'}
    assert not final['delivery']['speaker_id_conflicts']
    assert final['delivery']['speaker_correct'] == 76 and final['delivery']['text_coverage'] == 1
    assert groups[12][0]['type_conflict'] and not groups[12][0]['saved']
    assert groups[12][2]['stored_type'] == 'narration' and groups[12][2]['stored_review']
    assert groups[74][2]['stored_type'] == 'dialogue'
    html = render(summary, groups)
    assert '@@' not in html and html.count('<article ') == 77
    assert '72.4% → 85.5%' in html and '73,345' in html
