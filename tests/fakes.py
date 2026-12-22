"""A fake trivia_service for tests. No network, no real key, no personal data."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

API_KEY = "test-key"
NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def question_payload(
    question_id: int,
    *,
    qtype: str = "multiple_choice",
    category: str = "geography",
    difficulty: str = "medium",
    text: str | None = None,
    answer: str = "Paris",
    choices: list[str] | None = None,
) -> dict[str, Any]:
    """One stored question, made up for tests."""
    if qtype == "multiple_choice" and choices is None:
        choices = ["Paris", "Lyon", "Lille", "Nice"]
    if qtype == "true_false":
        answer = answer if answer in {"True", "False"} else "True"
        choices = None
    return {
        "id": question_id,
        "type": qtype,
        "category": category,
        "difficulty": difficulty,
        "question_text": text or f"Question {question_id}?",
        "correct_answer": answer,
        "choices": choices,
        "generator_provider": "fake-a",
        "verifier_provider": "fake-b",
        "fact_check_notes": "checked",
        "created_at": NOW.isoformat(),
    }


def job_payload(
    job_id: int,
    *,
    status: str = "pending",
    question_ids: list[int] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    """One generate job, made up for tests."""
    done = status in {"completed", "failed"}
    return {
        "id": job_id,
        "status": status,
        "question_ids": question_ids or [],
        "attempts": [],
        "error": error,
        "created_at": NOW.isoformat(),
        "completed_at": NOW.isoformat() if done else None,
    }


class FakeTriviaService:
    """In-memory trivia_service. Records every request."""

    def __init__(self, api_key: str = API_KEY) -> None:
        self.api_key = api_key
        self.requests: list[httpx.Request] = []
        self.questions: list[dict[str, Any]] = []
        self.jobs: dict[int, dict[str, Any]] = {}
        self.next_job_id = 1
        self.health_body: dict[str, Any] = {"status": "ok"}
        self.force_status: dict[str, list[int]] = {}
        self.timeout_paths: set[str] = set()
        self.generate_result_ids: list[int] = []
        self.job_status_sequence: list[str] = []
        self.fail_generate_job = False

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path in self.timeout_paths:
            raise httpx.TimeoutException("timed out", request=request)
        forced = self.force_status.get(path)
        if forced:
            status = forced.pop(0)
            if status >= 400:
                return httpx.Response(status, json={"detail": "forced"})
        if path != "/health" and request.headers.get("X-API-Key") != self.api_key:
            return httpx.Response(
                401, json={"detail": "Missing or invalid X-API-Key header"}
            )
        if path == "/health" and request.method == "GET":
            return httpx.Response(200, json=self.health_body)
        if path == "/questions" and request.method == "GET":
            return httpx.Response(200, json=self._list_questions(request))
        if path == "/generate" and request.method == "POST":
            return self._start_job()
        if path.startswith("/jobs/") and request.method == "GET":
            return self._get_job(int(path.rsplit("/", 1)[1]))
        return httpx.Response(404, json={"detail": "not found"})

    def calls(self, method: str, path: str) -> int:
        return sum(
            1
            for request in self.requests
            if request.method == method and request.url.path == path
        )

    def _list_questions(self, request: httpx.Request) -> list[dict[str, Any]]:
        params = request.url.params
        category = params.get("category")
        difficulty = params.get("difficulty")
        qtype = params.get("type")
        exclude = {int(value) for value in params.get_list("exclude_ids")}
        limit = int(params.get("limit", "50"))
        found = []
        for question in self.questions:
            if category and question["category"] != category:
                continue
            if difficulty and question["difficulty"] != difficulty:
                continue
            if qtype and question["type"] != qtype:
                continue
            if question["id"] in exclude:
                continue
            found.append(question)
        return found[:limit]

    def _start_job(self) -> httpx.Response:
        job_id = self.next_job_id
        self.next_job_id += 1
        if self.fail_generate_job:
            job = job_payload(job_id, status="failed", error="pipeline gave up")
        elif self.job_status_sequence:
            job = job_payload(job_id, status=self.job_status_sequence[0])
        else:
            for question_id in self.generate_result_ids:
                if all(item["id"] != question_id for item in self.questions):
                    self.questions.append(question_payload(question_id))
            job = job_payload(
                job_id, status="completed", question_ids=list(self.generate_result_ids)
            )
        self.jobs[job_id] = job
        return httpx.Response(202, json=job_payload(job_id, status="pending"))

    def _get_job(self, job_id: int) -> httpx.Response:
        job = self.jobs.get(job_id)
        if job is None:
            return httpx.Response(404, json={"detail": "Job not found"})
        if self.job_status_sequence:
            status = self.job_status_sequence.pop(0)
            if status == "completed":
                for question_id in self.generate_result_ids:
                    if all(item["id"] != question_id for item in self.questions):
                        self.questions.append(question_payload(question_id))
                job = job_payload(
                    job_id,
                    status="completed",
                    question_ids=list(self.generate_result_ids),
                )
            elif status == "failed":
                job = job_payload(job_id, status="failed", error="pipeline gave up")
            else:
                job = job_payload(job_id, status=status)
            self.jobs[job_id] = job
        return httpx.Response(200, json=job)
