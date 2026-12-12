"""真实模型端到端检查；显式 --run 才执行，会消耗模型额度。"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx


def main():
    parser = argparse.ArgumentParser(description='用两章短篇验证真实 API、跨章角色和人工修改')
    parser.add_argument('--run', action='store_true', help='确认运行真实模型调用')
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--output', default='data/live-verification.json')
    parser.add_argument('--project-id', help='继续验证已有示例项目，仅分析尚无剧本的章节')
    args = parser.parse_args()
    if not args.run:
        parser.error('真实调用会消耗模型额度，请使用 --run 明确执行')
    source = (Path(__file__).resolve().parents[1] / 'samples' / '短篇示例.txt').read_text(encoding='utf-8')
    expected_speakers = ['张三', '李四', '张三', '李四', '张三']
    report = {'verified_at': datetime.now(timezone.utc).isoformat(), 'checks': {}, 'chapters': []}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    def save():
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    with httpx.Client(base_url=args.base_url, timeout=600, trust_env=False) as client:
        def request(method, path, expected_status=200, **kwargs):
            response = client.request(method, path, **kwargs)
            if response.status_code != expected_status:
                try:
                    code = response.json().get('error', {}).get('code', 'UNKNOWN')
                except ValueError:
                    code = 'NON_JSON_RESPONSE'
                report['failure'] = {'step': path, 'status': response.status_code, 'code': code}
                save()
                raise SystemExit(f'验证停止：HTTP {response.status_code}，错误码 {code}。检查报告：{output}')
            return response.json()

        health = request('GET', '/health')
        if not health['llm_configured']:
            raise SystemExit('运行中的服务未读取到密钥，请重启服务后再验证')
        report['model'] = health['llm_model']
        if args.project_id:
            project = request('GET', f'/projects/{args.project_id}')
            if project['source_text'] != source:
                raise SystemExit('继续验证仅支持内容与内置示例完全一致的项目')
            project['chapters'] = request('GET', f'/projects/{args.project_id}/chapters')
        else:
            project = request('POST', '/projects/import', 201,
                              json={'title': '真实千问接入验证（两章短篇）', 'text': source})
        report['project_id'] = project['id']
        save()
        scripts = []
        for chapter in project['chapters']:
            if args.project_id and chapter['script_version'] > 0:
                script = request('GET', f'/chapters/{chapter["id"]}/script')
                if script['analysis_meta'].get('model') != report['model']:
                    raise SystemExit('已有章节使用其他模型，请新建示例项目验证')
            else:
                script = request('POST', f'/chapters/{chapter["id"]}/analyze',
                                 json={'expected_version': 0, 'force': False})
            scripts.append(script)
            report['chapters'].append({
                'chapter_id': chapter['id'], 'title': chapter['title'],
                'segment_count': len(script['segments']), 'analysis_meta': script['analysis_meta'],
            })
            save()
        people = request('GET', f'/projects/{project["id"]}/characters')
        by_id = {p['id']: p for p in people}
        segments = [s for script in scripts for s in script['segments']]
        dialogue = [s for s in segments if s['type'] == 'dialogue']
        actual_speakers = [by_id[s['character_id']]['name'] for s in dialogue]
        report['checks']['source_preserved'] = ''.join(s['raw_text'] for s in segments) == source
        report['checks']['source_positions'] = all(source[s['start']:s['end']] == s['raw_text'] for s in segments)
        report['checks']['expected_speakers'] = actual_speakers == expected_speakers
        report['checks']['one_zhang_san_across_chapters'] = len({
            s['character_id'] for s in dialogue if by_id[s['character_id']]['name'] == '张三'
        }) == 1 and all(any(by_id[s['character_id']]['name'] == '张三'
                           for s in script['segments'] if s['type'] == 'dialogue') for script in scripts)
        report['dialogue'] = [{'text': s['text'], 'speaker': by_id[s['character_id']]['name'],
                               'emotion': s['emotion'], 'needs_review': s['needs_review']} for s in dialogue]
        report['characters'] = people
        if dialogue:
            original = dialogue[0]
            parent = next(s for s in scripts if s['chapter_id'] == original['chapter_id'])
            version = parent['script_version']
            instruction = '生气地质问，重读“才”字。'
            if instruction == original['instruction']:
                instruction = '愤怒地质问，语速稍快。'
            edited = request('PATCH', f'/segments/{original["id"]}', json={
                'expected_script_version': version, 'instruction': instruction})
            report['checks']['manual_edit'] = (edited['script_version'] == version + 1
                                                and edited['segment']['annotation_source'] == 'human')
            conflict = client.patch(f'/segments/{original["id"]}', json={
                'expected_script_version': version, 'instruction': '旧版本的修改'})
            report['checks']['version_conflict'] = (conflict.status_code == 409
                and conflict.json().get('error', {}).get('code') == 'VERSION_CONFLICT')
            changes = request('GET', f'/chapters/{parent["chapter_id"]}/changes', params={'since_version': version})
            report['checks']['changed_segment_ids'] = changes['changed_segment_ids'] == [original['id']]
            restored = request('PATCH', f'/segments/{original["id"]}', json={
                'expected_script_version': edited['script_version'], 'instruction': original['instruction']})
            report['checks']['restored_original_instruction'] = restored['segment']['instruction'] == original['instruction']
        report['reported_total_tokens'] = sum(s['analysis_meta']['usage']['total_tokens'] for s in scripts)
        report['passed'] = bool(report['checks']) and all(report['checks'].values())
        save()
        print(json.dumps({'passed': report['passed'], 'model': report['model'], 'project_id': project['id'],
                          'checks': report['checks'], 'reported_total_tokens': report['reported_total_tokens'],
                          'report': str(output)}, ensure_ascii=False, indent=2))
        if not report['passed']:
            raise SystemExit(1)


if __name__ == '__main__':
    main()
