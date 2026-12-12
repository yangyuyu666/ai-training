"""用当前配置实测《西游记》。独立数据库，成功章节和已用尽重试的章节都不重复请求。"""
import argparse
import hashlib
import json
import re
import time
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.llm import InvalidModelOutput, LLMGateway, PROMPT_VERSION
from app.main import create_app


def save(path, obj):
    tmp = path.with_suffix('.tmp')
    tmp.write_bytes((json.dumps(obj, ensure_ascii=False, indent=2) + '\n').encode())
    tmp.replace(path)


def load(path):
    return json.loads(path.read_bytes())


class Trace(httpx.HTTPTransport):
    """保留服务商返回的用量、模型名和输出文本，不记录请求头、密钥或请求体。"""
    section = None

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.events = load(path) if path.exists() else []

    def handle_request(self, request):
        started = time.monotonic()
        record = {'section': self.section}
        self.events.append(record)
        try:
            response = super().handle_request(request)
            record['status'] = response.status_code
            if response.is_success:
                response.read()
                try:
                    result = response.json()
                    choice = result['choices'][0]
                    record.update(model=result.get('model'), usage=result.get('usage'),
                                  finish=choice.get('finish_reason'), content=choice['message']['content'])
                except (KeyError, TypeError, ValueError, IndexError):
                    record['error'] = '未解析出模型返回字段'
            return response
        except httpx.TransportError as exc:
            record['error'] = type(exc).__name__
            raise
        finally:
            record['seconds'] = round(time.monotonic() - started, 3)
            save(self.path, self.events)
            print({k: v for k, v in record.items() if k != 'content'}, flush=True)


class Gateway(LLMGateway):
    def analyze(self, payload, validate):
        def check(parsed):
            try:
                validate(parsed)
            except InvalidModelOutput as exc:
                self.transport.events[-1]['validation_error'] = str(exc)
                save(self.transport.path, self.transport.events)
                print('业务校验失败', str(exc), flush=True)
                raise
        return super().analyze(payload, check)


def checked(response):
    if not response.is_success:
        raise SystemExit(f'后端 HTTP {response.status_code} {response.text[:300]}')
    return response.json()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', required=True, action='store_true', help='向模型提交测试小说，会消耗 API 额度')
    parser.add_argument('--run', required=True, help='独立测试批次名，续跑沿用同一名称')
    args = parser.parse_args()
    if not re.fullmatch('[a-zA-Z0-9_-]{1,48}', args.run):
        parser.error('请使用字母、数字、下划线或连字符')
    root = Path('samples/xiyouji')
    out = Path('reports/xiyouji') / args.run
    db = Path('data/xiyouji') / args.run
    db.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    settings = Settings(database_url=f'sqlite:///{db.as_posix()}/isolated.db', upload_dir=str(db / 'uploads'))
    sample = root / '三打白骨精.txt'
    manifest = {
        'sample_sha256': hashlib.sha256(sample.read_bytes()).hexdigest(),
        'gold_sha256': hashlib.sha256((root / 'gold.json').read_bytes()).hexdigest(),
        'model': settings.llm_model, 'prompt': PROMPT_VERSION, 'batch_chars': settings.analysis_batch_chars,
        'response_format': settings.llm_response_format if settings.llm_json_mode else None,
        'enable_thinking': settings.llm_enable_thinking, 'timeout': settings.llm_timeout_seconds,
        'retries': settings.llm_max_retries,
    }
    print(manifest, flush=True)
    lock = out / 'manifest.json'
    if lock.exists() and load(lock) != manifest:
        raise SystemExit('样本、答案或配置已更改，请另选批次名')
    save(lock, manifest)
    trace = Trace(out / 'trace.json')
    gateway = Gateway(settings, transport=trace)
    with TestClient(create_app(settings, gateway)) as client:
        projects = checked(client.get('/projects'))
        if not projects:
            if trace.events or (out / 'prediction.json').exists():
                raise SystemExit('此批次已有记录但缺少数据库，请另选批次名')
            project = checked(client.post('/projects/import-file',
                                          files={'file': (sample.name, sample.read_bytes(), 'text/plain')}))
        else:
            project, = projects
        prefix = '/projects/' + project['id']
        data = checked(client.get(prefix))
        if data['source_text'] != sample.read_bytes().decode():
            raise SystemExit('原文有变化，已停止')
        chapters = checked(client.get(prefix + '/chapters'))
        if len(chapters) != 5:
            raise SystemExit('分节异常，已停止')
        scripts = []
        for chapter in chapters:
            route = '/chapters/' + chapter['id']
            trace.section = chapter['ordinal']
            if chapter['status'] == 'failed' and any(e['section'] == trace.section and e.get('validation_error')
                                                     for e in trace.events):
                print('保留校验失败现场', chapter['title'], flush=True)
            elif chapter['script_version'] == 0:
                print('分析', chapter['title'], chapter['end'] - chapter['start'], flush=True)
                response = client.post(route + '/analyze', json={'expected_version': 0})
                if response.status_code == 502 and response.json()['error']['code'] == 'LLM_INVALID_OUTPUT':
                    print('保留本节失败记录，继续分析下一节', flush=True)
                else:
                    checked(response)
            script = checked(client.get(route + '/script'))
            print('已读取', chapter['title'], len(script['segments']), '段', flush=True)
            scripts.append(script)
        data['characters'] = checked(client.get(prefix + '/characters'))
        data['chapters'] = [{key: value for key, value in s.items() if key != 'segments'} for s in scripts]
        data['segments'] = [seg for script in scripts for seg in script['segments']]
        save(out / 'prediction.json', data)
        print('已导出', out / 'prediction.json', flush=True)


if __name__ == '__main__':
    main()
