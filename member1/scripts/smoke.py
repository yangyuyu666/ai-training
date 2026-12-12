"""检查已启动的本机服务，不调用模型，不修改数据。"""
import argparse
import json

import httpx


def main():
    parser = argparse.ArgumentParser(description='检查本机 API 服务')
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    args = parser.parse_args()
    with httpx.Client(base_url=args.base_url, timeout=10, trust_env=False) as client:
        response = client.get('/health')
        response.raise_for_status()
        health = response.json()
        assert health['status'] == 'ok', health
        docs = client.get('/docs')
        docs.raise_for_status()
        assert 'lang="zh-CN"' in docs.text and 'id="api-console"' in docs.text
        for asset in ('docs.js', 'docs.css'):
            client.get(f'/docs-assets/{asset}').raise_for_status()
        schema = client.get('/openapi.json')
        schema.raise_for_status()
        assert '/chapters/{chapter_id}/analyze' in schema.json()['paths']
        print(json.dumps({'health': health, 'docs': docs.status_code,
                          'openapi': schema.status_code}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
