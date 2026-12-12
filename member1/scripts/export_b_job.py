"""从 A 读一章剧本并生成 B 的 POST /jobs 请求文件，不提交任务。"""
import argparse
import json
import re
from pathlib import Path

import httpx


def build_job(script, characters):
    if script['status'] != 'ready' or script['script_version'] < 1:
        raise ValueError('剧本未就绪，请检查分析状态')
    kinds = {c['id']: c['kind'] for c in characters}
    segments = []
    seen = set()
    for source in sorted(script['segments'], key=lambda s: s['ordinal']):
        if not source['speakable'] or not source['text'].strip():
            continue
        sid = source['id']
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', sid) or sid.casefold() in seen:
            raise ValueError(f'片段 ID 不符合 B 的约定或重复，{sid}')
        seen.add(sid.casefold())
        expected = 'narrator' if source['type']=='narration' else 'person'
        if kinds.get(source['character_id']) != expected:
            raise ValueError(f'请在 A 核对片段 {sid} 的角色后再导出')
        item = {key:source[key] for key in ('character_id','text','emotion','intensity')}
        item['segment_id'] = sid
        if source['instruction'].strip():
            item['delivery'] = {'instruction':source['instruction']}
        segments.append(item)
    if not segments:
        raise ValueError('没有可朗读的片段')
    return dict(project_id=script['project_id'], script_version=script['script_version'],
                require_review=True, segments=segments)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('chapter_id')
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--output', type=Path, default=Path('data/b-job.json'))
    args = parser.parse_args()
    if not re.fullmatch('[a-f0-9]{32}', args.chapter_id):
        parser.error('请提供 A 的真实章节 ID')
    with httpx.Client(base_url=args.base_url, timeout=30) as client:
        script = client.get(f'/chapters/{args.chapter_id}/script').raise_for_status().json()
        people = client.get(f"/projects/{script['project_id']}/characters").raise_for_status().json()
    try:
        job = build_job(script, people)
    except ValueError as error:
        parser.error(str(error))
    pending = [s['id'] for s in script['segments'] if s['speakable'] and s['needs_review']]
    if pending:
        print('以下片段仍建议在 A 中人工复核', *pending)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(job,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f"已导出第 {job['script_version']} 版，共 {len(job['segments'])} 段，未提交 B。{args.output}")


if __name__=='__main__':
    main()
