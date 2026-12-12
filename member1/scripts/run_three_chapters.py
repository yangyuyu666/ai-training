"""三章顺序实测。输出位于本地 data/three_chapters，复用单项目跨章上下文。"""
import argparse
import hashlib
from pathlib import Path
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app
from app.llm import PROMPT_VERSION
from scripts.run_xiyou import checked, Gateway, Trace, save, load

SOURCE = Path('data/three_chapters')
BASE = SOURCE / PROMPT_VERSION
EMOTIONS = Path('samples/three_chapters/emotions.json')


def digest(t):
    return hashlib.sha256(t.encode()).hexdigest()


class Audit(Gateway):
    def analyze(self,payload,validate):
        units=payload['units']
        entry=dict(chapter=self.transport.section,first=units[0]['unit_id'],last=units[-1]['unit_id'],
                   known=[{k:c[k] for k in ('key','name','aliases')} for c in payload['known_characters']],
                   summaries=[(s['title'],digest(s['summary'])) for s in payload['previous_chapters']],
                   batch_summary=bool(payload['previous_summary']),
                   before=len(payload['context_before']),after=len(payload['context_after']))
        path=BASE/'context.json'
        events=load(path) if path.exists() else []
        events.append(entry)
        save(path,events)
        return super().analyze(payload,validate)


def run():
    BASE.mkdir(parents=True, exist_ok=True)
    st=Settings(database_url=f'sqlite:///{BASE.as_posix()}/db.sqlite',upload_dir=str(BASE/'uploads'))
    trace=Trace(BASE/'trace.json')
    if trace.events or (BASE/'db.sqlite').exists():
        raise SystemExit('本批已有记录，拒绝重复计费')
    raw=(SOURCE/'book.txt').read_bytes()
    ref=load(SOURCE/'reference.json')
    if hashlib.sha256(raw).hexdigest()!=ref['source_sha256']:
        raise ValueError('输入指纹不一致')
    manifest=dict(model=st.llm_model,prompt=PROMPT_VERSION,source=ref['source_sha256'],
                  reference=hashlib.sha256((SOURCE/'reference.json').read_bytes()).hexdigest(),
                  emotions=hashlib.sha256(EMOTIONS.read_bytes()).hexdigest())
    baseline=load(SOURCE/'run.json')
    if any(manifest[k]!=baseline[k] for k in ('source','reference','model')):
        raise ValueError('与上轮模型、原文或标注不一致')
    if load(EMOTIONS)['reference_sha256']!=manifest['reference']:
        raise ValueError('情绪表与发言标注不匹配')
    save(BASE/'run.json',manifest)
    print(manifest,flush=True)
    with TestClient(create_app(st,Audit(st,transport=trace))) as client:
        project=checked(client.post('/projects/import-file',files={'file':('sample.txt',raw,'text/plain')}))
        prefix='/projects/'+project['id']
        assert len(project['chapters'])==3 and checked(client.get(prefix))['source_text']==raw.decode()
        for number,c in enumerate(project['chapters'],1):
            trace.section=number
            uri='/chapters/'+c['id']
            res=client.post(uri+'/analyze',json={'expected_version':0})
            script=checked(client.get(uri+'/script'))
            people=checked(client.get(prefix+'/characters'))
            save(BASE/f'chapter{number}.json',dict(chapter=c,script=script,characters=people,http=res.status_code))
            print(number,res.status_code,script['status'],len(script['segments']),len(people),flush=True)
            if not res.is_success and res.json()['error']['code']!='LLM_INVALID_OUTPUT':
                raise SystemExit('模型服务异常，停止后续请求')
        for n,c in enumerate(project['chapters'],1):
            assert checked(client.get('/chapters/'+c['id']+'/script'))==load(BASE/f'chapter{n}.json')['script']


if __name__=='__main__':
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('--live',action='store_true',required=True,help='真实测试会消耗千问额度')
    args.parse_args()
    run()
