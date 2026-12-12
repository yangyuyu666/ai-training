from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import ForeignKey, Index, JSON, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def new_id() -> str:
    return uuid4().hex


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Project(Base):
    __tablename__ = 'projects'
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    title: Mapped[str]
    source_text: Mapped[str]
    source_encoding: Mapped[str]
    original_file: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=now)
    # 每项目仅允许一个章节分析或写入操作；不持有数据库事务等待云端响应。
    analysis_token: Mapped[str | None]


class Chapter(Base):
    __tablename__ = 'chapters'
    __table_args__ = (UniqueConstraint('project_id', 'ordinal'),)
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey('projects.id'), index=True)
    ordinal: Mapped[int]
    title: Mapped[str]
    start: Mapped[int]
    end: Mapped[int]
    status: Mapped[str] = mapped_column(default='pending')
    error: Mapped[str | None]
    summary: Mapped[str] = mapped_column(default='')
    script_version: Mapped[int] = mapped_column(default=0)
    analysis_meta: Mapped[dict] = mapped_column(JSON, default=dict)


class Character(Base):
    __tablename__ = 'characters'
    __table_args__ = (UniqueConstraint('project_id', 'name'),)
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey('projects.id'), index=True)
    name: Mapped[str]
    description: Mapped[str] = mapped_column(default='')
    kind: Mapped[str] = mapped_column(default='person')
    version: Mapped[int] = mapped_column(default=1)


class CharacterAlias(Base):
    __tablename__ = 'character_aliases'
    __table_args__ = (UniqueConstraint('project_id', 'name'),)
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey('projects.id'), index=True)
    character_id: Mapped[str] = mapped_column(ForeignKey('characters.id'), index=True)
    name: Mapped[str]


class Segment(Base):
    __tablename__ = 'segments'
    __table_args__ = (UniqueConstraint('chapter_id', 'ordinal'), Index('ix_segment_character', 'character_id'))
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    chapter_id: Mapped[str] = mapped_column(ForeignKey('chapters.id'), index=True)
    ordinal: Mapped[int]
    start: Mapped[int]
    end: Mapped[int]
    raw_text: Mapped[str]
    text: Mapped[str]
    type: Mapped[str]
    character_id: Mapped[str] = mapped_column(ForeignKey('characters.id'))
    emotion: Mapped[str]
    intensity: Mapped[float]
    instruction: Mapped[str]
    needs_review: Mapped[bool]
    review_reason: Mapped[str]
    annotation_source: Mapped[str] = mapped_column(default='llm')
    version: Mapped[int] = mapped_column(default=1)


class Revision(Base):
    __tablename__ = 'revisions'
    id: Mapped[str] = mapped_column(primary_key=True, default=new_id)
    chapter_id: Mapped[str] = mapped_column(ForeignKey('chapters.id'), index=True)
    script_version: Mapped[int]
    action: Mapped[str]
    before: Mapped[dict] = mapped_column(JSON, default=dict)
    after: Mapped[dict] = mapped_column(JSON, default=dict)
    changed_segment_ids: Mapped[list] = mapped_column(JSON, default=list)
    invalidated_segment_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[str] = mapped_column(default=now)
