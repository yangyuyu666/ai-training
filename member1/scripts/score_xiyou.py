"""离线对比实测存库结果与每节首个完整模型响应。只读取本地文件。"""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from app.schemas import ModelOutput
from app.text import split_chapters, split_units
from scripts.evaluate import alias_index, evaluate_views


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode())


def decode_responses(source, trace, characters, *, classify_quotes, extended=False, allow_missing=False):
    """只用请求时的文本分段、模型自己的角色声明和库中 UUID 解析回答。这里不接触标准答案。"""
    by_key = {c['id']: c['name'] for c in characters}
    by_key.update(narrator='旁白', unknown='未知')
    decoded = []
    for n, chapter in enumerate(split_chapters(source), 1):
        units = split_units(source[chapter['start']:chapter['end']], chapter['start'],
                            classify_quotes=classify_quotes, extended=extended)
        event = next(e for e in trace if e['section'] == n and e.get('content'))
        output = ModelOutput.model_validate_json(event['content'])
        ann = {a.unit_id: a for a in output.annotations}
        expected = {u.unit_id for u in units}
        if len(ann) != len(output.annotations) or set(ann) - expected:
            raise ValueError('不能将重复或越界编号还原为唯一原文位置')
        if not allow_missing and set(ann) != expected:
            raise ValueError(f'第 {n} 节首份响应未覆盖整节，不能作单批次对照')
        keys = by_key | {c.key: c.name for c in output.characters}
        for unit in units:
            if unit.unit_id not in ann:
                # 仅供离线首轮诊断。缺失位置不得从重试结果补齐，仍留在金标准分母里。
                continue
            a = ann[unit.unit_id]
            speaker = keys.get(a.character_key, '未定义')
            decoded.append(dict(section=n, start=unit.start, end=unit.end, raw_text=unit.raw_text,
                                program_type=unit.type, type='narration' if speaker == '旁白' else 'dialogue',
                                speaker=speaker, **a.model_dump()))
    return {'source_text': source, 'segments': decoded}


def score(gold, pred):
    views = evaluate_views(gold, pred)
    return {name: views[name] for name in ('literal', 'identity')}


def compare(gold, stored, decoded, aliases):
    lookup = {(x['start'], x['end']): x for x in decoded['segments']}
    persisted = {(x['start'], x['end']): x for x in stored['segments']}
    rows = []
    for g in gold['segments']:
        if 'quote_id' not in g:
            continue
        span = g['start'], g['end']
        d = lookup[span]
        rows.append(dict(number=g['quote_id'], section=d['section'], quote=g['raw_text'],
                         context=gold['source_text'][max(0, g['start']-35):g['start']],
                         speaker=g['speaker'], emotion=g['emotion'], evidence=g['evidence'], note=g['note'],
                         predicted_speaker=d['speaker'], predicted_emotion=d['emotion'],
                         match=aliases.get(d['speaker'], d['speaker']) == g['speaker'] and d['type'] == g['type'],
                         emotion_match=g['emotion'] == d['emotion'] if g['type'] == 'dialogue' else None,
                         instruction=d['instruction'], needs_review=d['needs_review'], reason=d['review_reason'],
                         type_conflict=d['type'] != d['program_type'], saved=span in persisted))
    return rows


def calculate(path):
    manifest = read(path / 'manifest.json')
    sample = Path('samples/xiyouji')
    for name, key in [('三打白骨精.txt', 'sample_sha256'), ('gold.json', 'gold_sha256')]:
        if hashlib.sha256((sample / name).read_bytes()).hexdigest() != manifest[key]:
            raise ValueError(f'本地 {name} 已改变，不能作为该次运行的原始基线')
    stored = read(path / 'prediction.json')
    trace = read(path / 'trace.json')
    if manifest['batch_chars'] < max(s['end']-s['start'] for s in split_chapters(stored['source_text'])):
        raise ValueError('本次对照只适用于每节为一个批次的测试')
    decoded = decode_responses(stored['source_text'], trace, stored['characters'],
                               classify_quotes=manifest['prompt'] != 'script-v1.1',
                               extended=manifest['prompt'] not in ('script-v1.1','script-v1.2','script-v1.3'))
    gold = read(sample / 'gold.json')
    aliases = alias_index(gold)
    rows = compare(gold, stored, decoded, aliases)
    speech = [r for r in rows if r['emotion_match'] is not None]
    def emotional(group):
        return [sum(r['emotion_match'] for r in group), len(group)]
    totals = {key: sum(e.get('usage', {}).get(key, 0) for e in trace)
              for key in ['prompt_tokens', 'completion_tokens', 'total_tokens']}
    stats = dict(
        backend=score(gold, stored), first_response=score(gold, decoded),
        requests=len(trace), usage=totals, http_seconds=round(sum(e['seconds'] for e in trace), 3),
        sections=[dict(section=n, status=c['status'], attempts=sum(e['section']==n for e in trace),
                       saved=sum(r['saved'] for r in speech if r['section']==n),
                       emotion=emotional([r for r in speech if r['section']==n]))
                  for n, c in enumerate(stored['chapters'], 1)],
        first_response_detail=dict(
            explicit_emotion=emotional([r for r in speech if r['evidence']=='明确']),
            implicit_emotion=emotional([r for r in speech if r['evidence']=='推断']),
            nonneutral_emotion=emotional([r for r in speech if r['emotion']!='neutral']),
            emotions={k: emotional([r for r in speech if r['emotion']==k])
                      for k in sorted({r['emotion'] for r in speech})},
            speakers={k: [sum(r['match'] for r in speech if r['speaker']==k), count]
                      for k, count in Counter(r['speaker'] for r in speech).items()},
            mismatch=[r['number'] for r in rows if not r['match']],
            type_conflict=[r['number'] for r in rows if r['type_conflict']],
            review=[r['number'] for r in rows if r['needs_review']],
            emotion_agreement=emotional(speech),
            emotion_diff=[r['number'] for r in speech if not r['emotion_match']]),
    )
    write(path / 'first_response.json', decoded)
    write(path / 'comparison.json', rows)
    write(path / 'metrics.json', stats)
    return stats


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, nargs='?', default=Path('reports/xiyouji/baseline'))
    print(json.dumps(calculate(parser.parse_args().directory), ensure_ascii=False, indent=2))
