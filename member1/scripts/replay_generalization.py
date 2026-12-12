"""仅诊断。用原来的千问回答在内存中检查两条候选规则，不改变业务切分或实际评分。"""
import re
from dataclasses import replace
from types import SimpleNamespace

from app.analysis import Registry
from app.llm import InvalidModelOutput
from app.schemas import ModelOutput
from app.text import split_units
from scripts.score_generalization import SOURCE, GOLD, OUT, read, write


def candidate(source, unit, annotation):
    if (unit.type != 'dialogue' or unit.unbalanced or not annotation.needs_review
            or not annotation.review_reason.strip() or annotation.character_key!='narrator'):
        return None
    before=source[max(0,unit.start-24):unit.start]
    after=source[unit.end:unit.end+22]
    if (len(unit.text)==1 and re.search(r'写(?:下|了)?(?:一个|个)?\s*$',before)
            and after.startswith('字')):
        return '写出的单字'
    if (re.search(r'系统(?:宣布|通知|公告|提示)[：:]\s*$',before)
            and re.fullmatch(r'[\w·]{2,12}',unit.text)
            and re.match(r'\s*(?:和|与|及)\s*[“「『"]', after)):
        return '公告中的并列账号'
    return None


def replay(k):
    d=SOURCE/k
    src=(d/'sample.txt').read_bytes().decode()
    units=split_units(src, extended=False)
    registry=Registry([SimpleNamespace(id=key+'_id',name=name,kind=key,description='')
                       for key,name in [('narrator','旁白'),('unknown','未知')]],[])
    def validate(output, batch):
        try:
            registry.plan(output,batch)
        except InvalidModelOutput as exc:
            return str(exc)
        return '通过'
    events=[]
    for n,e in enumerate(read(d/'trace.json'),1):
        output=ModelOutput.model_validate_json(e['content'])
        ann={a.unit_id:a for a in output.annotations}
        reasons={u.unit_id:candidate(src,u,ann[u.unit_id]) for u in units}
        chosen={i:v for i,v in reasons.items() if v}
        trial=[replace(u,type='narration') if u.unit_id in chosen else u for u in units]
        events.append(dict(request=n, original=validate(output,units), candidates=chosen, trial=validate(output,trial)))
    return events


if __name__=='__main__':
    results={k:replay(k) for k in read(GOLD/'manifest.json')}
    OUT.mkdir(parents=True,exist_ok=True)
    write(OUT/'diagnostics.json',results)
    print(results)
