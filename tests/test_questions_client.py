"""The trivia_service client: timeouts, bounded retries, typed errors."""

import asyncio

import httpx
import pytest

from tests.fakes import API_KEY, FakeTriviaService, job_payload, question_payload
from trivia_bot.questions.client import TriviaServiceClient
from trivia_bot.questions.errors import QuestionServiceUnavailable
from trivia_bot.questions.models import JobStatus, QuestionType


async def _no_sleep(_seconds: float) -> None:
    return None


def make_client(fake: FakeTriviaService, **kwargs) -> TriviaServiceClient:
    defaults = {
        "timeout": 1.0,
        "job_deadline": 1.0,
        "poll_interval": 0.0,
        "transport": fake.transport(),
        "sleep": _no_sleep,
    }
    defaults.update(kwargs)
    return TriviaServiceClient("http://trivia_service:8000", API_KEY, **defaults)


def test_health_happy_path():
    fake = FakeTriviaService()
    client = make_client(fake)

    async def run():
        async with client:
            return await client.health()

    body = asyncio.run(run())
    assert body == {"status": "ok"}
    assert fake.requests[0].headers["X-API-Key"] == API_KEY


def test_get_questions_happy_path():
    fake = FakeTriviaService()
    fake.questions = [question_payload(1), question_payload(2, qtype="true_false")]
    client = make_client(fake)

    async def run():
        async with client:
            return await client.get_questions(
                category="geography",
                difficulty="medium",
                type="multiple_choice",
                exclude_ids=[9],
                limit=5,
            )

    questions = asyncio.run(run())
    assert [question.id for question in questions] == [1]
    assert questions[0].type == QuestionType.MULTIPLE_CHOICE
    request = fake.requests[0]
    assert request.headers["X-API-Key"] == API_KEY
    assert request.url.params["category"] == "geography"
    assert request.url.params.get_list("exclude_ids") == ["9"]


def test_generate_polls_until_completed():
    fake = FakeTriviaService()
    fake.generate_result_ids = [11]
    fake.job_status_sequence = ["pending", "running", "completed"]
    client = make_client(fake)

    async def run():
        async with client:
            return await client.generate(
                topic="France",
                category="geography",
                difficulty="medium",
                type="multiple_choice",
                count=1,
            )

    job = asyncio.run(run())
    assert job.status == JobStatus.COMPLETED
    assert job.question_ids == [11]
    assert fake.calls("POST", "/generate") == 1
    assert fake.calls("GET", "/jobs/1") == 3
    assert all(request.headers["X-API-Key"] == API_KEY for request in fake.requests)


def test_401_is_unavailable_and_not_retried():
    fake = FakeTriviaService()
    client = TriviaServiceClient(
        "http://trivia_service:8000",
        "wrong-key",
        timeout=1.0,
        transport=fake.transport(),
        sleep=_no_sleep,
    )

    async def run():
        async with client:
            await client.get_questions()

    with pytest.raises(QuestionServiceUnavailable, match="401"):
        asyncio.run(run())
    assert fake.calls("GET", "/questions") == 1


def test_5xx_retries_twice_then_succeeds():
    fake = FakeTriviaService()
    fake.questions = [question_payload(1)]
    fake.force_status["/questions"] = [503, 503]
    client = make_client(fake)

    async def run():
        async with client:
            return await client.get_questions()

    questions = asyncio.run(run())
    assert [question.id for question in questions] == [1]
    assert fake.calls("GET", "/questions") == 3


def test_5xx_gives_up_after_two_retries():
    fake = FakeTriviaService()
    fake.force_status["/questions"] = [500, 500, 500, 500]
    client = make_client(fake)

    async def run():
        async with client:
            await client.get_questions()

    with pytest.raises(QuestionServiceUnavailable, match="500"):
        asyncio.run(run())
    assert fake.calls("GET", "/questions") == 3


def test_post_generate_is_not_retried_on_5xx():
    fake = FakeTriviaService()
    fake.force_status["/generate"] = [503]
    client = make_client(fake)

    async def run():
        async with client:
            await client.generate("France", "geography", "medium", "multiple_choice", 1)

    with pytest.raises(QuestionServiceUnavailable, match="503"):
        asyncio.run(run())
    assert fake.calls("POST", "/generate") == 1


def test_timeout_is_unavailable_after_bounded_retries():
    fake = FakeTriviaService()
    fake.timeout_paths.add("/questions")
    client = make_client(fake)

    async def run():
        async with client:
            await client.get_questions()

    with pytest.raises(QuestionServiceUnavailable, match="timed out"):
        asyncio.run(run())
    assert fake.calls("GET", "/questions") == 3


def test_job_failed_is_unavailable():
    fake = FakeTriviaService()
    fake.fail_generate_job = True
    fake.job_status_sequence = ["failed"]
    client = make_client(fake)

    async def run():
        async with client:
            await client.generate("France", "geography", "medium", "multiple_choice", 1)

    with pytest.raises(QuestionServiceUnavailable, match="pipeline gave up"):
        asyncio.run(run())


def test_job_past_deadline_is_unavailable():
    fake = FakeTriviaService()
    fake.job_status_sequence = ["pending"] * 20
    client = make_client(fake, job_deadline=0.0, poll_interval=0.0)

    async def run():
        async with client:
            await client.generate("France", "geography", "medium", "multiple_choice", 1)

    with pytest.raises(QuestionServiceUnavailable, match="deadline"):
        asyncio.run(run())
    assert fake.calls("POST", "/generate") == 1
    assert fake.calls("GET", "/jobs/1") >= 1


def test_unreadable_questions_are_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"not": "a list"})

    client = TriviaServiceClient(
        "http://trivia_service:8000",
        API_KEY,
        transport=httpx.MockTransport(handler),
        sleep=_no_sleep,
    )

    async def run():
        async with client:
            await client.get_questions()

    with pytest.raises(QuestionServiceUnavailable, match="cannot read"):
        asyncio.run(run())


def test_health_sends_api_key_even_though_service_allows_anonymous():
    fake = FakeTriviaService()
    client = make_client(fake)

    async def run():
        async with client:
            await client.health()

    asyncio.run(run())
    assert fake.requests[0].url.path == "/health"
    assert fake.requests[0].headers["X-API-Key"] == API_KEY


def test_job_payload_round_trip():
    fake = FakeTriviaService()
    fake.jobs[4] = job_payload(4, status="running")
    client = make_client(fake)

    async def run():
        async with client:
            return await client.get_job(4)

    job = asyncio.run(run())
    assert job.id == 4
    assert job.status == JobStatus.RUNNING
