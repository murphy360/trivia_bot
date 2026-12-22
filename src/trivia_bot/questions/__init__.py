"""Questions from trivia_service: the HTTP client and the supply for a game."""

from trivia_bot.questions.client import TriviaServiceClient
from trivia_bot.questions.errors import NotEnoughQuestions, QuestionServiceUnavailable
from trivia_bot.questions.models import JobResponse, QuestionResponse
from trivia_bot.questions.supply import (
    QuestionSupply,
    questions_for_game,
    serve_question,
)

__all__ = [
    "JobResponse",
    "NotEnoughQuestions",
    "QuestionResponse",
    "QuestionServiceUnavailable",
    "QuestionSupply",
    "TriviaServiceClient",
    "questions_for_game",
    "serve_question",
]
