"""离线重现第二节的三次冲突。只在内存中试验候选规则，不修改业务程序或测试库。"""
from dataclasses import replace
from pathlib import Path
import re
from types import SimpleNamespace

from app.analysis import Registry
from app.llm import InvalidModelOutput
from app.schemas import ModelOutput
from app.text import split_chapters, split_units
from scripts.score_xiyou import read, write


def candidate(unit, annotation):
    # 限于短词、无句读、明确被模型判作旁白且主动要求复核的情况。
    if (unit.type == 'dialogue' and annotation.character_key == 'narrator'
            and annotation.needs_review and annotation.review_reason.strip()
            and re.fullmatch(r'[\u4e00-\u9fff]{2,8}', unit.text)):
        return replace(unit, type='narration')
    return unit


def validate(registry, output, units):
    try:
        registry.plan(output, units)
        return '通过'
    except InvalidModelOutput as exc:
        return str(exc)


def replay(directory):
    project = read(directory / 'prediction.json')
    trace = read(directory / 'trace.json')
    first = ModelOutput.model_validate_json(trace[0]['content'])
    # 还原第一节结束时的角色及别名，保留服务实际分配的 UUID。取自模型输出和存库结果。
    allowed = {c.name for c in first.characters}
    people = [SimpleNamespace(**c) for c in project['characters'] if c['kind'] != 'person' or c['name'] in allowed]
    aliases = [SimpleNamespace(character_id=c.id, name=a) for c in people for a in c.aliases]
    registry = Registry(people, aliases)
    source = project['source_text']
    sections = split_chapters(source)
    results = []
    for i, event in enumerate(trace, 1):
        output = ModelOutput.model_validate_json(event['content'])
        section = sections[event['section'] - 1]
        units = split_units(source[section['start']:section['end']], section['start'], classify_quotes=False)
        ann = {a.unit_id: a for a in output.annotations}
        trial = [candidate(u, ann[u.unit_id]) for u in units]
        row = {'request': i, 'section': event['section'],
               'changed': [u.raw_text for u, v in zip(units, trial) if u != v]}
        if event['section'] == 2:
            row.update(original=validate(registry, output, units), trial=validate(registry, output, trial))
        results.append(row)
    return results


if __name__ == '__main__':
    path = Path('reports/xiyouji/baseline')
    result = replay(path)
    write(path / 'replay.json', result)
    for item in result:
        print(item)
