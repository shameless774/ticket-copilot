"""统一 Pydantic 数据模型：所有接口入参校验与 LLM 输出校验契约。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TicketCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(..., min_length=1, max_length=100)
    customer: str = Field(..., min_length=1, max_length=60)
    priority: int = Field(default=3, ge=1, le=5)
    category: Literal["bug", "data_issue", "feature", "other"] = "other"


class RawTicketRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    raw_text: str = Field(..., min_length=1, description="客户发来的原始非结构化描述")


class ExtractedTicket(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(..., min_length=1, max_length=100)
    customer: str = Field(default="unknown", min_length=1, max_length=60)
    priority: int = Field(default=3, ge=1, le=5)
    category: Literal["bug", "data_issue", "feature", "other"] = "other"


class AskRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(..., min_length=1)
    user_role: str = Field(..., min_length=1, description="support / finance / engineering / admin")


class AgentChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    message: str = Field(..., min_length=1)
