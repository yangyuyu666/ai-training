"""按固定输入复测四篇小说，运行目录按提示词版本隔离。"""
import argparse
import hashlib
from pathlib import Path
from fastapi.testclient import TestClient
from app.config import Settings
from app.llm import PROMPT_VERSION
from app.main import create_app
from scripts.run_xiyou import Trace, Gateway, checked, load, save

ROOT = Path('data/generalization')
SAMPLE = Path('samples/generalization')


def check(k, lock):
    for name, path in [('source', ROOT/k/'sample.txt'), ('gold', ROOT/k/'gold.json'), ('labels', SAMPLE/f'{k}.json')]:
        if hashlib.sha256(path.read_bytes()).hexdigest() != lock[name]:
            raise ValueError('文件指纹改变，停止测试')


def run(k, lock):
    d = ROOT/PROMPT_VERSION/k
    d.mkdir(exist_ok=True, parents=True)
    if (d/'prediction.json').exists():
        if load(d/'run.json')['fingerprints'] != lock:
            raise ValueError('文件与已完成批次不符')
        print(k, '已有快照，跳过')
        return
    settings = Settings(database_url=f'sqlite:///{d.as_posix()}/isolated.db',upload_dir=str(d/'uploads'))
    old = load(ROOT/k/'run.json')
    if (old['fingerprints'] != lock or old['model'] != settings.llm_model
            or old['retries'] != settings.llm_max_retries or old['thinking'] != settings.llm_enable_thinking
            or old['response_format'] != settings.llm_response_format
            or old['batch_chars'] != settings.analysis_batch_chars):
        raise ValueError('配置或输入和基线不一致')
    trace = Trace(d/'trace.json')
    if trace.events:
        raise RuntimeError('批次已有请求记录，请检查上次运行状态，避免重复计费')
    trace.section = 1
    save(d/'run.json', dict(fingerprints=lock, prompt=PROMPT_VERSION, model=settings.llm_model,
                            retries=settings.llm_max_retries, thinking=settings.llm_enable_thinking,
                            response_format=settings.llm_response_format, batch_chars=settings.analysis_batch_chars))
    app = create_app(settings, Gateway(settings, transport=trace))
    with TestClient(app) as client:
        raw = (ROOT/k/'sample.txt').read_bytes()
        if checked(client.get('/projects')):
            raise RuntimeError('测试库不为空')
        project = checked(client.post('/projects/import-file', files={'file':('sample.txt',raw,'text/plain')}))
        chapter, = project['chapters']
        prefix = '/projects/'+project['id']
        route = '/chapters/'+chapter['id']
        data = checked(client.get(prefix))
        if data['source_text'] != raw.decode():
            raise ValueError('导入改变了原文')
        print(k, settings.llm_model, PROMPT_VERSION,len(data['source_text']),flush=True)
        res = client.post(route+'/analyze', json={'expected_version':0})
        script = checked(client.get(route+'/script'))
        data.update(characters=checked(client.get(prefix+'/characters')),segments=script.pop('segments'),
                    chapter=script,http_status=res.status_code)
        save(d/'prediction.json',data)
        print(k,script['status'],len(data['segments']),res.status_code,flush=True)
        if not res.is_success and res.json().get('error',{}).get('code') != 'LLM_INVALID_OUTPUT':
            raise SystemExit('上游调用失败，已停止后续请求')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', required=True, help='确认请求千问并消耗额度')
    parser.parse_args()
    locks = load(SAMPLE/'manifest.json')
    for key, lock in locks.items():
        check(key,lock)
    for key, lock in locks.items():
        run(key,lock)
