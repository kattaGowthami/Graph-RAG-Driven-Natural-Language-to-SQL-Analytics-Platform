"""The app is not tied to one subject: dataset.yaml describes the connected data, and it may be missing."""

import shutil

from app.config import BACKEND_DIR
from app.graph import nodes, prompts
from app.services import metadata


def test_prompts_describe_the_connected_data():
    text = nodes._router_system()
    assert "front desk of a supply chain analytics assistant" in text and "invoice_lines" in text and "{" not in text


def test_another_database_changes_every_prompt(tmp_path, monkeypatch):
    (tmp_path / "tables.yaml").write_text(
        "schema: clinic\ntables:\n  - {name: visits, description: One visit, primary_key: visit_id, columns: []}\n")
    (tmp_path / "glossary.yaml").write_text("terms: []\n")
    catalog = metadata.load_catalog(tmp_path)
    assert catalog.dataset.subject == "business" and catalog.dataset.starter_questions == []

    (tmp_path / "dataset.yaml").write_text("subject: hospital\ntopics: patients and visits\nareas: visits or staff\n")
    metadata.load_catalog.cache_clear()
    catalog = metadata.load_catalog(tmp_path)
    monkeypatch.setattr(nodes, "load_catalog", lambda: catalog)
    assert "hospital analytics assistant" in nodes._router_system() and "visits (patients" in nodes._router_system()
    assert nodes._vague_question() == "Which part do you mean: visits or staff?"
    fixed = prompts.ROUTER_SYSTEM + prompts.SQL_SYSTEM + prompts.INSIGHT_SYSTEM + prompts.FOLLOW_UP_SYSTEM
    assert "supply chain" not in fixed


def test_metadata_without_dataset_file_still_loads(tmp_path):
    for name in ("tables.yaml", "glossary.yaml"):
        shutil.copy(BACKEND_DIR / "metadata" / name, tmp_path / name)
    assert metadata.load_catalog(tmp_path).dataset.subject == "business"
