from typing import Any

from fastapi import APIRouter, status

from controllers.QuestionController import QuestionController
from helpers.dependencies import DatabaseDep, RedisDep, SettingsDep

from .schemes.question_schemes import AnswerRequest

router = APIRouter(prefix="/questions", tags=["questions"])


@router.get("")
async def list_questions(settings: SettingsDep, db: DatabaseDep) -> list[dict[str, Any]]:
    """The questions that wait: about a mission text that is not clear, and a stuck robot's (Part E: may its box go
    to another place than its goal?)."""
    return await QuestionController(settings).list_questions(db)


@router.post("/{question_id}/answer", status_code=status.HTTP_202_ACCEPTED)
async def answer_question(
    question_id: str, body: AnswerRequest, settings: SettingsDep, db: DatabaseDep, redis: RedisDep
) -> dict[str, str]:
    """Answer in plain words. When the answer is not clear, a new question with the same id appears in the list."""
    return await QuestionController(settings).answer(
        question_id, body.text, body.admin_token, db, redis
    )
