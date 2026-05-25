from __future__ import annotations

from pydantic import BaseModel, Field
from typing import Optional


class ExtractionRequest(BaseModel):
    url: str = Field(..., description="小红书笔记链接")


class TokenInput(BaseModel):
    token: str = Field(..., description="Just One API Token")


class ProxyInput(BaseModel):
    proxy_url: str = Field("", description="HTTP 代理地址")


class DeepSeekKeyInput(BaseModel):
    key: str = Field(..., description="DeepSeek API Key")


class LoginInput(BaseModel):
    username: str
    password: str


class PasswordInput(BaseModel):
    username: str
    old_password: str
    new_password: str


class OptimizeRequest(BaseModel):
    note_id: str
    source_title: str = ""
    source_content: str = ""
    note_topics: list[str] = []
    ai_keywords: list[str] = []
    user_keywords: list[str] = []


class ScriptAnalysisRequest(BaseModel):
    note_id: str
    title: str = ""
    content: str = ""
    video_transcript: str = ""


class NoteData(BaseModel):
    id: Optional[int] = None
    note_id: str = ""
    note_url: str = ""
    blogger_name: str = ""
    note_title: str = ""
    note_content: str = ""
    video_transcript: str = ""
    topics: list = []
    publish_time: str = ""
    like_count: int = 0
    favorite_count: int = 0
    share_count: int = 0
    comment_count: int = 0
    impression_count: int = 0
    note_type: str = ""
    cover_url: str = ""
    extraction_method: str = ""
    last_extracted_at: str = ""
    success: bool = False
    error_message: str = ""
    created_at: str = ""
