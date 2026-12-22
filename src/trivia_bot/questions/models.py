"""Typed copies of trivia_service's QuestionResponse and JobResponse."""

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class QuestionType(StrEnum):
    """The four types trivia_service stores."""

    MULTIPLE_CHOICE = "multiple_choice"
    TRUE_FALSE = "true_false"
    FILL_IN_BLANK = "fill_in_blank"
    SHORT_ANSWER = "short_answer"


class JobStatus(StrEnum):
    """Where a generate job is."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


AttemptOutcome = Literal[
    "generation_failed",
    "invalid",
    "fact_check_error",
    "fact_check_failed",
    "duplicate",
    "persisted",
]


class Attempt(BaseModel):
    """One candidate a generate job tried, as trivia_service records it."""

    generator_provider: str
    verifier_provider: str
    question_text: str | None = None
    outcome: AttemptOutcome
    detail: str
    question_id: int | None = None


class QuestionResponse(BaseModel):
    """One stored question, matching trivia_service/app/schemas/generation.py."""

    id: int
    type: QuestionType
    category: str
    difficulty: str
    question_text: str
    correct_answer: str
    choices: list[str] | None
    generator_provider: str
    verifier_provider: str
    fact_check_notes: str
    created_at: datetime


class JobResponse(BaseModel):
    """One generate job, matching trivia_service/app/schemas/generation.py."""

    id: int
    status: JobStatus
    question_ids: list[int] = Field(default_factory=list)
    attempts: list[Attempt] = Field(default_factory=list)
    error: str | None = None
    created_at: datetime
    completed_at: datetime | None = None
