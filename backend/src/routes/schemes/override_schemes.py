from __future__ import annotations

from pydantic import BaseModel


class OverrideRequest(BaseModel):
    node: str
    admin_token: str
