import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.llm import LLMGateway
from app.main import create_app


class FakeProvider:
    """确定性模型替身，只在测试里使用，不宣称能判断真实小说角色。"""
    def __init__(self):
        self.calls = []
        self.mode = 'ok'
        self.hook = None

    def __call__(self, request):
        self.calls.append(request)
        if self.hook:
            self.hook()
        if self.mode == 'auth':
            return httpx.Response(401, json={'error': 'secret-provider-detail'})
        if self.mode == 'busy':
            return httpx.Response(429, json={})
        if self.mode == 'network':
            raise httpx.ReadTimeout('test', request=request)
        if self.mode == 'invalid':
            return httpx.Response(200, json={'choices': [{'message': {'content': '{}'}, 'finish_reason': 'stop'}]})
        payload = json.loads(json.loads(request.content)['messages'][1]['content'])
        existing = next((c for c in payload['known_characters'] if c['name'] == '张三'), None)
        key = existing['key'] if existing else 'new_1'
        output = {
            'characters': [] if existing else [{'key': key, 'name': '张三', 'description': '队长', 'aliases': ['老张', '张队长']}],
            'annotations': [
                {'unit_id': u['unit_id'], 'character_key': 'narrator' if u['type'] == 'narration' else key,
                 'emotion': 'neutral', 'intensity': 0.0, 'instruction': '自然朗读',
                 'needs_review': False, 'review_reason': ''} for u in payload['units']
            ],
            'summary': '张三与同伴交谈。',
        }
        if self.mode == 'missing':
            output['annotations'] = output['annotations'][:-1]
        if self.mode == 'unknown':
            for annotation in output['annotations']:
                if annotation['character_key'] != 'narrator':
                    annotation['character_key'] = 'unknown'
        if self.mode == 'duplicate':
            output['annotations'].append(output['annotations'][0])
        if self.mode == 'truncated':
            reason = 'length'
        else:
            reason = 'stop'
        return httpx.Response(200, json={
            'choices': [{'message': {'content': json.dumps(output, ensure_ascii=False)}, 'finish_reason': reason}],
            'usage': {'prompt_tokens': 100, 'completion_tokens': 50, 'total_tokens': 150},
        })


@pytest.fixture
def environment(tmp_path):
    settings = Settings(_env_file=None, database_url=f'sqlite:///{(tmp_path / "test.db").as_posix()}',
                        upload_dir=str(tmp_path / 'uploads'), llm_api_key='test-only-key',
                        llm_base_url='https://example.test/v1', llm_max_retries=1,
                        analysis_batch_chars=500)
    provider = FakeProvider()
    gateway = LLMGateway(settings, transport=httpx.MockTransport(provider), sleep=lambda _: None)
    app = create_app(settings, gateway=gateway)
    with TestClient(app) as client:
        yield client, provider, app
