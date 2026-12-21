# How the bot gets questions

trivia_service writes, fact-checks and stores the questions. The bot only asks for them.
A game never waits on a call that can hang.

## The client

`trivia_bot.questions.client.TriviaServiceClient` talks to the API in the trivia_service
README. It sends `X-API-Key` on every call. The key comes from `TRIVIA_SERVICE_API_KEY`
at runtime. Tests use a made-up key and a fake service. They never need a real key.

| Call | What it does |
|---|---|
| `get_questions` | `GET /questions` with category, difficulty, type, exclude_ids and limit. |
| `generate` | `POST /generate`, then `GET /jobs/{id}` until the job completes, fails, or the deadline passes. |
| `health` | `GET /health`. |

## Timeouts and retries

Every HTTP call times out after 10 seconds.

A generate job may run for 90 seconds. The client polls once a second. If the job is
still pending or running when the deadline passes, the client stops and raises
`QuestionServiceUnavailable`.

Retries are bounded. An idempotent GET is tried at most three times: the first call and
two retries, with a short backoff. `POST /generate` is not retried. A 401, a 404 and
any other 4xx fail at once. A timeout, a connection error or a 5xx after the last try
raises `QuestionServiceUnavailable`.

## Supply for a game

`questions_for_game(n, category, difficulty, types, exclude_ids)` asks for stored
questions first. `exclude_ids` are questions this bot has already served.

If fewer than `n` come back, the supply starts one generate job for the shortfall. The
topic is the category. The type is the first type asked for. The job waits up to the
same 90 second deadline. Then the supply fetches again.

If the supply still has fewer than `n` questions, it raises `NotEnoughQuestions`. The
exception holds the questions it did get.

When a question is served, multiple-choice answers are shuffled. True/false is always
True, then False.

## What a player sees

The game is not in this ticket. When it is, a `NotEnoughQuestions` error means the bot
says there are not enough questions. It offers fewer rounds or another category. A
`QuestionServiceUnavailable` error means the bot says the question service is down and
the game does not start. In both cases the game slot is freed. The player never waits
on a hung request.
