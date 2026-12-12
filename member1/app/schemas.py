from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


Emotion = Literal['neutral', 'happy', 'sad', 'angry', 'fearful', 'surprised']


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class TextImport(StrictModel):
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=5_000_000)

    @field_validator('title', 'text')
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError('不能只包含空白字符')
        return value


class AnalyzeRequest(StrictModel):
    expected_version: int = Field(ge=0)
    force: bool = False


class SegmentPatch(StrictModel):
    expected_script_version: int = Field(ge=1)
    text: str | None = Field(default=None, max_length=2000)
    type: Literal['narration', 'dialogue'] | None = None
    character_id: str | None = None
    emotion: Emotion | None = None
    intensity: float | None = Field(default=None, ge=0, le=1)
    instruction: str | None = Field(default=None, max_length=200)
    needs_review: bool | None = None
    review_reason: str | None = Field(default=None, max_length=300)


class CharacterCreate(StrictModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default='', max_length=1000)
    aliases: list[str] = Field(default_factory=list, max_length=50)

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('姓名不能为空')
        return value

    @field_validator('aliases')
    @classmethod
    def clean_aliases(cls, values):
        cleaned = list(dict.fromkeys(v.strip() for v in values))
        if any(not v or len(v) > 80 for v in cleaned):
            raise ValueError('别名长度必须为 1—80 个字符')
        return cleaned


class CharacterPatch(StrictModel):
    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=1000)
    aliases: list[str] | None = Field(default=None, max_length=50)


class ModelCharacter(StrictModel):
    key: str = Field(min_length=1, max_length=80)
    # 结构化输出按字段顺序生成，先理清本体和化身，再填写稳定的角色名。
    description: str = Field(default='', max_length=1000)
    name: str = Field(min_length=1, max_length=80)
    aliases: list[str] = Field(default_factory=list, max_length=30)


class ModelAnnotation(StrictModel):
    unit_id: int = Field(ge=0, strict=True)
    character_key: str = Field(min_length=1, max_length=80)
    emotion: Emotion
    intensity: float = Field(ge=0, le=1)
    instruction: str = Field(max_length=200)
    needs_review: bool = Field(strict=True)
    review_reason: str = Field(default='', max_length=300)


class ModelOutput(StrictModel):
    characters: list[ModelCharacter] = Field(max_length=100)
    annotations: list[ModelAnnotation] = Field(max_length=200)
    summary: str = Field(max_length=1500)
