"""Every read and write the game code needs. The game code never writes SQL."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from trivia_bot.store.db import Sessions
from trivia_bot.store.models import (
    Answer,
    Champion,
    EndType,
    Game,
    Guild,
    Player,
    ServedQuestion,
)


@dataclass(frozen=True)
class AnswerRecord:
    """One answer, as the game saw it. Names are the latest Discord names."""

    round: int
    question_id: int
    user_id: int
    display_name: str
    guild_id: int
    guild_name: str
    choice: str
    correct: bool
    points: int
    answered_at: datetime
    first_in_guild: bool = False
    first_in_world: bool = False


@dataclass(frozen=True)
class GameRecord:
    """A finished game and its answers."""

    host_user_id: int
    host_guild_id: int
    started_at: datetime
    ended_at: datetime
    end_type: EndType
    rounds: int
    category: str | None = None
    difficulty: str | None = None
    answers: Sequence[AnswerRecord] = field(default_factory=tuple)


@dataclass(frozen=True)
class Standing:
    """One line of a leaderboard."""

    user_id: int
    display_name: str
    points: int


async def record_game(sessions: Sessions, record: GameRecord) -> int:
    """Save a game, its answers and the new totals in one transaction.

    A failed game keeps its row, so the failure is on record, but its answers are
    dropped and no points move. Any error saves nothing at all.
    """
    async with sessions.begin() as session:
        game = Game(
            host_user_id=record.host_user_id,
            host_guild_id=record.host_guild_id,
            started_at=record.started_at,
            ended_at=record.ended_at,
            end_type=EndType(record.end_type),
            rounds=record.rounds,
            category=record.category,
            difficulty=record.difficulty,
        )
        session.add(game)
        await session.flush()
        if record.end_type != EndType.FAILED:
            await _add_answers(session, game.id, record.answers)
        return game.id


async def _add_answers(
    session: AsyncSession, game_id: int, answers: Sequence[AnswerRecord]
) -> None:
    played: set[int] = set()
    for answer in answers:
        session.add(_answer_row(game_id, answer))
        player = await _player(session, answer.user_id, answer.display_name)
        player.total_points += answer.points
        player.correct_answers += int(answer.correct)
        if answer.user_id not in played:
            played.add(answer.user_id)
            player.games_played += 1
        guild = await _guild(session, answer.guild_id, answer.guild_name)
        guild.total_points += answer.points
        await session.flush()


def _answer_row(game_id: int, answer: AnswerRecord) -> Answer:
    return Answer(
        game_id=game_id,
        round=answer.round,
        question_id=answer.question_id,
        user_id=answer.user_id,
        guild_id=answer.guild_id,
        choice=answer.choice,
        correct=answer.correct,
        points=answer.points,
        answered_at=answer.answered_at,
        first_in_guild=answer.first_in_guild,
        first_in_world=answer.first_in_world,
    )


async def _player(session: AsyncSession, user_id: int, name: str) -> Player:
    player = await session.get(Player, user_id)
    if player is None:
        player = Player(
            user_id=user_id,
            display_name=name,
            total_points=0,
            games_played=0,
            correct_answers=0,
        )
        session.add(player)
    player.display_name = name
    return player


async def _guild(session: AsyncSession, guild_id: int, name: str) -> Guild:
    guild = await session.get(Guild, guild_id)
    if guild is None:
        guild = Guild(id=guild_id, name=name, total_points=0)
        session.add(guild)
    guild.name = name
    return guild


async def world_leaderboard(sessions: Sessions, limit: int = 10) -> list[Standing]:
    """The top players by total points, everywhere."""
    query = (
        select(Player.user_id, Player.display_name, Player.total_points)
        .order_by(Player.total_points.desc(), Player.user_id)
        .limit(limit)
    )
    async with sessions() as session:
        rows = await session.execute(query)
        return [Standing(*row) for row in rows]


async def guild_leaderboard(
    sessions: Sessions, guild_id: int, limit: int = 10
) -> list[Standing]:
    """The top players by the points they scored in one server."""
    points = func.sum(Answer.points).label("points")
    query = (
        select(Answer.user_id, Player.display_name, points)
        .join(Player, Player.user_id == Answer.user_id)
        .where(Answer.guild_id == guild_id)
        .group_by(Answer.user_id, Player.display_name)
        .order_by(points.desc(), Answer.user_id)
        .limit(limit)
    )
    async with sessions() as session:
        rows = await session.execute(query)
        return [Standing(*row) for row in rows]


async def current_champions(sessions: Sessions, scope: str) -> list[Champion]:
    """The champions who reign now in a scope. A tie can crown more than one."""
    query = (
        select(Champion)
        .where(Champion.scope == scope, Champion.dethroned_at.is_(None))
        .order_by(Champion.crowned_at, Champion.user_id)
    )
    async with sessions() as session:
        return list((await session.scalars(query)).all())


async def crown_champions(
    sessions: Sessions, scope: str, user_ids: Iterable[int], at: datetime
) -> None:
    """Make user_ids the champions of a scope. A reigning champion keeps the crown date."""
    winners = set(user_ids)
    async with sessions.begin() as session:
        reigning = await session.scalars(
            select(Champion).where(
                Champion.scope == scope, Champion.dethroned_at.is_(None)
            )
        )
        kept: set[int] = set()
        for champion in reigning:
            if champion.user_id in winners:
                kept.add(champion.user_id)
            else:
                champion.dethroned_at = at
        for user_id in sorted(winners - kept):
            session.add(Champion(scope=scope, user_id=user_id, crowned_at=at))


async def mark_served(
    sessions: Sessions, question_ids: Iterable[int], at: datetime
) -> None:
    """Note that these questions were shown."""
    async with sessions.begin() as session:
        session.add_all(
            ServedQuestion(question_id=question_id, served_at=at)
            for question_id in question_ids
        )


async def served_since(sessions: Sessions, days: int, now: datetime) -> list[int]:
    """The question ids served in the last `days` days, for exclude_ids."""
    query = (
        select(ServedQuestion.question_id)
        .where(ServedQuestion.served_at >= now - timedelta(days=days))
        .distinct()
        .order_by(ServedQuestion.question_id)
    )
    async with sessions() as session:
        return list((await session.scalars(query)).all())
