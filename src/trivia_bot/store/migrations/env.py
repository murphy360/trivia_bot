"""Alembic's runner for the store. It runs the migrations over the async engine."""

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy.engine import Connection

from trivia_bot.store.db import make_engine
from trivia_bot.store.models import Base

config = context.config
if config.config_file_name is not None and config.attributes.get(
    "configure_logger", True
):
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def database_url() -> str:
    """sqlalchemy.url if the caller set it, else DATABASE_URL from the settings."""
    url = config.get_main_option("sqlalchemy.url")
    if url:
        return url
    from trivia_bot.config import Settings

    return Settings().database_url


def run_on(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    engine = make_engine(database_url())
    async with engine.connect() as connection:
        await connection.run_sync(run_on)
    await engine.dispose()


if context.is_offline_mode():
    raise SystemExit("offline migrations are not supported: run against a database")
asyncio.run(run_online())
