"""Errors the question client and supply raise. A game never waits on a hung call."""

from trivia_bot.questions.models import QuestionResponse


class QuestionServiceUnavailable(Exception):
    """trivia_service did not answer in time, refused the call, or failed a job."""


class NotEnoughQuestions(Exception):
    """The bank and one generate job together could not fill the game.

    `questions` holds what the supply did get, so the game can offer fewer rounds.
    """

    def __init__(self, needed: int, questions: list[QuestionResponse]) -> None:
        self.needed = needed
        self.questions = questions
        super().__init__(f"needed {needed} questions, got {len(questions)}")
