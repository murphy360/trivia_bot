"""The store: the migration, and every repository function, on a temp SQLite file."""

import asyncio
import sqlite3
from dataclasses import replace
from datetime import timedelta

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, func, select

from tests.store_helpers import (
    GUILD_A,
    GUILD_B,
    START,
    answer,
    game,
    migrate,
    with_store,
)
from trivia_bot.store import (
    WORLD,
    EndType,
    Standing,
    crown_champions,
    current_champions,
    guild_leaderboard,
    mark_served,
    record_game,
    served_since,
    world_leaderboard,
)
from trivia_bot.store.models import Answer, Base, Game, Guild, Player


@pytest.fixture
def url(tmp_path):
    """A temp SQLite file, migrated from empty to head."""
    database = f"sqlite+aiosqlite:///{tmp_path / 'store.db'}"
    migrate(database)
    return database


def run(url, work):
    return asyncio.run(with_store(url, work))


def table_names(url):
    path = url.removeprefix("sqlite+aiosqlite:///")
    with sqlite3.connect(path) as connection:
        rows = connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        return {row[0] for row in rows}


def test_migration_runs_from_empty(url):
    assert table_names(url) >= {
        "alembic_version",
        "guilds",
        "players",
        "games",
        "answers",
        "served_questions",
        "champions",
    }


def test_migration_matches_the_models(url):
    engine = create_engine(url.replace("+aiosqlite", ""))
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    engine.dispose()
    assert diff == []


def test_migration_runs_twice_without_change(url):
    migrate(url)
    assert "players" in table_names(url)


def test_record_game_saves_answers_and_totals(url):
    record = game(
        answer(7, round_no=1, points=10),
        answer(7, round_no=2, points=0),
        answer(8, guild_id=GUILD_B, round_no=1, points=5),
    )

    async def work(sessions):
        game_id = await record_game(sessions, record)
        async with sessions() as session:
            saved = await session.get(Game, game_id)
            answers = await session.scalar(select(func.count(Answer.id)))
            seven = await session.get(Player, 7)
            guild_b = await session.get(Guild, GUILD_B)
        return saved, answers, seven, guild_b

    saved, answers, seven, guild_b = run(url, work)
    assert saved.end_type == EndType.COMPLETED
    assert saved.started_at == START
    assert saved.started_at.tzinfo is not None
    assert answers == 3
    assert (seven.total_points, seven.games_played, seven.correct_answers) == (
        10,
        1,
        1,
    )
    assert guild_b.total_points == 5
    assert guild_b.name == f"server-{GUILD_B}"
    assert guild_b.setup_state == "new"


def test_second_game_adds_to_totals_and_renames(url):
    async def work(sessions):
        await record_game(sessions, game(answer(7, points=10)))
        await record_game(sessions, game(answer(7, points=3, name="new-name")))
        async with sessions() as session:
            return await session.get(Player, 7)

    player = run(url, work)
    assert (player.total_points, player.games_played) == (13, 2)
    assert player.display_name == "new-name"


def test_failed_game_keeps_its_row_but_drops_answers(url):
    record = game(answer(7, points=10), end_type=EndType.FAILED)

    async def work(sessions):
        game_id = await record_game(sessions, record)
        async with sessions() as session:
            saved = await session.get(Game, game_id)
            answers = await session.scalar(select(func.count(Answer.id)))
            player = await session.get(Player, 7)
        return saved, answers, player

    saved, answers, player = run(url, work)
    assert saved.end_type == EndType.FAILED
    assert answers == 0
    assert player is None


def test_error_while_saving_rolls_the_whole_game_back(url):
    good = answer(7, round_no=1, points=10)
    naive = answer(8, round_no=2, points=5)
    bad = replace(naive, answered_at=naive.answered_at.replace(tzinfo=None))

    async def work(sessions):
        with pytest.raises(Exception, match="time zone"):
            await record_game(sessions, game(good, bad))
        async with sessions() as session:
            games = await session.scalar(select(func.count(Game.id)))
            answers = await session.scalar(select(func.count(Answer.id)))
            player = await session.get(Player, 7)
        return games, answers, player

    assert run(url, work) == (0, 0, None)


def test_world_leaderboard_orders_by_points(url):
    async def work(sessions):
        await record_game(
            sessions,
            game(
                answer(7, points=5),
                answer(8, guild_id=GUILD_B, points=20),
                answer(9, points=5),
            ),
        )
        return await world_leaderboard(sessions, limit=2)

    assert run(url, work) == [
        Standing(8, "player-8", 20),
        Standing(7, "player-7", 5),
    ]


def test_guild_leaderboard_counts_only_that_server(url):
    async def work(sessions):
        await record_game(
            sessions,
            game(
                answer(7, points=5),
                answer(7, guild_id=GUILD_B, round_no=2, points=50),
                answer(9, round_no=1, points=8),
                answer(8, guild_id=GUILD_B, points=20),
            ),
        )
        return await guild_leaderboard(sessions, GUILD_A)

    assert run(url, work) == [
        Standing(9, "player-9", 8),
        Standing(7, "player-7", 5),
    ]


def test_champions_keep_their_crown_date(url):
    later = START + timedelta(days=3)
    scope = str(GUILD_A)

    async def work(sessions):
        before = await current_champions(sessions, WORLD)
        await crown_champions(sessions, WORLD, [7], START)
        await crown_champions(sessions, WORLD, [7, 8], later)
        await crown_champions(sessions, scope, [9], START)
        world = await current_champions(sessions, WORLD)
        await crown_champions(sessions, WORLD, [8], later + timedelta(days=1))
        after = await current_champions(sessions, WORLD)
        server = await current_champions(sessions, scope)
        return before, world, after, server

    before, world, after, server = run(url, work)
    assert before == []
    assert [(c.user_id, c.crowned_at) for c in world] == [(7, START), (8, later)]
    assert [(c.user_id, c.crowned_at) for c in after] == [(8, later)]
    assert [c.user_id for c in server] == [9]


def test_served_since_returns_recent_ids_once(url):
    now = START + timedelta(days=30)

    async def work(sessions):
        await mark_served(sessions, [1, 2], START)
        await mark_served(sessions, [3, 2], now - timedelta(days=1))
        recent = await served_since(sessions, 7, now)
        everything = await served_since(sessions, 60, now)
        return recent, everything

    recent, everything = run(url, work)
    assert recent == [2, 3]
    assert everything == [1, 2, 3]
