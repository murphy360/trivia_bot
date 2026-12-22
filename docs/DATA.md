# The bot's data

trivia_service owns the questions. The bot owns everything about play: servers,
players, games, answers and champions. It keeps them in its own SQLite store, at
`DATABASE_URL` (by default `/data/trivia_bot.db`).

The game code never writes SQL. It calls the functions in
`trivia_bot.store.repository`. Every time is stored in UTC.

## The tables

| Table | What it is for |
|---|---|
| `guilds` | One row per Discord server: its name, the trivia channel, the points its players have won, and its setup state (`new` or `ready`). Only a ready server joins world games. |
| `players` | One row per Discord user who has answered: the latest display name, total points, games played and correct answers. The world leaderboard reads it. |
| `games` | One row per game: the host user and server, start and end time, how it ended (`completed`, `cancelled` or `failed`), rounds, category and difficulty. |
| `answers` | One row per answer: game, round, the trivia_service question id, user, server, the choice, whether it was right, the points, when, and whether it was first right in the server or in the world. The server leaderboard reads it. |
| `served_questions` | Each question id the bot has shown, and when. It feeds `exclude_ids`, so a player does not see a question twice soon. |
| `champions` | One row per reign: the scope (`world`, or a server id), the user, when they were crowned and when they lost it. A reign with no `dethroned_at` is current. |

The store holds no question text or answers. Those stay in trivia_service, under the
question id.

## The repository

| Function | What it does |
|---|---|
| `record_game` | Saves a game, its answers and the new player and server totals in one transaction. Any error saves nothing. A `failed` game keeps its row, but its answers are dropped and no points move. |
| `world_leaderboard` | The top players by total points. |
| `guild_leaderboard` | The top players by points scored in one server. |
| `current_champions` | The reigning champions of a scope. A tie can crown more than one. |
| `crown_champions` | Makes a set of users the champions of a scope. A champion who keeps the crown keeps the date they were crowned. Anyone else is dethroned. |
| `mark_served` | Notes that questions were shown. |
| `served_since` | The question ids shown in the last N days. |

## Migrations

The schema is built only by Alembic migrations, in
`src/trivia_bot/store/migrations/versions/`. The container runs
`alembic upgrade head` before the bot starts, so a new image migrates the store on
its first start.

To add a migration:

1. Change the models in `src/trivia_bot/store/models.py`.
2. Write the migration. Alembic can draft it from the models, in the test image:

   ```bash
   docker run --rm -v "$PWD:/src" -w /src -e DATABASE_URL=sqlite+aiosqlite:////tmp/draft.db \
     -e DISCORD_TOKEN=x -e TRIVIA_SERVICE_URL=http://x -e TRIVIA_SERVICE_API_KEY=x \
     trivia-bot:test sh -c "alembic upgrade head && alembic revision --autogenerate -m 'what changed'"
   ```

3. Read the draft and fix it. SQLite cannot alter most columns in place, so the
   migrations run in batch mode: Alembic copies the table.
4. Run the tests. `test_migration_matches_the_models` fails if the migrations and
   the models disagree.

Never edit a migration that has shipped. Add a new one.
