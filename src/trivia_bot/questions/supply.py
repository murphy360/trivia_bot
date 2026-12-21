"""Fetch questions for a game. Generate a shortfall once. Never wait without a bound."""

from __future__ import annotations

import logging
import random
from collections.abc import Sequence

from trivia_bot.questions.client import GENERATE_COUNT_MAX, TriviaServiceClient
from trivia_bot.questions.errors import NotEnoughQuestions, QuestionServiceUnavailable
from trivia_bot.questions.models import QuestionResponse, QuestionType

log = logging.getLogger(__name__)

DEFAULT_TYPES = (QuestionType.MULTIPLE_CHOICE, QuestionType.TRUE_FALSE)
TRUE_FALSE_CHOICES = ["True", "False"]


def serve_question(
    question: QuestionResponse, rng: random.Random | None = None
) -> QuestionResponse:
    """Return a copy ready to show. Multiple choice is shuffled. True/false stays True, False."""
    picker = rng or random.Random()
    if question.type == QuestionType.TRUE_FALSE:
        return question.model_copy(update={"choices": list(TRUE_FALSE_CHOICES)})
    if question.type == QuestionType.MULTIPLE_CHOICE and question.choices:
        choices = list(question.choices)
        picker.shuffle(choices)
        return question.model_copy(update={"choices": choices})
    return question


class QuestionSupply:
    """Questions for one game, from stored stock and at most one generate job."""

    def __init__(
        self,
        client: TriviaServiceClient,
        rng: random.Random | None = None,
    ) -> None:
        self._client = client
        self._rng = rng or random.Random()

    async def questions_for_game(
        self,
        n: int,
        category: str | None,
        difficulty: str | None,
        types: Sequence[str] | None,
        exclude_ids: Sequence[int] | None,
    ) -> list[QuestionResponse]:
        """Return n served questions, or raise NotEnoughQuestions with what we have."""
        wanted_types = _wanted_types(types)
        stored = await self._fetch(n, category, difficulty, wanted_types, exclude_ids)
        if len(stored) >= n:
            return self._serve(stored[:n])
        filled = await self._fill_shortfall(
            n, category, difficulty, wanted_types, exclude_ids, stored
        )
        if len(filled) >= n:
            return self._serve(filled[:n])
        raise NotEnoughQuestions(n, self._serve(filled))

    async def _fetch(
        self,
        n: int,
        category: str | None,
        difficulty: str | None,
        types: Sequence[str],
        exclude_ids: Sequence[int] | None,
    ) -> list[QuestionResponse]:
        found: list[QuestionResponse] = []
        seen: set[int] = set()
        difficulty_filter = None if difficulty in (None, "", "any") else difficulty
        for question_type in types:
            batch = await self._client.get_questions(
                category=category,
                difficulty=difficulty_filter,
                type=question_type,
                exclude_ids=exclude_ids,
                limit=n,
            )
            for question in batch:
                if question.id in seen:
                    continue
                seen.add(question.id)
                found.append(question)
                if len(found) >= n:
                    return found
        return found

    async def _fill_shortfall(
        self,
        n: int,
        category: str | None,
        difficulty: str | None,
        types: Sequence[str],
        exclude_ids: Sequence[int] | None,
        stored: list[QuestionResponse],
    ) -> list[QuestionResponse]:
        shortfall = min(n - len(stored), GENERATE_COUNT_MAX)
        topic = category or "general trivia"
        generate_category = category or "general"
        generate_difficulty = (
            "medium" if difficulty in (None, "", "any") else difficulty
        )
        generate_type = types[0]
        try:
            await self._client.generate(
                topic=topic,
                category=generate_category,
                difficulty=generate_difficulty,
                type=generate_type,
                count=shortfall,
            )
        except QuestionServiceUnavailable:
            log.warning("generate job did not fill the shortfall of %d", shortfall)
            return stored
        skip = list(exclude_ids or ())
        skip.extend(question.id for question in stored)
        extra = await self._fetch(n - len(stored), category, difficulty, types, skip)
        return stored + extra

    def _serve(self, questions: list[QuestionResponse]) -> list[QuestionResponse]:
        return [serve_question(question, self._rng) for question in questions]


async def questions_for_game(
    client: TriviaServiceClient,
    n: int,
    category: str | None,
    difficulty: str | None,
    types: Sequence[str] | None,
    exclude_ids: Sequence[int] | None,
    rng: random.Random | None = None,
) -> list[QuestionResponse]:
    """Fetch stored questions, generate a shortfall once, then serve them."""
    supply = QuestionSupply(client, rng=rng)
    return await supply.questions_for_game(n, category, difficulty, types, exclude_ids)


def _wanted_types(types: Sequence[str] | None) -> tuple[str, ...]:
    if not types:
        return tuple(item.value for item in DEFAULT_TYPES)
    return tuple(types)
