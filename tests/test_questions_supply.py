"""Question supply: stored questions first, one generate job, shuffle on serve."""

import asyncio
import random

import pytest

from tests.fakes import API_KEY, FakeTriviaService, question_payload
from trivia_bot.questions.client import TriviaServiceClient
from trivia_bot.questions.errors import NotEnoughQuestions
from trivia_bot.questions.models import QuestionResponse, QuestionType
from trivia_bot.questions.supply import QuestionSupply, serve_question


async def _no_sleep(_seconds: float) -> None:
    return None


def make_supply(
    fake: FakeTriviaService, rng: random.Random | None = None
) -> QuestionSupply:
    client = TriviaServiceClient(
        "http://trivia_service:8000",
        API_KEY,
        timeout=1.0,
        job_deadline=1.0,
        poll_interval=0.0,
        transport=fake.transport(),
        sleep=_no_sleep,
    )
    return QuestionSupply(client, rng=rng or random.Random(0))


def test_stored_questions_fill_the_game_without_generate():
    fake = FakeTriviaService()
    fake.questions = [question_payload(1), question_payload(2), question_payload(3)]
    supply = make_supply(fake)

    async def run():
        async with supply._client:
            return await supply.questions_for_game(
                2, "geography", "medium", ["multiple_choice"], []
            )

    questions = asyncio.run(run())
    assert [question.id for question in questions] == [1, 2]
    assert fake.calls("POST", "/generate") == 0


def test_shortfall_filled_by_generation():
    fake = FakeTriviaService()
    fake.questions = [question_payload(1)]
    fake.generate_result_ids = [2, 3]
    fake.job_status_sequence = ["completed"]
    supply = make_supply(fake)

    async def run():
        async with supply._client:
            return await supply.questions_for_game(
                3, "geography", "medium", ["multiple_choice"], []
            )

    questions = asyncio.run(run())
    assert sorted(question.id for question in questions) == [1, 2, 3]
    assert fake.calls("POST", "/generate") == 1


def test_shortfall_that_is_not_filled_raises():
    fake = FakeTriviaService()
    fake.questions = [question_payload(1)]
    fake.generate_result_ids = []
    fake.job_status_sequence = ["completed"]
    supply = make_supply(fake)

    async def run():
        async with supply._client:
            await supply.questions_for_game(
                3, "geography", "medium", ["multiple_choice"], []
            )

    with pytest.raises(NotEnoughQuestions) as caught:
        asyncio.run(run())
    assert caught.value.needed == 3
    assert [question.id for question in caught.value.questions] == [1]
    assert fake.calls("POST", "/generate") == 1


def test_failed_generate_still_raises_not_enough_when_some_are_stored():
    fake = FakeTriviaService()
    fake.questions = [question_payload(1)]
    fake.fail_generate_job = True
    fake.job_status_sequence = ["failed"]
    supply = make_supply(fake)

    async def run():
        async with supply._client:
            await supply.questions_for_game(
                2, "geography", "medium", ["multiple_choice"], []
            )

    with pytest.raises(NotEnoughQuestions) as caught:
        asyncio.run(run())
    assert [question.id for question in caught.value.questions] == [1]


def test_exclude_ids_are_not_served_again():
    fake = FakeTriviaService()
    fake.questions = [question_payload(1), question_payload(2)]
    supply = make_supply(fake)

    async def run():
        async with supply._client:
            return await supply.questions_for_game(
                1, "geography", "medium", ["multiple_choice"], [1]
            )

    questions = asyncio.run(run())
    assert [question.id for question in questions] == [2]


def test_multiple_choice_choices_are_shuffled_on_serve():
    question = QuestionResponse.model_validate(question_payload(1))
    original = list(question.choices or [])
    served = serve_question(question, random.Random(1))
    expected = list(original)
    random.Random(1).shuffle(expected)
    assert served.choices == expected
    assert served.correct_answer == question.correct_answer
    assert served.choices != original


def test_true_false_stays_true_then_false():
    question = QuestionResponse.model_validate(
        question_payload(2, qtype="true_false", answer="False")
    )
    served = serve_question(question, random.Random(99))
    assert served.type == QuestionType.TRUE_FALSE
    assert served.choices == ["True", "False"]
    assert served.correct_answer == "False"


def test_supply_shuffles_multiple_choice_when_serving_a_game():
    fake = FakeTriviaService()
    fake.questions = [question_payload(1)]
    supply = make_supply(fake, rng=random.Random(1))

    async def run():
        async with supply._client:
            return await supply.questions_for_game(
                1, "geography", "medium", ["multiple_choice"], []
            )

    questions = asyncio.run(run())
    assert questions[0].choices is not None
    assert sorted(questions[0].choices) == ["Lille", "Lyon", "Nice", "Paris"]
