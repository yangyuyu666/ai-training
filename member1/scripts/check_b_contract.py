"""在小组仓库内用 B 自带的模拟合成器校验请求、版本与缓存。不连接线上服务。"""
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((ROOT / 'demo' / name).read_bytes())


def wait_for(client, route, expected):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        job = client.get(route).raise_for_status().json()
        if job['state'] == expected:
            return job
        if job['state'] == 'failed':
            raise RuntimeError(job['error'])
        time.sleep(0.05)
    raise TimeoutError(expected)


def main():
    backend = ROOT.parent / 'member2'
    if sys.platform != 'win32' or not (backend/'voice_backend/test_service.py').is_file():
        raise SystemExit('请在 Windows 的小组仓库 member1 目录运行，旁边需要 B 的 member2')
    sys.path.insert(0, str(backend))
    from voice_backend import service
    from voice_backend.test_service import FixtureSynthesizer

    scene = read('scene.json')
    previous = None
    with tempfile.TemporaryDirectory() as tmp, \
            patch.object(service, 'DATA', Path(tmp)), \
            patch.object(service, 'MODEL', Path(tmp)/'mock-model'), \
            patch.object(service, 'PROFILES', backend/'voice_backend/profiles.example.json'), \
            patch.object(service, 'SegmentSynthesizer', FixtureSynthesizer), \
            TestClient(service.app) as client:
        for role in scene['roles']:
            path = f"/projects/{scene['project_id']}/bindings/{role['character_id']}"
            client.put(path, json={'voice_id':role['voice_id']}).raise_for_status()
        for version in (1, 2):
            body = read(f'job-v{version}.json')
            response = client.post('/jobs', json=body)
            assert response.status_code == 202, response.text
            jid = response.json()['job_id']
            assert jid != previous and client.post('/jobs',json=body).json()['job_id'] == jid
            previous = jid
            route = '/jobs/' + jid
            job = wait_for(client,route,'awaiting_review')
            assert len(job['segments']) == len(body['segments']) == 4
            hits = []
            for pos, row in enumerate(job['segments']):
                data = row['candidates'][0]
                source = body['segments'][pos]
                assert row['position'] == pos and data['script_version'] == version
                assert all(data[k]==source[k] for k in ('segment_id','character_id','text'))
                expected_hit = version == 2 and source['segment_id'] not in scene['changed_segment_ids']
                assert data['cache_hit'] == expected_hit
                hits.append(data['cache_hit'])
                client.post(f'{route}/segments/{pos}/review/0',json={'action':'accept'}).raise_for_status()
            wait_for(client,route,'completed')
            print(f'v{version}  HTTP 202  缓存命中 {hits}  已模拟审核通过')


if __name__ == '__main__':
    main()
