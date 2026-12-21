"""Async client for trivia_service. Every call has a timeout. Retries are bounded."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Self

import httpx
from pydantic import TypeAdapter, ValidationError

from trivia_bot.questions.errors import QuestionServiceUnavailable
from trivia_bot.questions.models import JobResponse, JobStatus, QuestionResponse

log = logging.getLogger(__name__)

REQUEST_TIMEOUT_S = 10.0
JOB_DEADLINE_S = 90.0
POLL_INTERVAL_S = 1.0
MAX_RETRIES = 2
RETRY_BACKOFF_S = (0.5, 1.0)
GENERATE_COUNT_MAX = 20

_QUESTIONS = TypeAdapter(list[QuestionResponse])

Sleep = Callable[[float], Awaitable[None]]


class TriviaServiceClient:
    """Talks to trivia_service. The API key is sent on every call."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = REQUEST_TIMEOUT_S,
        job_deadline: float = JOB_DEADLINE_S,
        poll_interval: float = POLL_INTERVAL_S,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._timeout = timeout
        self._job_deadline = job_deadline
        self._poll_interval = poll_interval
        self._sleep = sleep
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"X-API-Key": api_key},
            timeout=httpx.Timeout(timeout),
            transport=transport,
        )

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._client.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def health(self) -> dict[str, Any]:
        """GET /health. Raises QuestionServiceUnavailable if the service is down."""
        response = await self._request("GET", "/health", retry=True)
        body = _json_object(response)
        if body.get("status") != "ok":
            raise QuestionServiceUnavailable("trivia_service health is not ok")
        return body

    async def get_questions(
        self,
        category: str | None = None,
        difficulty: str | None = None,
        type: str | None = None,
        exclude_ids: Sequence[int] | None = None,
        limit: int = 50,
    ) -> list[QuestionResponse]:
        """GET /questions with the filters trivia_service accepts."""
        params: list[tuple[str, str | int]] = [("limit", limit)]
        if category is not None:
            params.append(("category", category))
        if difficulty is not None:
            params.append(("difficulty", difficulty))
        if type is not None:
            params.append(("type", type))
        for question_id in exclude_ids or ():
            params.append(("exclude_ids", question_id))
        response = await self._request("GET", "/questions", retry=True, params=params)
        try:
            return _QUESTIONS.validate_python(response.json())
        except (ValueError, ValidationError) as error:
            raise QuestionServiceUnavailable(
                "trivia_service returned questions the bot cannot read"
            ) from error

    async def generate(
        self,
        topic: str,
        category: str,
        difficulty: str,
        type: str,
        count: int,
    ) -> JobResponse:
        """POST /generate, then poll GET /jobs/{id} until done or the deadline."""
        count = max(1, min(count, GENERATE_COUNT_MAX))
        created = await self._request(
            "POST",
            "/generate",
            retry=False,
            json={
                "topic": topic,
                "category": category,
                "difficulty": difficulty,
                "type": type,
                "count": count,
            },
        )
        job = _parse_job(created)
        return await self._wait_for_job(job.id)

    async def get_job(self, job_id: int) -> JobResponse:
        """GET /jobs/{id}."""
        response = await self._request("GET", f"/jobs/{job_id}", retry=True)
        return _parse_job(response)

    async def _wait_for_job(self, job_id: int) -> JobResponse:
        deadline = time.monotonic() + self._job_deadline
        while True:
            job = await self.get_job(job_id)
            if job.status == JobStatus.COMPLETED:
                return job
            if job.status == JobStatus.FAILED:
                detail = job.error or "generate job failed"
                raise QuestionServiceUnavailable(detail)
            if time.monotonic() >= deadline:
                raise QuestionServiceUnavailable(
                    f"generate job {job_id} passed its deadline"
                )
            remaining = deadline - time.monotonic()
            await self._sleep(min(self._poll_interval, max(remaining, 0.0)))

    async def _request(
        self,
        method: str,
        path: str,
        *,
        retry: bool,
        **kwargs: Any,
    ) -> httpx.Response:
        attempts = 1 + (MAX_RETRIES if retry else 0)
        last_error: Exception | None = None
        for attempt in range(attempts):
            try:
                response = await self._client.request(method, path, **kwargs)
            except (httpx.TimeoutException, httpx.TransportError) as error:
                last_error = error
                log.warning(
                    "trivia_service %s %s failed: %s",
                    method,
                    path,
                    type(error).__name__,
                )
                if attempt + 1 < attempts:
                    await self._sleep(RETRY_BACKOFF_S[attempt])
                    continue
                raise QuestionServiceUnavailable(
                    f"trivia_service {method} {path} timed out or could not connect"
                ) from error
            if response.status_code >= 500:
                log.warning(
                    "trivia_service %s %s returned %s",
                    method,
                    path,
                    response.status_code,
                )
                if attempt + 1 < attempts:
                    await self._sleep(RETRY_BACKOFF_S[attempt])
                    continue
                raise QuestionServiceUnavailable(
                    f"trivia_service {method} {path} returned {response.status_code}"
                )
            if response.status_code >= 400:
                raise QuestionServiceUnavailable(
                    f"trivia_service {method} {path} returned {response.status_code}"
                )
            return response
        raise QuestionServiceUnavailable(
            f"trivia_service {method} {path} failed"
        ) from last_error


def _json_object(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError as error:
        raise QuestionServiceUnavailable(
            "trivia_service returned a body that is not JSON"
        ) from error
    if not isinstance(body, dict):
        raise QuestionServiceUnavailable(
            "trivia_service returned a body that is not an object"
        )
    return body


def _parse_job(response: httpx.Response) -> JobResponse:
    try:
        return JobResponse.model_validate(response.json())
    except (ValueError, ValidationError) as error:
        raise QuestionServiceUnavailable(
            "trivia_service returned a job the bot cannot read"
        ) from error
