import argparse
import json
from pathlib import Path

import httpx


def main():
    parser = argparse.ArgumentParser(description='导出项目原文、角色和剧本，用于评估及交接')
    parser.add_argument('project_id')
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--output', default='data/prediction.json')
    args = parser.parse_args()
    with httpx.Client(base_url=args.base_url, timeout=30) as client:
        def get(path):
            response = client.get(path)
            response.raise_for_status()
            return response.json()
        project = get(f'/projects/{args.project_id}')
        project['characters'] = get(f'/projects/{args.project_id}/characters')
        chapters = get(f'/projects/{args.project_id}/chapters')
        project['chapters'] = [get(f'/chapters/{c["id"]}/script') for c in chapters]
        project['segments'] = [s for c in project['chapters'] for s in c['segments']]
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'已导出至 {output}')


if __name__ == '__main__':
    main()
