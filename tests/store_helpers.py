"""A migrated temp SQLite store for tests, and made-up games to save in it."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config

from trivia_bot.store import AnswerRecord, EndType, GameRecord, Sessions
from trivia_bot.store.db import make_engine, make_sessions

ROOT = Path(__file__).resolve().parent.parent
START = datetime(2026, 1, 15, 20, 0, tzinfo=UTC)
GUILD_A = 1001
GUILD_B = 1002


def alembic_config(url: str) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url)
    config.attributes["configure_logger"] = False
    return config


def migrate(url: str) -> None:
    command.upgrade(alembic_config(url), "head")


async def with_store(url: str, work: Callable[[Sessions], Awaitable[Any]]) -> Any:
    """Run work against the store at url, then close the engine."""
    engine = make_engine(url)
    try:
        return await work(make_sessions(engine))
    finally:
        await engine.dispose()


def answer(
    user_id: int,
    *,
    guild_id: int = GUILD_A,
    round_no: int = 1,
    points: int = 0,
    correct: bool | None = None,
    name: str | None = None,
) -> AnswerRecord:
    return AnswerRecord(
        round=round_no,
        question_id=100 + round_no,
        user_id=user_id,
        display_name=name or f"player-{user_id}",
        guild_id=guild_id,
        guild_name=f"server-{guild_id}",
        choice="Paris",
        correct=points > 0 if correct is None else correct,
        points=points,
        answered_at=START + timedelta(seconds=10 * round_no),
    )


def game(*answers: AnswerRecord, end_type: EndType = EndType.COMPLETED) -> GameRecord:
    return GameRecord(
        host_user_id=1,
        host_guild_id=GUILD_A,
        started_at=START,
        ended_at=START + timedelta(minutes=5),
        end_type=end_type,
        rounds=5,
        category="geography",
        difficulty="medium",
        answers=answers,
    )
