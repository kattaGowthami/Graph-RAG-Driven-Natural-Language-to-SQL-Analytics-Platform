"""Search in the user's own past questions and answers."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import DB, CurrentUser
from app.schemas.api import PastSearch
from app.services.memory import past_answers, search_past

router = APIRouter(prefix="/api")


@router.get("/memory/search", response_model=PastSearch, tags=["sessions"])
def search_memory(db: DB, user: CurrentUser, q: Annotated[str, Query(min_length=2, max_length=300)]) -> PastSearch:
    found = search_past(user.id, q, limit=10)
    return PastSearch(message=found.message, answers=past_answers(db, user.id, found.run_ids))
