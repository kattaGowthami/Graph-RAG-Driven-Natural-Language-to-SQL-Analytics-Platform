"""Memory of past questions: what counts as a memory question, which days are meant, and how answers are matched."""

import datetime as dt
import uuid

import pytest

from app.graph.builder import build_graph
from app.graph.state import AgentState
from app.llm.embeddings import EmbeddingError
from app.services import memory
from app.services.memory import Recall, find_period, is_recall_request, topic_of
from tests.test_graph import FakeLLM

TODAY = dt.date(2026, 12, 23)  # a Wednesday


@pytest.mark.parametrize("message", [
    "What did we discuss about carriers?",
    "what did we find about late carriers last week",
    "what did i ask yesterday?",
    "did we talk about suppliers?",
    "Did I ask about overdue invoices before?",
    "remind me what we found about stock",
    "last week we discussed carriers, what was the answer",
    "show me my previous questions about revenue",
    "what was the thing we discussed some days back about suppliers",
    "find the report we had about invoices",
    "do you remember what we said about returns",
    "we talked about late deliveries 3 days ago",
])
def test_memory_questions(message):
    assert is_recall_request(message)


@pytest.mark.parametrize("message", [
    "What did we sell last week?",
    "what did we spend on suppliers last month",
    "Show revenue for the carriers we discussed",
    "Which products did we order yesterday?",
    "how many customers have we lost",
    "show me the previous month",
    "compare with last week",
    "explain the chart",
    "show our past orders",
    "Did we receive all orders last week?",
    "what did suppliers ask for",
])
def test_data_questions_are_not_memory_questions(message):
    assert not is_recall_request(message)


@pytest.mark.parametrize(("text", "start", "end"), [
    ("yesterday", dt.date(2026, 12, 22), dt.date(2026, 12, 22)),
    ("last week", dt.date(2026, 12, 14), dt.date(2026, 12, 20)),
    ("last month", dt.date(2026, 11, 1), dt.date(2026, 11, 30)),
    ("5 days ago", dt.date(2026, 12, 17), dt.date(2026, 12, 19)),
    ("two weeks back", dt.date(2026, 12, 6), dt.date(2026, 12, 12)),
])
def test_periods(text, start, end):
    period, rest = find_period(f"carriers {text}", TODAY)
    assert (period.start, period.end) == (start, end)
    assert rest.strip() == "carriers"


def test_vague_time_searches_everything():
    period, rest = find_period("what did we discuss some days back about carriers", TODAY)
    assert period is None and topic_of(rest) == "carriers"
    assert find_period("carriers 99999999999 days ago", TODAY)[0] is None


class FakeEmbedder:
    label = "fake"


def _match(topic, texts, scores=None, monkeypatch=None):
    if scores is not None:
        monkeypatch.setattr(memory, "_meaning_scores", scores)
    return memory._match(topic, texts, FakeEmbedder() if scores else None, 0.56)


def test_words_only_search_and_no_match():
    a, b = uuid.uuid4(), uuid.uuid4()
    texts = {a: "Which carriers are late?", b: "Monthly revenue"}
    assert _match("carrier", texts) == [a]
    assert _match("salaries", texts) == []


def test_meaning_finds_other_words_and_weak_scores_are_ignored(monkeypatch):
    a, b = uuid.uuid4(), uuid.uuid4()
    texts = {a: "Which carriers are late?", b: "Monthly revenue"}
    assert _match("shipping delays", texts, lambda *_: {a: 0.62, b: 0.5}, monkeypatch) == [a]
    assert _match("football", texts, lambda *_: {a: 0.52, b: 0.5}, monkeypatch) == []


def test_embedding_server_down_falls_back_to_words(monkeypatch):
    def down(*_):
        raise EmbeddingError("down")
    a = uuid.uuid4()
    assert _match("carriers", {a: "Which carriers are late?"}, down, monkeypatch) == [a]


def _run(recall, question="what did we discuss about carriers"):
    from app.config import Settings
    from app.graph.state import AgentDeps
    from app.services.metadata import FullSchemaProvider
    from tests.test_graph import MemoryTracker

    deps = AgentDeps(llm=FakeLLM({}), datasource=None, tracker=MemoryTracker(),
                     schema_provider=FullSchemaProvider(), settings=Settings(), recall=recall)
    return build_graph().invoke(AgentState(run_id="r", question=question), config={"configurable": {"deps": deps}})


def test_graph_answers_from_memory_without_a_model():
    run_id = uuid.uuid4()
    out = _run(lambda _: Recall([run_id], "Here it is"))  # FakeLLM has no answers, so any model call would fail
    assert (out["status"], out["answer_text"], out["recalled_run_ids"]) == ("answered", "Here it is", [str(run_id)])


def test_broken_search_is_not_reported_as_nothing_found():
    def broken(_):
        raise RuntimeError("db down")
    assert "couldn't search" in _run(broken)["answer_text"]
