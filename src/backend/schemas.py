
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class HomeResponse(BaseModel):
    message: str
    status: str


class HealthResponse(BaseModel):
    status: str


class QueryRequest(BaseModel):
    # The account comes from the signed session cookie, never from the body.
    # A "user_id" sent by a client is ignored.
    question: str = Field(min_length=3, max_length=1000)
    purpose: Literal["academic", "research", "general"]
    knowledge_scope: list[
        Annotated[str, Field(min_length=1, max_length=64)]
    ] | None = Field(default=None, max_length=10)
    # Optional. When present, the question and its answer are saved to this conversation (which must be yours),
    # and a short or referring follow-up is understood in the light of your earlier questions in it.
    conversation_id: UUID | None = None

    @field_validator("question", mode="before")
    @classmethod
    def strip_text(cls, value):
        if isinstance(value, str):
            return value.strip()
        return value


class QueryResponse(BaseModel):
    status: Literal["answered", "refused", "needs_review"]
    answer: str | None = None
    citations: list = Field(default_factory=list)
    refusal_reason: str | None = None
    error_code: str | None = None
    model: str | None = None
    trace_id: UUID
