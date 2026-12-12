import json
from datetime import datetime, timezone

from sqlalchemy import delete, select, update

from app.errors import AppError
from app.llm import InvalidModelOutput, PROMPT_VERSION
from app.models import Character, CharacterAlias, Chapter, Project, Revision, Segment, new_id
from app.schemas import ModelOutput
from app.text import NON_SPEECH, batches, split_units


GENERIC_ALIASES = {'他', '她', '它', '我', '你', '您', '我们', '他们', '她们', '队长', '师父', '老师', '先生', '女士'}


def resolve_role(key, name, aliases, keys, names, people):
    """同一项目内只以已知 ID、已登记名称或明确回指原主名的声明作为合并依据。"""
    target = keys.get(key) or names.get(name)
    matches = {names[a] for a in aliases if a in names}
    if target:
        matches.add(target)
    if name in names:
        matches.add(names[name])
    if len(matches) > 1:
        raise InvalidModelOutput('姓名或别名指向多个角色')
    if not matches:
        return None
    target, = matches
    person = people[target]
    if person['kind'] != 'person':
        raise InvalidModelOutput('不能将人物合并到旁白或未知角色')
    if name not in names:
        # 只命中旧绰号可能是重名。必须有原主名佐证，不能覆盖人工维护的主名。
        if (person['name'] not in aliases or person['name'] in GENERIC_ALIASES
                or name in GENERIC_ALIASES):
            raise InvalidModelOutput('新姓名缺少已有角色主名佐证')
    return target


class AttributionConflict(InvalidModelOutput):
    """片段和角色均有效，但模型将对白与旁白混淆。"""


def contextual_key(unit, annotation, keys, people):
    """局部处理有明确文本证据的冲突，未知角色和格式错误仍需正常校验。"""
    key = annotation.character_key
    if key not in keys:
        raise InvalidModelOutput('角色未定义')
    kind = people[keys[key]]['kind']
    if (unit.quote_hint in NON_SPEECH or unit.quote_hint == 'term') and kind != 'narrator':
        return 'narrator', '引号语境与模型归属不一致，暂按旁白处理，请确认'
    if unit.quote_hint == 'message' and kind == 'narrator':
        return 'unknown', '消息的发送人不明确，请核对'
    if unit.type == 'narration' and kind != 'narrator':
        if (annotation.needs_review and any(word in annotation.review_reason
                for word in ('内心独白','心理活动','心理描写','内心活动','心声','间接引语'))):
            return 'narrator', '叙述中包含人物心理活动，仍按旁白保存，请确认'
        raise AttributionConflict(f'片段 {unit.unit_id} 为旁白，必须使用 narrator')
    if unit.type == 'dialogue' and kind == 'narrator':
        if not (unit.quote_hint == 'ambiguous' and annotation.needs_review and annotation.review_reason.strip()):
            raise AttributionConflict(f'片段 {unit.unit_id} 为对白，请指定人物或 unknown')
    return key, ''


def resolve_batch(units, by_id, keys, people, names):
    """只修复少量类型冲突。缺号、未知 key 和身份冲突仍由严格校验拒绝。"""
    result = {}
    conflicts = 0
    for unit in units:
        a = by_id[unit.unit_id]
        if unit.quote_hint == 'channel':
            if a.character_key not in keys:
                raise InvalidModelOutput('角色未定义')
            sender = unit.speaker_hint.removeprefix('账号：')
            cid = names.get(sender)
            if not cid and sender not in GENERIC_ALIASES:
                cid = new_id()
                people[cid] = dict(key=cid, name=sender, description='频道发言账号', kind='person', aliases=[])
                names[sender] = keys[cid] = cid
            if not cid or people[cid]['kind'] != 'person' or sender in GENERIC_ALIASES:
                cid = keys['unknown']
            reason = '' if keys[a.character_key] == cid else '模型归属与频道署名不一致，已按署名处理，请核对'
            result[unit.unit_id] = cid, reason
            continue
        try:
            key, reason = contextual_key(unit, a, keys, people)
        except AttributionConflict:
            conflicts += 1
            if len(units) < 2 or conflicts > max(1, len(units) // 10):
                raise
            if unit.type == 'narration':
                key, reason = 'narrator', '模型将叙述归给人物，暂按旁白保存，请核对'
            else:
                key, reason = 'unknown', '模型将对白归给旁白，发言人待确认'
        result[unit.unit_id] = keys[key], reason
    return result


class Registry:
    """分析期间的内存角色草稿；整章成功后才一起入库，失败不污染角色表。"""
    def __init__(self, people, aliases):
        self.people = {c.id: {'key': c.id, 'name': c.name, 'description': c.description,
                              'kind': c.kind, 'aliases': []} for c in people}
        self.names = {c.name: c.id for c in people}
        self.keys = {c.id: c.id for c in people}
        self.keys.update({c.kind: c.id for c in people if c.kind != 'person'})
        for alias in aliases:
            self.names[alias.name] = alias.character_id
            self.people[alias.character_id]['aliases'].append(alias.name)

    def context(self):
        return list(self.people.values())

    def plan(self, output: ModelOutput, units):
        people = json.loads(json.dumps(self.people, ensure_ascii=False))
        names = dict(self.names)
        keys = {key: key for key in self.people}
        keys.update({p['kind']: key for key, p in self.people.items() if p['kind'] != 'person'})
        seen = set()
        for role in output.characters:
            key, name = role.key.strip(), role.name.strip()
            if not key or not name or key in seen or key in ('narrator', 'unknown'):
                raise InvalidModelOutput('角色 key 或姓名无效')
            seen.add(key)
            aliases = list(dict.fromkeys(a.strip() for a in role.aliases))
            if any(not a or len(a) > 80 for a in aliases):
                raise InvalidModelOutput('别名无效')
            aliases = [a for a in aliases if a not in GENERIC_ALIASES]
            target = resolve_role(key, name, aliases, keys, names, people)
            if target is None:
                target = new_id()
                people[target] = {'key': target, 'name': name, 'description': role.description,
                                  'kind': 'person', 'aliases': []}
                names[name] = target
            keys[key] = target
            keys[target] = target
            for alias in [name, *aliases]:
                if alias == people[target]['name']:
                    continue
                if alias in names and names[alias] != target:
                    raise InvalidModelOutput('别名指向多个角色')
                names[alias] = target
                if alias not in people[target]['aliases']:
                    people[target]['aliases'].append(alias)
        by_id = {a.unit_id: a for a in output.annotations}
        if len(by_id) != len(output.annotations) or set(by_id) != {u.unit_id for u in units}:
            raise InvalidModelOutput(
                f'片段编号缺失、重复或越界，要求 {len(units)} 条，实际 {len(output.annotations)} 条，每个编号均须出现一次')
        resolved = resolve_batch(units, by_id, keys, people, names)
        return people, names, keys, resolved

    def apply(self, output, units):
        self.people, self.names, self.keys, resolved = self.plan(output, units)
        return resolved


def segment_dict(segment):
    return {key: getattr(segment, key) for key in (
        'id', 'chapter_id', 'ordinal', 'start', 'end', 'raw_text', 'text', 'type', 'character_id',
        'emotion', 'intensity', 'instruction', 'needs_review', 'review_reason', 'annotation_source', 'version'
    )} | {'speakable': bool(segment.text.strip())}


def script_dict(session, chapter):
    segments = session.scalars(select(Segment).where(Segment.chapter_id == chapter.id).order_by(Segment.ordinal)).all()
    return {'chapter_id': chapter.id, 'project_id': chapter.project_id,
            'script_version': chapter.script_version, 'status': chapter.status,
            'error': chapter.error, 'summary': chapter.summary, 'analysis_meta': chapter.analysis_meta,
            'segments': [segment_dict(s) for s in segments]}


def acquire_project(session, project_id, token):
    count = session.execute(update(Project).where(Project.id == project_id, Project.analysis_token.is_(None))
                            .values(analysis_token=token)).rowcount
    if not count:
        if session.get(Project, project_id) is None:
            raise AppError(404, 'NOT_FOUND', '项目不存在')
        raise AppError(409, 'PROJECT_BUSY', '本项目正在分析其他章节或保存修改，请稍后重试')


def release_project(session, project_id, token):
    session.execute(update(Project).where(Project.id == project_id, Project.analysis_token == token)
                    .values(analysis_token=None))


def analyze_chapter(factory, gateway, settings, chapter_id, expected_version, force=False):
    gateway.require_configured()
    token = new_id()
    with factory.begin() as session:
        chapter = session.get(Chapter, chapter_id)
        if not chapter:
            raise AppError(404, 'NOT_FOUND', '章节不存在')
        project_id = chapter.project_id
        acquire_project(session, project_id, token)
        session.refresh(chapter)
        if chapter.script_version != expected_version:
            raise AppError(409, 'VERSION_CONFLICT', '剧本版本已变化，请刷新后重试')
        if chapter.script_version and not force:
            raise AppError(409, 'SCRIPT_EXISTS', '已有剧本；重新分析会替换人工修改，请明确设置 force=true')
        project = session.get(Project, project_id)
        source, title, start, end = project.source_text, chapter.title, chapter.start, chapter.end
        people = session.scalars(select(Character).where(Character.project_id == project_id)).all()
        aliases = session.scalars(select(CharacterAlias).where(CharacterAlias.project_id == project_id)).all()
        registry = Registry(people, aliases)
        earlier = session.scalars(select(Chapter).where(
            Chapter.project_id == project_id, Chapter.ordinal < chapter.ordinal,
            Chapter.script_version > 0).order_by(Chapter.ordinal.desc()).limit(3)).all()
        summaries = [{'title': c.title, 'summary': c.summary} for c in reversed(earlier)]
        chapter.status, chapter.error = 'analyzing', None
    started = datetime.now(timezone.utc)
    try:
        units = split_units(source[start:end], start)
        summary = ''
        annotations = []
        usage = {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0}
        requests = 0
        batch_count = 0
        local_conflicts = {}
        scopes = {}
        for batch in batches(units, settings.analysis_batch_chars):
            payload = {
                'chapter_title': title, 'known_characters': registry.context(),
                'previous_chapters': summaries, 'previous_summary': summary,
                'context_before': source[max(0, batch[0].start - 500):batch[0].start],
                'context_after': source[batch[-1].end:min(len(source), batch[-1].end + 500)],
                'units': [u.prompt_dict() for u in batch],
                'annotation_count': len(batch), 'first_unit_id': batch[0].unit_id,
                'last_unit_id': batch[-1].unit_id,
            }
            output, meta = gateway.analyze(payload, lambda out: registry.plan(out, batch))
            resolved = registry.apply(output, batch)
            summary = output.summary
            for annotation in output.annotations:
                unit = units[annotation.unit_id]
                cid, reason = resolved[unit.unit_id]
                if reason:
                    local_conflicts[unit.unit_id] = reason
                if unit.speaker_hint and unit.quote_hint != 'channel' and registry.people[cid]['kind'] == 'person':
                    scopes.setdefault(cid, set()).add(unit.speaker_hint.split('：')[0])
                annotations.append((annotation, cid))
            for key in usage:
                usage[key] += meta['usage'].get(key, 0)
            requests += meta['requests']
            batch_count += 1
        mapped = {annotation.unit_id: (annotation, character_id) for annotation, character_id in annotations}
        if set(mapped) != {u.unit_id for u in units}:
            raise AppError(502, 'LLM_INVALID_OUTPUT', '分析片段覆盖校验失败，未保存结果')
        with factory.begin() as session:
            chapter = session.get(Chapter, chapter_id)
            project = session.get(Project, project_id)
            if project.analysis_token != token or chapter.script_version != expected_version:
                raise AppError(409, 'VERSION_CONFLICT', '分析期间数据发生变化，未覆盖已有剧本')
            old = session.scalars(select(Segment).where(Segment.chapter_id == chapter_id).order_by(Segment.ordinal)).all()
            before = {'summary': chapter.summary, 'segments': [segment_dict(s) for s in old]}
            old_ids = [s.id for s in old]
            existing = {c.id: c for c in session.scalars(select(Character).where(Character.project_id == project_id))}
            old_aliases = {a.name for a in session.scalars(select(CharacterAlias).where(CharacterAlias.project_id == project_id))}
            for role_id, person in registry.people.items():
                if role_id not in existing:
                    session.add(Character(id=role_id, project_id=project_id, name=person['name'],
                                          description=person['description'], kind=person['kind']))
            session.flush()
            alias_changed = set()
            for role_id, person in registry.people.items():
                for alias in person['aliases']:
                    if alias not in old_aliases and alias != person['name']:
                        session.add(CharacterAlias(project_id=project_id, character_id=role_id, name=alias))
                        old_aliases.add(alias)
                        if role_id in existing:
                            alias_changed.add(role_id)
            for role_id in alias_changed:
                existing[role_id].version += 1
            session.execute(delete(Segment).where(Segment.chapter_id == chapter_id))
            added = []
            reviewed_quotes = 0
            for unit in units:
                annotation, character_id = mapped[unit.unit_id]
                kind = registry.people[character_id]['kind']
                unknown = kind == 'unknown'
                quoted_term = kind == 'narrator' and unit.quote_hint is not None
                reasons = [annotation.review_reason] if annotation.review_reason else []
                local = local_conflicts.get(unit.unit_id)
                mixed = len(scopes.get(character_id, ())) > 1
                if local:
                    reasons.insert(0, local)
                if mixed:
                    reasons.insert(0, '同一角色同时关联了群体和单独发言者，请核对角色归属')
                if quoted_term:
                    reviewed_quotes += 1
                    if not annotation.review_reason.strip():
                        reasons.append('引号内短语按旁白处理，请确认是否为名称或术语')
                if unknown:
                    reasons.append('说话人尚未确定')
                if unit.unbalanced:
                    reasons.append('引号未闭合，请人工检查片段边界')
                segment = Segment(
                    id=new_id(), chapter_id=chapter_id, ordinal=unit.unit_id + 1, start=unit.start, end=unit.end,
                    raw_text=unit.raw_text, text=unit.text,
                    type='narration' if kind == 'narrator' else 'dialogue', character_id=character_id,
                    emotion=annotation.emotion, intensity=annotation.intensity, instruction=annotation.instruction,
                    needs_review=annotation.needs_review or unknown or unit.unbalanced or quoted_term or mixed or bool(local),
                    review_reason='；'.join(dict.fromkeys(reasons))[:300], annotation_source='llm', version=1,
                )
                session.add(segment)
                added.append(segment)
            chapter.script_version += 1
            chapter.summary, chapter.status, chapter.error = summary, 'ready', None
            chapter.analysis_meta = {
                'model': settings.llm_model, 'prompt_version': PROMPT_VERSION, 'batch_count': batch_count,
                'response_format': settings.llm_response_format if settings.llm_json_mode else None,
                'enable_thinking': settings.llm_enable_thinking,
                'requests': requests, 'usage': usage,
                'quoted_terms_for_review': reviewed_quotes,
                'context_conflicts': len(local_conflicts),
                'mixed_speaker_ids': [cid for cid, seen in scopes.items() if len(seen) > 1],
                'elapsed_seconds': round((datetime.now(timezone.utc) - started).total_seconds(), 3),
            }
            session.add(Revision(chapter_id=chapter_id, script_version=chapter.script_version,
                                 action='reanalyze' if old_ids else 'analyze', before=before,
                                 after={'summary': summary, 'segments': [segment_dict(s) for s in added]},
                                 changed_segment_ids=[s.id for s in added], invalidated_segment_ids=old_ids))
            release_project(session, project_id, token)
            session.flush()
            return script_dict(session, chapter)
    except Exception as exc:
        message = exc.message if isinstance(exc, AppError) else '分析未完成，原剧本已保留，请重试'
        with factory.begin() as session:
            project = session.get(Project, project_id)
            if project and project.analysis_token == token:
                chapter = session.get(Chapter, chapter_id)
                chapter.status, chapter.error = 'failed', message
                release_project(session, project_id, token)
        raise
