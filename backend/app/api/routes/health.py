"""Database and LLM status."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.api.dependencies import DB, CurrentUser
from app.config import get_settings
from app.datasources import get_datasource
from app.datasources.change_writer import get_change_writer
from app.llm import get_agent_llm
from app.schemas.api import AgentModelOut, DatasetOut, HealthOut
from app.services.metadata import load_catalog
from app.services.reference_date import get_as_of

router = APIRouter(prefix="/api")


@router.get("/health", response_model=HealthOut, tags=["health"])
def health(db: DB) -> HealthOut:
    s = get_settings()
    app_ok = domain_ok = False
    try:
        db.execute(select(1))
        app_ok = True
    except Exception:  # noqa: BLE001
        pass
    ds = get_datasource()
    try:
        domain_ok = ds.ping()
    except Exception:  # noqa: BLE001
        pass
    agents = [AgentModelOut(**a.model_dump()) for a in get_agent_llm().status()]
    problems = [f"{a.agent} ({a.provider}:{a.model}): {a.problem}" for a in agents if not a.ok]
    llm_ok = not problems
    return HealthOut(status="ok" if app_ok and domain_ok and llm_ok else "degraded", app_db=app_ok,
                     domain_db=domain_ok, domain_dialect=ds.display_name, llm=llm_ok, agents=agents,
                     models_missing=problems, schema_context_mode=s.schema_context_mode,
                     data_as_of=get_as_of(s, ds) if domain_ok else None,
                     changes_enabled=get_change_writer() is not None)


@router.get("/dataset", response_model=DatasetOut, tags=["health"])
def dataset(user: CurrentUser) -> DatasetOut:
    info = load_catalog().dataset
    return DatasetOut(starter_questions=info.starter_questions, change_example=info.change_example)
