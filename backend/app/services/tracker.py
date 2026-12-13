"""Writes process-level (query_runs) and model-level (agent_steps) logs to the app database."""

from __future__ import annotations

import logging
import threading
import uuid
from typing import Any

from pydantic import BaseModel

from app.db.app_db import session_scope
from app.db.models import AgentStep
from app.schemas.agents import LLMUsage

log = logging.getLogger(__name__)

_MAX_TEXT = 20_000


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, str) and len(value) > _MAX_TEXT:
        return value[:_MAX_TEXT] + "…[truncated]"
    return value


class RunTracker:
    """One tracker per run. Thread-safe: chart and insight agents run in parallel."""

    def __init__(self, run_id: uuid.UUID) -> None:
        self.run_id = run_id
        self._order = 0
        self._lock = threading.Lock()
        self.prompt_tokens = 0
        self.completion_tokens = 0

    def record(
        self,
        *,
        node: str,
        agent: str,
        status: str,
        latency_ms: int,
        usage: LLMUsage | None = None,
        model: str | None = None,
        attempt: int | None = None,
        input: dict[str, Any] | None = None,
        output: Any = None,
        error: str | None = None,
    ) -> None:
        with self._lock:
            self._order += 1
            order = self._order
            if usage:
                self.prompt_tokens += usage.prompt_tokens
                self.completion_tokens += usage.completion_tokens
        step = AgentStep(
            run_id=self.run_id,
            step_order=order,
            node=node,
            agent=agent,
            model=usage.model if usage else model,
            status=status,
            attempt=attempt,
            input=_jsonable(input) if input is not None else None,
            output=_jsonable(output if isinstance(output, dict | type(None)) else {"value": output}),
            error=error,
            prompt_tokens=usage.prompt_tokens if usage else None,
            completion_tokens=usage.completion_tokens if usage else None,
            latency_ms=usage.latency_ms if usage and usage.latency_ms else latency_ms,
        )
        try:
            self._persist(step)
        except Exception:  # logging must never break the answer
            log.exception("Failed to record agent step %s for run %s", node, self.run_id)

    def _persist(self, step: AgentStep) -> None:
        with session_scope() as db:
            db.add(step)
