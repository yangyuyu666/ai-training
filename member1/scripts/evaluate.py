"""独立离线评估；不调用模型，不产生 API 费用。"""
import argparse
import json
from collections import defaultdict
from pathlib import Path


def alias_index(gold: dict) -> dict[str, str]:
    """只信任评测前指定的作品内别名，拒绝歧义映射。"""
    table = gold.get('speaker_aliases', {})
    if not isinstance(table, dict):
        raise ValueError('speaker_aliases 必须按标准姓名提供别名列表')
    index = {}
    for canonical, aliases in table.items():
        if not isinstance(aliases, list):
            raise ValueError('每位角色的别名必须为列表')
        for name in [canonical, *aliases]:
            if (not isinstance(name, str) or not name.strip() or name != name.strip()
                    or name in ('未知', '旁白', '未定义')):
                raise ValueError('标准姓名或别名无效')
            if index.setdefault(name, canonical) != canonical:
                raise ValueError(f'同一名字指向多个角色，请先消除歧义：{name}')
    return index


def evaluate_views(gold: dict, prediction: dict) -> dict:
    source = gold['source_text']
    if not source or prediction.get('source_text', source) != source:
        raise ValueError('标准和预测必须使用同一份非空 source_text')
    roles = {c['id']: c['name'] for c in prediction.get('characters', [])}
    aliases = alias_index(gold)
    ids = defaultdict(set)
    assigned_ids = defaultdict(set)
    for role_id, name in roles.items():
        if name not in ('旁白', '未知'):
            ids[aliases.get(name, name)].add(role_id)
    covers = [[] for _ in source]
    out_of_bounds = raw_mismatches = 0
    for item in prediction['segments']:
        start, end = item['start'], item['end']
        if not (0 <= start < end <= len(source)):
            out_of_bounds += 1
            continue
        if item.get('raw_text') != source[start:end]:
            raw_mismatches += 1
        for index in range(start, end):
            covers[index].append(item)
    dialogue = [s for s in gold['segments'] if s['type'] == 'dialogue' and s['speaker'] != '未知']
    correct = literal = automatic = automatic_correct = automatic_literal = emotion_correct = delivered = 0
    for expected in dialogue:
        start, end = expected['start'], expected['end']
        if not (0 <= start < end <= len(source)):
            raise ValueError('金标准片段范围无效')
        positions = covers[start:end]
        complete = all(len(items) == 1 for items in positions)
        observed = [items[0] for items in positions] if complete else []
        speech = complete and all(s['type'] == 'dialogue' for s in observed)
        names = {roles.get(s['character_id']) if 'character_id' in s else s.get('speaker') for s in observed}
        target = expected['speaker']
        if speech:
            assigned_ids[aliases.get(target, target)].update(
                s['character_id'] for s in observed if roles.get(s.get('character_id')) not in (None, '未知', '旁白'))
        exact = speech and names == {target}
        speaker_ok = speech and {aliases.get(n, n) for n in names} == {aliases.get(target, target)}
        auto = (speech and names.isdisjoint({None, '', '未知', '旁白', '未定义'})
                and all(s.get('needs_review') is False for s in observed))
        delivered += bool(speech)
        literal += bool(exact)
        automatic_literal += bool(auto and exact)
        correct += bool(speaker_ok)
        automatic += bool(auto)
        automatic_correct += bool(auto and speaker_ok)
        emotion_correct += bool(speech and all(s.get('emotion') == expected['emotion'] for s in observed))
    def ratio(count, total):
        return round(count / total, 6) if total else None
    common = {
        'source_characters': len(source), 'text_coverage': ratio(sum(bool(items) for items in covers), len(source)),
        'duplicate_characters': sum(len(items) > 1 for items in covers),
        'out_of_bounds_segments': out_of_bounds, 'raw_text_mismatches': raw_mismatches,
        'gold_dialogue_count': len(dialogue), 'automatic_count': automatic,
        'automatic_coverage': ratio(automatic, len(dialogue)),
        'emotion_accuracy': ratio(emotion_correct, len(dialogue)),
    }
    def view(matches, auto_matches):
        return common | {'speaker_correct': matches, 'speaker_accuracy': ratio(matches, len(dialogue)),
                         'automatic_speaker_accuracy': ratio(auto_matches, automatic)}
    return {
        'literal': view(literal, automatic_literal), 'identity': view(correct, automatic_correct),
        'delivery': {'delivered_dialogue_count': delivered, 'dialogue_coverage': ratio(delivered, len(dialogue)),
                     'delivered_speaker_accuracy': ratio(correct, delivered),
                     'delivered_emotion_accuracy': ratio(emotion_correct, delivered),
                     'duplicate_role_ids': {n: sorted(v) for n, v in ids.items() if len(v) > 1},
                     'speaker_id_conflicts': {n: sorted(v) for n, v in assigned_ids.items() if len(v) > 1}},
    }


def evaluate(gold: dict, prediction: dict) -> dict:
    views = evaluate_views(gold, prediction)
    return views['identity'] | views['delivery'] | {
        'literal_speaker_correct': views['literal']['speaker_correct'],
        'literal_speaker_accuracy': views['literal']['speaker_accuracy'],
        'literal_automatic_speaker_accuracy': views['literal']['automatic_speaker_accuracy'],
    }


def main():
    parser = argparse.ArgumentParser(description='评估剧本原文覆盖、角色归属与情绪')
    parser.add_argument('--gold', required=True)
    parser.add_argument('--prediction', required=True)
    parser.add_argument('--output')
    args = parser.parse_args()
    read = lambda name: json.loads(Path(name).read_text(encoding='utf-8-sig'))
    report = json.dumps(evaluate(read(args.gold), read(args.prediction)), ensure_ascii=False, indent=2)
    print(report)
    if args.output:
        Path(args.output).write_text(report + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
