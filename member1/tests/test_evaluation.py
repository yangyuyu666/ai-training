from scripts.evaluate import evaluate


def test_evaluation_counts_unknown_missing_and_duplicate_as_failures():
    gold = {'source_text': '“好。”“走。”', 'segments': [
        {'start': 0, 'end': 4, 'type': 'dialogue', 'speaker': '甲', 'emotion': 'neutral'},
        {'start': 4, 'end': 8, 'type': 'dialogue', 'speaker': '乙', 'emotion': 'angry'},
    ]}
    prediction = {'characters': [{'id': 'a', 'name': '甲'}, {'id': 'u', 'name': '未知'}], 'segments': [
        {'start': 0, 'end': 4, 'raw_text': '“好。”', 'type': 'dialogue', 'character_id': 'a', 'emotion': 'neutral', 'needs_review': False},
        {'start': 4, 'end': 8, 'raw_text': '“走。”', 'type': 'dialogue', 'character_id': 'u', 'emotion': 'neutral', 'needs_review': True},
    ]}
    report = evaluate(gold, prediction)
    assert report['text_coverage'] == 1 and report['speaker_accuracy'] == 0.5
    assert report['automatic_coverage'] == 0.5 and report['automatic_speaker_accuracy'] == 1
    prediction['segments'].append(prediction['segments'][0])
    report = evaluate(gold, prediction)
    assert report['duplicate_characters'] == 4 and report['speaker_accuracy'] == 0
    prediction['segments'] = []
    assert evaluate(gold, prediction)['text_coverage'] == 0
