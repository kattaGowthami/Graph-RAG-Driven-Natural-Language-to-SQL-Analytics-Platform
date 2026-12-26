"""Memory of past questions: finds earlier answers of the same user, by meaning, by words and by date.

Nothing here calls a chat model. The app shows saved answers with their date, so it cannot invent a memory.
Rules: only the user's own questions, only chats that are not deleted, only answers that worked.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.app_db import session_scope
from app.db.models import ChatSession, QueryRun, RunMemory
from app.llm.embeddings import EmbeddingError, LangChainEmbedder, create_embedder
from app.schemas.api import PastAnswer

log = logging.getLogger(__name__)

MAX_RUNS = 2000  # newest answers searched per user
EMBED_PER_SEARCH = 200  # a long history is indexed over a few searches instead of one very slow one
MIN_WORD_SCORE = 0.5  # half of the topic words appear in the old question or answer
SCORE_WINDOW = 0.12  # drop matches much weaker than the best one

# --------------------------------------------------------------------------- understanding the request

_AGO = (r"(?:\d+|a|one|two|three|four|five|six|seven|few|a few|some|couple of|a couple of)\s+"
        r"(?:days?|weeks?|months?)\s+(?:ago|back)")
_WHEN = rf"(?:today|yesterday|this week|last week|this month|last month|{_AGO}|earlier|before|previously|last time)"
_TALKED = r"(?:discuss(?:ed)?|talk(?:ed)? about|spoke about|speak about|chat(?:ted)? about)"
_ASKED = rf"ask(?:ed)?(?:\s+you)?(?=\s+(?:about|for|on|you)\b|\s+{_WHEN}|\W*$)"
_THING = (r"(?:things?|questions?|answers?|reports?|analys[ie]s|charts?|results?|numbers?|conversations?|chats?"
          r"|discussions?|something|what)")

# Whole-message patterns. "What did we sell last week?" and "revenue of the carriers we discussed" must not match:
# those need new data.
_RECALL = re.compile(
    rf"^\W*(?:(?:hey|hi|ok|okay|so|and|please|can you|could you)\W+)*(?:"
    rf"(?:{_WHEN}\W+)?what (?:all )?(?:did|have|had|was it) (?:we|i|you) (?:already |ever )?"
    rf"(?:{_TALKED}|{_ASKED}|f(?:ind|ound)(?: out)?\b|conclude[d]?\b|say about|said about|tell me about|told me about)"
    rf"|(?:did|have|had) (?:we|i) (?:already |ever |not )?(?:{_TALKED}|{_ASKED})"
    rf"|(?:do you )?remember (?:when|what|the|that|our|my) .*\b(?:we|i|you)\b"
    rf"|remind me (?:what|of what|about what|about the|of the) .*\b(?:we|i|you)\b"
    rf"|(?:{_WHEN}\W+)(?:we|i) (?:had )?(?:{_TALKED}|{_ASKED})"
    rf"|(?:we|i) (?:had |have )?(?:already )?(?:{_TALKED}|{_ASKED}).*\b{_WHEN}"
    rf"|(?:what|which|where|show|find|open|get|bring|search|look)\b[^?]{{0,40}}?\b{_THING}\s+"
    rf"(?:that\s+)?(?:we|i)\s+(?:had\s+|have\s+)?(?:{_TALKED}|{_ASKED}|had\b)"
    rf"|(?:show|find|open|list|search|get|bring)\b[^?]{{0,20}}?\b(?:my|our)\s+(?:old|past|previous|earlier)\s+{_THING}"
    rf")", re.IGNORECASE)

_STOP = frozenset(
    "a an the and or of in on at to for from by with about is are was were be been do does did have has had we i you "
    "me my our us it its that this these those what which who whom whose where when why how show find open get bring "
    "list search look tell say said told remind remember discuss discussed discussion talk talked spoke speak chat "
    "chatted conversation conversations ask asked question questions answer answers thing things something old past "
    "previous previously earlier before last time already ever can could would please hey hi ok okay so found conclude "
    "concluded all any some not out there back up".split())

_WORD_NUMBERS = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}


def is_recall_request(message: str) -> bool:
    """True when the user asks for something from an earlier conversation, not for new data."""
    return bool(_RECALL.search(" ".join(message.split())))


@dataclass(frozen=True)
class Period:
    label: str
    start: dt.date
    end: dt.date  # inclusive


def find_period(text: str, today: dt.date) -> tuple[Period | None, str]:
    """The days the user means, and the text without those words."""
    monday = today - dt.timedelta(days=today.weekday())
    first = today.replace(day=1)
    before_first = first - dt.timedelta(days=1)
    fixed = (
        ("today", Period("today", today, today)),
        ("yesterday", Period("yesterday", today - dt.timedelta(days=1), today - dt.timedelta(days=1))),
        ("this week", Period("this week", monday, today)),
        ("last week", Period("last week", monday - dt.timedelta(days=7), monday - dt.timedelta(days=1))),
        ("this month", Period("this month", first, today)),
        ("last month", Period("last month", before_first.replace(day=1), before_first)),
    )
    for words, period in fixed:
        if m := re.search(rf"\b{words}\b", text, re.IGNORECASE):
            return period, text[:m.start()] + " " + text[m.end():]
    if m := re.search(rf"\b{_AGO}\b", text, re.IGNORECASE):
        rest = text[:m.start()] + " " + text[m.end():]
        said = m.group(0).lower()
        amount = next((int(w) if w.isdigit() else _WORD_NUMBERS[w] for w in said.split()
                       if w.isdigit() or w in _WORD_NUMBERS), None)
        if amount is None or "few" in said or "couple" in said or "some" in said:
            return None, rest  # "some days back" names no real period: search everything
        unit = 1 if "day" in said else 7 if "week" in said else 30
        slack = 0 if unit == 1 and amount <= 2 else 1 if unit == 1 else unit // 2  # people remember roughly
        try:
            day = today - dt.timedelta(days=amount * unit)
            return Period(said, day - dt.timedelta(days=slack), min(today, day + dt.timedelta(days=slack))), rest
        except OverflowError:
            return None, rest
    return None, text


def _stem(word: str) -> str:
    for end in ("ies", "ing", "ed", "es", "s"):
        if word.endswith(end) and len(word) - len(end) >= 3:
            return word[: -len(end)] + ("y" if end == "ies" else "")
    return word


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[^\W_]+", text.lower()) if w not in _STOP]


def topic_of(text: str) -> str:
    return " ".join(_words(text))


# --------------------------------------------------------------------------- searching


@dataclass
class Recall:
    run_ids: list[uuid.UUID] = field(default_factory=list)
    message: str = ""


@lru_cache
def get_embedder() -> LangChainEmbedder | None:
    try:
        return create_embedder()
    except EmbeddingError as e:
        log.warning("Past questions are searched by words only: %s", e)
        return None


def _memory_text(run: QueryRun) -> str:
    chart_title = (run.chart_spec or {}).get("title") or ""
    question = run.standalone_question or run.question
    return "\n".join(t for t in (question, chart_title, run.answer_text or "") if t)[:2000]


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b):
        return 0.0
    norm = math.sqrt(sum(x * x for x in a) * sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / norm if norm else 0.0


def _own_runs(user_id: uuid.UUID):
    return (select(QueryRun)
            .join(ChatSession, ChatSession.id == QueryRun.session_id)
            .where(QueryRun.user_id == user_id, ChatSession.user_id == user_id, ChatSession.is_deleted.is_(False),
                   QueryRun.status == "success"))


def _meaning_scores(topic: str, texts: dict[uuid.UUID, str], embedder: LangChainEmbedder) -> dict[uuid.UUID, float]:
    """Similarity of each old answer to the topic. Answers not indexed yet are embedded and stored first."""
    label = embedder.label
    with session_scope() as db:
        vectors = {m.run_id: m.embedding for m in db.scalars(
            select(RunMemory).where(RunMemory.run_id.in_(texts), RunMemory.model == label))}
    missing = [i for i in texts if i not in vectors][:EMBED_PER_SEARCH]
    if missing:
        new = dict(zip(missing, embedder.embed_documents([texts[i] for i in missing]), strict=True))
        vectors |= new
        try:
            with session_scope() as db:
                for run_id, vector in new.items():
                    db.merge(RunMemory(run_id=run_id, model=label, embedding=vector))
        except SQLAlchemyError:  # e.g. a second search stored the same rows first: the scores are still right
            log.warning("Could not store the memory index", exc_info=True)
    query = embedder.embed_query(topic)
    return {i: _cosine(query, v) for i, v in vectors.items()}


def _match(topic: str, texts: dict[uuid.UUID, str], embedder: LangChainEmbedder | None,
           min_score: float) -> list[uuid.UUID]:
    """Ids of the matching answers, best first."""
    wanted = {_stem(w) for w in _words(topic)}
    words = {i: len(wanted & {_stem(w) for w in _words(t)}) / len(wanted) for i, t in texts.items()}
    meaning: dict[uuid.UUID, float] = {}
    if embedder is not None:
        try:
            meaning = _meaning_scores(topic, texts, embedder)
        except EmbeddingError as e:
            log.warning("Searching past questions by words only: %s", e)
    # An exact word is strong evidence, so a full word match counts as much as a very close meaning.
    scores = {i: meaning.get(i, 0.0) + 0.3 * words[i] for i in texts
              if meaning.get(i, 0.0) >= min_score or words[i] >= MIN_WORD_SCORE}
    if not scores:
        return []
    best = max(scores.values())
    return [i for i in sorted(scores, key=scores.__getitem__, reverse=True) if scores[i] >= best - SCORE_WINDOW]


def search_past(user_id: uuid.UUID, request: str, *, limit: int = 5, exclude_run: uuid.UUID | None = None,
                embedder: LangChainEmbedder | None | Callable[[], LangChainEmbedder | None] = get_embedder,
                now: dt.datetime | None = None) -> Recall:
    """Find earlier answers of this user that fit the request, e.g. "what did we find about late carriers last week"."""
    now = now or dt.datetime.now().astimezone()
    period, rest = find_period(request, now.date())
    topic = topic_of(rest)
    with session_scope() as db:
        runs = [r for r in db.scalars(_own_runs(user_id).order_by(QueryRun.started_at.desc()).limit(MAX_RUNS))
                if r.id != exclude_run]
        texts = {r.id: _memory_text(r) for r in runs}
        asked = {r.id: " ".join(r.question.lower().split()) for r in runs}
        days = {r.id: r.started_at.astimezone(now.tzinfo).date() for r in runs}
    if not texts:
        return Recall(message="You have no saved answers yet.")

    if topic:
        found = _match(topic, texts, embedder() if callable(embedder) else embedder, get_settings().memory_min_score)
    else:
        found = list(texts)  # only a time was given ("what did we discuss yesterday"): newest first
    seen: set[tuple[str, dt.date]] = set()  # the same question asked twice on one day is shown once
    found = [i for i in found if (key := (asked[i], days[i])) not in seen and not seen.add(key)]
    if not found:
        return Recall(message="I found nothing about that in your past questions. Try other words, or ask it as a "
                              "new question.")
    if period is not None:
        inside = [i for i in found if period.start <= days[i] <= period.end]
        if not inside:
            if not topic:
                return Recall(message=f"I found no saved answers from {period.label}.")
            return Recall(found[:limit], f"I found nothing about that from {period.label}, but you asked about it on "
                                         "other days.")
        found = inside
    return Recall(found[:limit], "Here is what I found in your past questions. The numbers are from the day you "
                                 "asked; run a question again to get today's.")


def past_answers(db: Session, user_id: uuid.UUID, run_ids: list[uuid.UUID]) -> list[PastAnswer]:
    """Saved answers to show, in the given order. Deleted chats and other people's answers are left out."""
    if not run_ids:
        return []
    rows = {r.id: r for r in db.scalars(_own_runs(user_id).where(QueryRun.id.in_(run_ids)))}
    chats = {c.id: c for c in db.scalars(select(ChatSession).where(
        ChatSession.id.in_({r.session_id for r in rows.values()})))}
    out = []
    for run in (rows[i] for i in run_ids if i in rows):
        # A follow-up such as "only for 2025" cannot be asked again on its own; its rewritten form can.
        first = db.scalar(select(QueryRun.id).where(QueryRun.session_id == run.session_id)
                          .order_by(QueryRun.started_at).limit(1)) == run.id
        out.append(PastAnswer(run_id=run.id, session_id=run.session_id, session_title=chats[run.session_id].title,
                              question=run.question, answer=run.answer_text or "", asked_at=run.started_at,
                              ask_again=run.question if first else run.standalone_question))
    return out
