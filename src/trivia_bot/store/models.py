"""The bot's tables: guilds, players, games, answers, served questions, champions."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator[datetime]):
    """A UTC time. SQLite keeps no zone, so the store saves UTC and reads back UTC."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("store times must carry a time zone")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC)


class EndType(StrEnum):
    """How a game ended."""

    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class SetupState(StrEnum):
    """Where a server is in setup. Only a ready server joins world games."""

    NEW = "new"
    READY = "ready"


WORLD = "world"
"""The champion scope for the whole world. A server's scope is its id as text."""


class Base(DeclarativeBase):
    """The base for every table."""


class Guild(Base):
    """A Discord server the bot is in."""

    __tablename__ = "guilds"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(100))
    trivia_channel_id: Mapped[int | None] = mapped_column(BigInteger)
    total_points: Mapped[int] = mapped_column(Integer, default=0)
    setup_state: Mapped[str] = mapped_column(String(16), default=SetupState.NEW)


class Player(Base):
    """A Discord user who has answered at least once."""

    __tablename__ = "players"

    user_id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=False
    )
    display_name: Mapped[str] = mapped_column(String(100))
    total_points: Mapped[int] = mapped_column(Integer, default=0)
    games_played: Mapped[int] = mapped_column(Integer, default=0)
    correct_answers: Mapped[int] = mapped_column(Integer, default=0)


class Game(Base):
    """One game, from start to end."""

    __tablename__ = "games"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    host_user_id: Mapped[int] = mapped_column(BigInteger)
    host_guild_id: Mapped[int] = mapped_column(BigInteger)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime())
    ended_at: Mapped[datetime] = mapped_column(UTCDateTime())
    end_type: Mapped[str] = mapped_column(String(16))
    rounds: Mapped[int] = mapped_column(Integer)
    category: Mapped[str | None] = mapped_column(String(100))
    difficulty: Mapped[str | None] = mapped_column(String(16))


class Answer(Base):
    """One player's answer to one round."""

    __tablename__ = "answers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id"), index=True)
    round: Mapped[int] = mapped_column(Integer)
    question_id: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    guild_id: Mapped[int] = mapped_column(BigInteger, index=True)
    choice: Mapped[str] = mapped_column(String(200))
    correct: Mapped[bool] = mapped_column(Boolean)
    points: Mapped[int] = mapped_column(Integer)
    answered_at: Mapped[datetime] = mapped_column(UTCDateTime())
    first_in_guild: Mapped[bool] = mapped_column(Boolean, default=False)
    first_in_world: Mapped[bool] = mapped_column(Boolean, default=False)


class ServedQuestion(Base):
    """A trivia_service question the bot has shown. It feeds exclude_ids."""

    __tablename__ = "served_questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    question_id: Mapped[int] = mapped_column(Integer, index=True)
    served_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)


class Champion(Base):
    """One reign: who held a scope, from when, and until when."""

    __tablename__ = "champions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scope: Mapped[str] = mapped_column(String(32), index=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    crowned_at: Mapped[datetime] = mapped_column(UTCDateTime())
    dethroned_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
