from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')

    llm_api_key: str = ''
    llm_base_url: str = 'https://dashscope.aliyuncs.com/compatible-mode/v1'
    llm_model: str = 'qwen4-max'
    llm_timeout_seconds: float = Field(default=90, ge=1, le=600)
    llm_max_retries: int = Field(default=2, ge=0, le=3)
    llm_json_mode: bool = True
    llm_response_format: Literal['json_object', 'json_schema'] = 'json_schema'
    # 空值表示不向其他兼容服务发送千问专用参数。
    llm_enable_thinking: bool | None = False
    analysis_batch_chars: int = Field(default=3000, ge=500, le=12000)
    database_url: str = 'sqlite:///./data/novel.db'
    upload_dir: str = './data/uploads'
    max_upload_bytes: int = 10 * 1024 * 1024
    cors_origins: list[str] = ['http://localhost:5173', 'http://127.0.0.1:5173']

    @field_validator('llm_enable_thinking', mode='before')
    @classmethod
    def empty_thinking_is_unset(cls, value):
        return None if value == '' else value


@lru_cache
def get_settings() -> Settings:
    return Settings()
