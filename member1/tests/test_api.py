import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.main import create_app
from app.models import Character, Project


def import_book(client, text='第一章 出发\n张三说：“走吧。”\n第二章 归来\n老张说：“到了。”'):
    response = client.post('/projects/import', json={'title': '测试小说', 'text': text})
    assert response.status_code == 201, response.text
    return response.json()


def analyze(client, chapter_id, version=0, force=False):
    return client.post(f'/chapters/{chapter_id}/analyze', json={'expected_version': version, 'force': force})


def test_import_upload_and_text_positions(environment):
    client, _, _ = environment
    text = '\r\n第一章 开始\r\n张三：“你好。”\r\n第二章 结束\r\n完。'
    response = client.post('/projects/import-file', files={'file': ('小说.txt', text.encode('gb18030'), 'text/plain')})
    assert response.status_code == 201
    book = response.json()
    assert client.get(f'/projects/{book["id"]}').json()['source_text'] == text
    chapters = client.get(f'/projects/{book["id"]}/chapters').json()
    assert ''.join(client.get(f'/chapters/{c["id"]}').json()['text'] for c in chapters) == text
    assert client.post('/projects/import-file', files={'file': ('x.exe', b'abc')}).status_code == 422
    assert client.post('/projects/import', json={'title': '  ', 'text': 'abc'}).status_code == 422


def test_analysis_cross_chapter_memory_aliases_and_model_metadata(environment):
    client, provider, _ = environment
    book = import_book(client)
    first, second = book['chapters']
    response = analyze(client, first['id'])
    assert response.status_code == 200, response.text
    script = response.json()
    assert script['script_version'] == 1 and script['status'] == 'ready'
    assert ''.join(s['raw_text'] for s in script['segments']) == client.get(f'/chapters/{first["id"]}').json()['text']
    assert script['analysis_meta']['usage']['total_tokens'] == 150
    assert analyze(client, second['id']).status_code == 200
    people = client.get(f'/projects/{book["id"]}/characters').json()
    roles = [p for p in people if p['kind'] == 'person']
    assert len(roles) == 1 and set(roles[0]['aliases']) == {'老张', '张队长'}
    payload = json.loads(json.loads(provider.calls[-1].content)['messages'][1]['content'])
    assert payload['previous_chapters'][0]['summary']
    assert any(c['key'] == roles[0]['id'] for c in payload['known_characters'])
    assert client.get(f'/chapters/{first["id"]}/history').json()[0]['action'] == 'analyze'


def test_edits_versions_and_invalidated_ids(environment):
    client, _, _ = environment
    book = import_book(client)
    chapter_id = book['chapters'][0]['id']
    script = analyze(client, chapter_id).json()
    segment = next(s for s in script['segments'] if s['type'] == 'dialogue')
    response = client.patch(f'/segments/{segment["id"]}', json={
        'expected_script_version': 1, 'emotion': 'angry', 'instruction': '生气地说'})
    assert response.status_code == 200, response.text
    assert response.json()['changed_segment_ids'] == [segment['id']]
    assert response.json()['script_version'] == 2
    assert client.patch(f'/segments/{segment["id"]}', json={
        'expected_script_version': 1, 'emotion': 'happy'}).status_code == 409
    assert analyze(client, chapter_id, version=2).status_code == 409
    assert client.get(f'/chapters/{chapter_id}/changes?since_version=1').json()['changed_segment_ids'] == [segment['id']]
    regenerated = analyze(client, chapter_id, version=2, force=True)
    assert regenerated.status_code == 200, regenerated.text
    changes = client.get(f'/chapters/{chapter_id}/changes?since_version=2').json()
    assert segment['id'] in changes['invalidated_segment_ids']
    assert set(changes['changed_segment_ids']) == {s['id'] for s in regenerated.json()['segments']}
    assert client.get(f'/chapters/{chapter_id}/changes?since_version=999').status_code == 422


@pytest.mark.parametrize('mode', ['invalid', 'missing', 'duplicate', 'truncated', 'busy', 'network'])
def test_failed_reanalysis_preserves_script_and_releases_lock(environment, mode):
    client, provider, app = environment
    book = import_book(client)
    chapter_id = book['chapters'][0]['id']
    previous = analyze(client, chapter_id).json()
    provider.mode = mode
    before = len(provider.calls)
    response = analyze(client, chapter_id, 1, True)
    assert response.status_code == 502, response.text
    assert len(provider.calls) - before == 2
    current = client.get(f'/chapters/{chapter_id}/script').json()
    assert current['script_version'] == 1 and current['status'] == 'failed'
    assert current['segments'] == previous['segments']
    with app.state.factory() as session:
        assert session.get(Project, book['id']).analysis_token is None
    provider.mode = 'ok'
    assert analyze(client, chapter_id, 1, True).status_code == 200


def test_auth_failure_not_retried_or_leaked(environment):
    client, provider, _ = environment
    chapter_id = import_book(client)['chapters'][0]['id']
    provider.mode = 'auth'
    response = analyze(client, chapter_id)
    assert response.status_code == 502 and len(provider.calls) == 1
    assert 'secret-provider-detail' not in response.text and 'test-only-key' not in response.text


def test_unknown_speaker_always_requires_review(environment):
    client, provider, _ = environment
    chapter_id = import_book(client)['chapters'][0]['id']
    provider.mode = 'unknown'
    script = analyze(client, chapter_id).json()
    dialogue = next(s for s in script['segments'] if s['type'] == 'dialogue')
    assert dialogue['needs_review'] is True
    updated = client.patch(f'/segments/{dialogue["id"]}', json={
        'expected_script_version': 1, 'needs_review': False})
    assert updated.json()['segment']['needs_review'] is True


def test_text_edit_keeps_source_and_manual_type_correction_invalidates_audio(environment):
    client, _, _ = environment
    book = import_book(client)
    chapter_id = book['chapters'][0]['id']
    script = analyze(client, chapter_id).json()
    dialogue = next(s for s in script['segments'] if s['type'] == 'dialogue')
    response = client.patch(f'/segments/{dialogue["id"]}', json={
        'expected_script_version': 1, 'text': '现在出发。'})
    assert response.status_code == 200
    edited = response.json()['segment']
    assert edited['raw_text'] == dialogue['raw_text']
    assert (edited['start'], edited['end']) == (dialogue['start'], dialogue['end'])
    assert edited['text'] == '现在出发。' and response.json()['changed_segment_ids'] == [dialogue['id']]
    people = client.get(f'/projects/{book["id"]}/characters').json()
    narrator = next(p for p in people if p['kind'] == 'narrator')
    corrected = client.patch(f'/segments/{dialogue["id"]}', json={
        'expected_script_version': 2, 'type': 'narration', 'character_id': narrator['id']})
    assert corrected.status_code == 200 and corrected.json()['segment']['type'] == 'narration'
    skipped = client.patch(f'/segments/{dialogue["id"]}', json={'expected_script_version': 3, 'text': ''})
    assert skipped.status_code == 200 and skipped.json()['segment']['speakable'] is False
    assert client.get(f'/projects/{book["id"]}').json()['source_text'].startswith('第一章 出发')


def test_read_only_review_change_does_not_request_audio_regeneration(environment):
    client, _, _ = environment
    book = import_book(client)
    chapter_id = book['chapters'][0]['id']
    segment = analyze(client, chapter_id).json()['segments'][0]
    response = client.patch(f'/segments/{segment["id"]}', json={
        'expected_script_version': 1, 'needs_review': True, 'review_reason': '请核对标题'})
    assert response.json()['script_version'] == 2
    assert response.json()['changed_segment_ids'] == []
    repeated = client.patch(f'/segments/{segment["id"]}', json={
        'expected_script_version': 2, 'needs_review': True, 'review_reason': '请核对标题'})
    assert repeated.json()['script_version'] == 2


def test_later_batch_failure_discards_all_new_roles_and_segments(environment):
    client, provider, _ = environment
    book = import_book(client, text='张三说：“你好。”\n' * 180)
    def fail_second_batch():
        if len(provider.calls) >= 2:
            provider.mode = 'invalid'
    provider.hook = fail_second_batch
    response = analyze(client, book['chapters'][0]['id'])
    assert response.status_code == 502
    script = client.get(f'/chapters/{book["chapters"][0]["id"]}/script').json()
    assert script['segments'] == [] and script['script_version'] == 0
    assert len(client.get(f'/projects/{book["id"]}/characters').json()) == 2


def test_cross_project_roles_alias_conflicts_and_character_version(environment):
    client, _, _ = environment
    first, second = import_book(client), import_book(client)
    role = client.post(f'/projects/{first["id"]}/characters', json={'name': '李四', 'aliases': ['小李']}).json()
    collision = client.post(f'/projects/{first["id"]}/characters', json={'name': '小李'})
    assert collision.status_code == 409
    updated = client.patch(f'/characters/{role["id"]}', json={'expected_version': 1, 'description': '同伴'})
    assert updated.status_code == 200 and updated.json()['aliases'] == ['小李']
    assert client.patch(f'/characters/{role["id"]}', json={'expected_version': 1, 'name': '李五'}).status_code == 409
    assert client.patch(f'/characters/{role["id"]}', json={'expected_version': 2, 'aliases': [' ']}).status_code == 422
    script = analyze(client, second['chapters'][0]['id']).json()
    dialogue = next(s for s in script['segments'] if s['type'] == 'dialogue')
    response = client.patch(f'/segments/{dialogue["id"]}', json={
        'expected_script_version': 1, 'character_id': role['id']})
    assert response.status_code == 422


def test_project_cannot_be_edited_while_analysis_runs(environment):
    client, provider, _ = environment
    book = import_book(client)
    results = []
    provider.hook = lambda: results.append(client.post(f'/projects/{book["id"]}/characters', json={'name': '李四'}).status_code)
    assert analyze(client, book['chapters'][0]['id']).status_code == 200
    assert results == [409]


def test_multi_batch_context_does_not_duplicate_units(environment):
    client, provider, _ = environment
    book = import_book(client, text=('张三说：“你好。”\n' * 180))
    script = analyze(client, book['chapters'][0]['id']).json()
    assert script['status'] == 'ready', script
    assert script['analysis_meta']['batch_count'] > 1
    assert len([s for s in script['segments'] if s['type'] == 'dialogue']) == 180
    assert ''.join(s['raw_text'] for s in script['segments']) == '张三说：“你好。”\n' * 180
    ids = [u['unit_id'] for call in provider.calls
           for u in json.loads(json.loads(call.content)['messages'][1]['content'])['units']]
    assert len(ids) == len(set(ids))


def test_first_failure_leaves_no_model_created_characters(environment):
    client, provider, app = environment
    book = import_book(client)
    provider.mode = 'missing'
    assert analyze(client, book['chapters'][0]['id']).status_code == 502
    with app.state.factory() as session:
        assert len(session.scalars(select(Character).where(Character.project_id == book['id'])).all()) == 2


def test_startup_recovers_interrupted_analysis_and_no_key_is_required_for_import(tmp_path):
    settings = Settings(_env_file=None, llm_api_key='', database_url=f'sqlite:///{(tmp_path / "db.sqlite").as_posix()}',
                        upload_dir=str(tmp_path / 'uploads'))
    app = create_app(settings)
    with TestClient(app) as client:
        book = import_book(client)
        assert client.get('/health').json()['llm_configured'] is False
        assert analyze(client, book['chapters'][0]['id']).status_code == 503
        with app.state.factory.begin() as session:
            session.get(Project, book['id']).analysis_token = 'crashed'
            from app.models import Chapter
            session.get(Chapter, book['chapters'][0]['id']).status = 'analyzing'
    with TestClient(create_app(settings)) as client:
        assert client.get(f'/chapters/{book["chapters"][0]["id"]}').json()['status'] == 'failed'
        assert client.post(f'/projects/{book["id"]}/characters', json={'name': '李四'}).status_code == 201
