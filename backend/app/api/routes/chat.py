"""Ask a question: streamed (Server-Sent Events) or as one response."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.api.dependencies import CurrentUser
from app.schemas.api import ChatRequest, ChatResponse, MessageOut, StreamEvent
from app.services.chat_service import ChatError, run_chat_turn

router = APIRouter(prefix="/api")


@router.post("/chat/stream", tags=["chat"])
def chat_stream(body: ChatRequest, user: CurrentUser) -> StreamingResponse:
    """Server-Sent Events: `session`, then `progress` per agent step, then `final` (or `error`)."""
    events = run_chat_turn(user.id, body.question, body.session_id, user.role)
    try:  # surface ownership errors as HTTP errors before streaming starts
        first = next(events)
    except ChatError as e:
        raise HTTPException(e.status_code, e.detail) from e

    def sse() -> Iterator[str]:
        yield f"data: {first.model_dump_json()}\n\n"
        try:
            for event in events:
                yield f"data: {event.model_dump_json()}\n\n"
        except Exception as e:  # noqa: BLE001
            yield f"data: {StreamEvent(type='error', data={'detail': str(e)}).model_dump_json()}\n\n"

    return StreamingResponse(sse(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/chat", response_model=ChatResponse, tags=["chat"])
def chat(body: ChatRequest, user: CurrentUser) -> ChatResponse:
    final: StreamEvent | None = None
    try:
        for event in run_chat_turn(user.id, body.question, body.session_id, user.role):
            if event.type == "final":
                final = event
    except ChatError as e:
        raise HTTPException(e.status_code, e.detail) from e
    assert final is not None and final.data is not None
    d = final.data
    return ChatResponse(session_id=d["session_id"], session_title=d["session_title"],
                        user_message_id=d["user_message_id"],
                        assistant_message=MessageOut.model_validate(d["assistant_message"]))
