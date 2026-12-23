from __future__ import annotations

from pydantic import BaseModel


class AnswerRequest(BaseModel):
    text: str
    admin_token: str
