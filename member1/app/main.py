from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, Query, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from pydantic import ValidationError

from app.analysis import acquire_project, analyze_chapter, release_project, script_dict, segment_dict
from app.config import Settings, get_settings
from app.db import Base, make_database
from app.docs import install_chinese_docs
from app.errors import AppError
from app.llm import LLMGateway
from app.models import Character, CharacterAlias, Chapter, Project, Revision, Segment, new_id
from app.schemas import AnalyzeRequest, CharacterCreate, CharacterPatch, SegmentPatch, TextImport
from app.text import decode_txt, split_chapters


def require(session, model, identifier):
    item = session.get(model, identifier)
    if item is None:
        raise AppError(404, 'NOT_FOUND', '请求的数据不存在')
    return item


def character_dict(session, person):
    aliases = session.scalars(select(CharacterAlias.name).where(
        CharacterAlias.character_id == person.id).order_by(CharacterAlias.name)).all()
    return {'id': person.id, 'project_id': person.project_id, 'name': person.name,
            'description': person.description, 'kind': person.kind, 'aliases': list(aliases), 'version': person.version}


def chapter_dict(chapter):
    return {key: getattr(chapter, key) for key in (
        'id', 'project_id', 'ordinal', 'title', 'start', 'end', 'status', 'error', 'script_version', 'summary'
    )}


def validate_names(session, project_id, name, aliases, exclude=None):
    if name in aliases:
        raise AppError(422, 'INVALID_ALIAS', '别名不能和正式姓名相同')
    used_names = {c.name for c in session.scalars(select(Character).where(
        Character.project_id == project_id, Character.id != exclude))}
    used_names.update(a.name for a in session.scalars(select(CharacterAlias).where(
        CharacterAlias.project_id == project_id, CharacterAlias.character_id != exclude)))
    if used_names.intersection([name, *aliases]):
        raise AppError(409, 'CHARACTER_NAME_CONFLICT', '姓名或别名已属于其他角色，请人工核对，系统不会自动合并')


def create_app(settings: Settings | None = None, gateway=None) -> FastAPI:
    settings = settings or get_settings()
    engine, factory = make_database(settings.database_url)

    @asynccontextmanager
    async def lifespan(app):
        Base.metadata.create_all(engine)
        Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
        # 单进程部署：上次异常退出留下的分析状态必须显式失败，旧剧本仍保留。
        with factory.begin() as session:
            session.execute(update(Chapter).where(Chapter.status == 'analyzing').values(
                status='failed', error='服务在分析期间重启，请重新提交分析'))
            session.execute(update(Project).values(analysis_token=None))
        yield
        engine.dispose()

    app = FastAPI(title='小说处理与剧本后端（A 模块）', version='0.1.0', lifespan=lifespan, docs_url=None, redoc_url=None,
                  description='小说导入、章节分析、角色管理和剧本修正；通过云端 API 使用文字模型。')
    app.state.factory = factory
    app.state.gateway = gateway or LLMGateway(settings)
    app.state.settings = settings
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                       allow_methods=['GET', 'POST', 'PATCH'], allow_headers=['Content-Type'])

    @app.exception_handler(AppError)
    async def app_error(_, exc):
        return JSONResponse(status_code=exc.status, content={'error': {'code': exc.code, 'message': exc.message}})

    @app.exception_handler(IntegrityError)
    async def integrity_error(_, exc):
        return JSONResponse(status_code=409, content={'error': {
            'code': 'DATA_CONFLICT', 'message': '数据发生冲突，请刷新后重试'}})

    @app.exception_handler(RequestValidationError)
    async def validation_error(_, exc):
        return JSONResponse(status_code=422, content={'error': {
            'code': 'VALIDATION_ERROR', 'message': '请求参数不符合要求',
            'details': [{'loc': list(e['loc']), 'message': e['msg'], 'type': e['type']} for e in exc.errors()]}})

    @app.get('/health', tags=['服务'])
    def health():
        with factory() as session:
            session.execute(select(1))
        return {'status': 'ok', 'llm_configured': bool(settings.llm_api_key.strip()),
                'llm_model': settings.llm_model, 'version': '0.1.0'}

    def import_project(title, text, encoding, original_bytes=None):
        if len(text.encode('utf-8')) > settings.max_upload_bytes:
            raise AppError(413, 'TEXT_TOO_LARGE', '文本超过 10 MiB 限制，请拆分后导入')
        if not title.strip() or len(title.strip()) > 200 or not text.strip() or '\x00' in text:
            raise AppError(422, 'INVALID_TEXT', '小说名称或文本无效')
        project_id = new_id()
        file_path = None
        if original_bytes is not None:
            file_path = Path(settings.upload_dir) / f'{project_id}.txt'
            file_path.write_bytes(original_bytes)
        try:
            with factory.begin() as session:
                project = Project(id=project_id, title=title.strip(), source_text=text, source_encoding=encoding,
                                  original_file=str(file_path) if file_path else None)
                session.add(project)
                session.flush()
                for kind, name in [('narrator', '旁白'), ('unknown', '未知')]:
                    session.add(Character(project_id=project_id, name=name, kind=kind))
                chapters = []
                for ordinal, item in enumerate(split_chapters(text), 1):
                    chapter = Chapter(project_id=project_id, ordinal=ordinal, **item)
                    session.add(chapter)
                    chapters.append(chapter)
                session.flush()
                return {'id': project.id, 'title': project.title, 'source_encoding': encoding,
                        'character_count': len(text), 'chapters': [chapter_dict(c) for c in chapters]}
        except Exception:
            if file_path:
                file_path.unlink(missing_ok=True)
            raise

    @app.post('/projects/import', status_code=201, tags=['小说'])
    def import_text(body: TextImport):
        """导入粘贴文本；不修改换行符或空白，位置按 source_text 字符计算。"""
        return import_project(body.title, body.text, 'unicode')

    @app.post('/projects/import-file', status_code=201, tags=['小说'])
    def import_file(file: UploadFile = File(...), title: str | None = Form(default=None, max_length=200)):
        """上传 TXT，支持 UTF-8、GB18030 和带 BOM 的 UTF-16。"""
        try:
            if not file.filename or not file.filename.lower().endswith('.txt'):
                raise AppError(422, 'INVALID_FILE', '请上传 .txt 文件')
            content = file.file.read(settings.max_upload_bytes + 1)
            if len(content) > settings.max_upload_bytes:
                raise AppError(413, 'FILE_TOO_LARGE', '上传文件超过 10 MiB 限制')
            try:
                text, encoding = decode_txt(content)
            except ValueError as exc:
                raise AppError(422, 'INVALID_ENCODING', str(exc)) from None
            return import_project(title if title is not None else Path(file.filename).stem, text, encoding, content)
        finally:
            file.file.close()

    @app.get('/projects', tags=['小说'])
    def list_projects(offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
        with factory() as session:
            projects = session.scalars(select(Project).order_by(Project.created_at.desc()).offset(offset).limit(limit))
            return [{'id': p.id, 'title': p.title, 'created_at': p.created_at,
                     'source_encoding': p.source_encoding, 'character_count': len(p.source_text)} for p in projects]

    @app.get('/projects/{project_id}', tags=['小说'])
    def get_project(project_id: str):
        with factory() as session:
            p = require(session, Project, project_id)
            return {'id': p.id, 'title': p.title, 'source_text': p.source_text,
                    'source_encoding': p.source_encoding, 'created_at': p.created_at}

    @app.get('/projects/{project_id}/chapters', tags=['章节'])
    def list_chapters(project_id: str):
        with factory() as session:
            require(session, Project, project_id)
            return [chapter_dict(c) for c in session.scalars(select(Chapter).where(
                Chapter.project_id == project_id).order_by(Chapter.ordinal))]

    @app.get('/chapters/{chapter_id}', tags=['章节'])
    def get_chapter(chapter_id: str):
        with factory() as session:
            c = require(session, Chapter, chapter_id)
            p = require(session, Project, c.project_id)
            return chapter_dict(c) | {'text': p.source_text[c.start:c.end]}

    @app.post('/chapters/{chapter_id}/analyze', tags=['剧本'])
    def analyze(chapter_id: str, body: AnalyzeRequest):
        """同步分析整章；允许 GET 轮询章节状态。每项目一次分析，失败保留旧剧本。"""
        return analyze_chapter(factory, app.state.gateway, settings, chapter_id, body.expected_version, body.force)

    @app.get('/chapters/{chapter_id}/script', tags=['剧本'])
    def get_script(chapter_id: str):
        with factory() as session:
            return script_dict(session, require(session, Chapter, chapter_id))

    @app.patch('/segments/{segment_id}', tags=['剧本'])
    def patch_segment(segment_id: str, body: SegmentPatch):
        fields = body.model_dump(exclude_unset=True, exclude={'expected_script_version'})
        if not fields or any(value is None for value in fields.values()):
            raise AppError(422, 'INVALID_PATCH', '请提交至少一个非空的可修改字段')
        with factory.begin() as session:
            segment = require(session, Segment, segment_id)
            chapter = require(session, Chapter, segment.chapter_id)
            token = new_id()
            acquire_project(session, chapter.project_id, token)
            session.refresh(chapter)
            session.refresh(segment)
            if chapter.script_version != body.expected_script_version:
                raise AppError(409, 'VERSION_CONFLICT', '剧本版本已更新，请刷新后修改')
            if 'character_id' in fields:
                person = require(session, Character, fields['character_id'])
                if person.project_id != chapter.project_id:
                    raise AppError(422, 'CROSS_PROJECT_CHARACTER', '不能使用其他项目的角色')
            effective_person = require(session, Character, fields.get('character_id', segment.character_id))
            effective_type = fields.get('type', segment.type)
            if (effective_type == 'narration' and effective_person.kind != 'narrator') or (
                    effective_type == 'dialogue' and effective_person.kind == 'narrator'):
                raise AppError(422, 'INVALID_CHARACTER_TYPE', '请同时设置相匹配的片段类型和角色')
            if effective_person.kind == 'unknown':
                fields['needs_review'] = True
                fields['review_reason'] = fields.get('review_reason') or '说话人尚未确定'
            changed = {key: value for key, value in fields.items() if getattr(segment, key) != value}
            if not changed:
                release_project(session, chapter.project_id, token)
                return {'script_version': chapter.script_version, 'changed_segment_ids': [],
                        'segment': segment_dict(segment)}
            before = segment_dict(segment)
            for key, value in changed.items():
                setattr(segment, key, value)
            segment.version += 1
            segment.annotation_source = 'human'
            chapter.script_version += 1
            chapter.summary = ''  # 角色修正后旧摘要可能有误，后续章节不再使用它。
            audio_fields = {'text', 'type', 'character_id', 'emotion', 'intensity', 'instruction'}
            affected = [segment.id] if audio_fields.intersection(changed) else []
            session.add(Revision(chapter_id=chapter.id, script_version=chapter.script_version,
                                 action='edit_segment', before=before, after=segment_dict(segment),
                                 changed_segment_ids=affected, invalidated_segment_ids=[]))
            release_project(session, chapter.project_id, token)
            return {'script_version': chapter.script_version, 'changed_segment_ids': affected,
                    'segment': segment_dict(segment)}

    @app.get('/projects/{project_id}/characters', tags=['角色'])
    def list_characters(project_id: str):
        with factory() as session:
            require(session, Project, project_id)
            return [character_dict(session, c) for c in session.scalars(select(Character).where(
                Character.project_id == project_id).order_by(Character.kind, Character.name))]

    @app.post('/projects/{project_id}/characters', status_code=201, tags=['角色'])
    def create_character(project_id: str, body: CharacterCreate):
        with factory.begin() as session:
            token = new_id()
            acquire_project(session, project_id, token)
            validate_names(session, project_id, body.name, body.aliases)
            person = Character(project_id=project_id, name=body.name, description=body.description)
            session.add(person)
            session.flush()
            for alias in body.aliases:
                session.add(CharacterAlias(project_id=project_id, character_id=person.id, name=alias))
            session.flush()
            release_project(session, project_id, token)
            return character_dict(session, person)

    @app.patch('/characters/{character_id}', tags=['角色'])
    def patch_character(character_id: str, body: CharacterPatch):
        updates = body.model_dump(exclude_unset=True, exclude={'expected_version'})
        if not updates or any(value is None for value in updates.values()):
            raise AppError(422, 'INVALID_PATCH', '请提交至少一个非空字段')
        with factory.begin() as session:
            person = require(session, Character, character_id)
            token = new_id()
            acquire_project(session, person.project_id, token)
            session.refresh(person)
            if person.kind != 'person':
                raise AppError(422, 'RESERVED_CHARACTER', '系统旁白和未知角色不可修改')
            if person.version != body.expected_version:
                raise AppError(409, 'VERSION_CONFLICT', '角色版本已变化，请刷新后重试')
            old = character_dict(session, person)
            try:
                merged = CharacterCreate.model_validate({k: updates.get(k, old[k]) for k in ('name', 'description', 'aliases')})
            except ValidationError:
                raise AppError(422, 'INVALID_CHARACTER', '姓名或别名格式无效，请检查是否为空或超过长度限制') from None
            validate_names(session, person.project_id, merged.name, merged.aliases, exclude=person.id)
            if any(old[k] != getattr(merged, k) for k in ('name', 'description', 'aliases')):
                person.name, person.description = merged.name, merged.description
                person.version += 1
                current_aliases = session.scalars(select(CharacterAlias).where(CharacterAlias.character_id == person.id)).all()
                for alias in current_aliases:
                    session.delete(alias)
                session.flush()
                for alias in merged.aliases:
                    session.add(CharacterAlias(project_id=person.project_id, character_id=person.id, name=alias))
                session.flush()
            release_project(session, person.project_id, token)
            return character_dict(session, person)

    @app.get('/chapters/{chapter_id}/changes', tags=['剧本'])
    def changes(chapter_id: str, since_version: int = Query(0, ge=0)):
        """给 B：返回指定版本之后的待重算和废弃 ID，A 不提交配音任务。"""
        with factory() as session:
            chapter = require(session, Chapter, chapter_id)
            if since_version > chapter.script_version:
                raise AppError(422, 'INVALID_VERSION', '查询版本不能大于当前版本')
            revisions = session.scalars(select(Revision).where(
                Revision.chapter_id == chapter_id, Revision.script_version > since_version).order_by(Revision.script_version)).all()
            invalidated = set(i for r in revisions for i in r.invalidated_segment_ids)
            changed = set(i for r in revisions for i in r.changed_segment_ids) - invalidated
            return {'chapter_id': chapter_id, 'script_version': chapter.script_version,
                    'changed_segment_ids': sorted(changed), 'invalidated_segment_ids': sorted(invalidated)}

    @app.get('/chapters/{chapter_id}/history', tags=['剧本'])
    def history(chapter_id: str, offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100)):
        with factory() as session:
            require(session, Chapter, chapter_id)
            revisions = session.scalars(select(Revision).where(Revision.chapter_id == chapter_id)
                                       .order_by(Revision.script_version.desc()).offset(offset).limit(limit))
            return [{k: getattr(r, k) for k in ('id', 'script_version', 'action', 'before', 'after',
                                               'changed_segment_ids', 'invalidated_segment_ids', 'created_at')} for r in revisions]

    install_chinese_docs(app)
    return app


app = create_app()
