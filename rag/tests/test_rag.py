import os
import sqlite3
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

os.environ["HOLLY_RAG_DATA"] = "/tmp/holly-rag-test"
os.environ["AWS_EC2_METADATA_DISABLED"] = "true"

import holly_rag.main as module


class FakeCollection:
    def count(self):
        return 0

    def get(self, **kwargs):
        return {"ids": []}

    def upsert(self, **kwargs):
        return None

    def query(self, **kwargs):
        return {"documents": [["Reset with button 3."]], "metadatas": [[{"source_url": "https://example.com/manual.pdf", "page": 2}]], "distances": [[0.2]]}


module.collection = FakeCollection()
module.init_store = lambda: None
module.bedrock = Mock()
module.bedrock.invoke_model.return_value = {"body": Mock(read=lambda: b'{"embedding": [0.1, 0.2]}')}
module.bedrock.converse.return_value = {"output": {"message": {"content": [{"text": "Press button 3 (page 2)."}]}}}

def test_health():
    body = module.health()
    assert body["vector_store"] == "ok"


def test_chat_grounded():
    module.indexed_profiles = lambda: []
    body = module.chat(module.ChatRequest(message="How do I reset it?"))
    assert body["grounded"] is True
    assert body["sources"][0]["page"] == 2


def test_chat_without_evidence():
    module.collection.query = lambda **kwargs: {"documents": [[]], "metadatas": [[]], "distances": [[]]}
    body = module.chat(module.ChatRequest(message="Unknown question"))
    assert body["grounded"] is False
    assert "couldn't find" in body["answer"]


def test_chunk_overlap():
    pieces = module.chunks("a" * 1400)
    assert len(pieces) == 2


def test_connect_db_migrates_legacy_documents(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DATA_PATH", tmp_path)
    monkeypatch.setattr(module, "DB_PATH", tmp_path / "documents.db")
    with sqlite3.connect(module.DB_PATH) as conn:
        conn.execute("""CREATE TABLE documents (
            source_url TEXT PRIMARY KEY, title TEXT, sha256 TEXT, page_count INTEGER,
            chunk_count INTEGER, status TEXT NOT NULL, error TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )""")
        conn.execute("INSERT INTO documents(source_url,status,created_at,updated_at) VALUES(?, 'indexed', ?, ?)",
                     ("https://example.com/legacy.pdf", "now", "now"))
    with module.connect_db() as conn:
        row = conn.execute("SELECT * FROM documents").fetchone()
        columns = {item["name"] for item in conn.execute("PRAGMA table_info(documents)")}
    assert {"appliance_type", "manufacturer", "model"} <= columns
    assert row["appliance_type"] == "unknown"


def test_ingest_request_validates_appliance_metadata():
    request = module.IngestRequest(
        url="https://example.com/manual.pdf",
        appliance_type="washer_dryer",
        manufacturer="  Bosch   Home ",
        model=" WNA 134 U0GB ",
    )
    assert request.appliance_type.value == "washer_dryer"
    assert request.manufacturer == "Bosch Home"
    assert request.model == "wna134u0gb"

    with pytest.raises(ValidationError):
        module.IngestRequest(
            url="https://example.com/manual.pdf",
            appliance_type="washer-dryer",
            manufacturer="Bosch",
        )


def test_ingest_stores_metadata_in_sqlite_and_chroma(tmp_path, monkeypatch):
    upsert = {}
    collection = FakeCollection()
    collection.upsert = lambda **kwargs: upsert.update(kwargs)
    page = Mock(extract_text=lambda: "Reset instructions")
    monkeypatch.setattr(module, "DATA_PATH", tmp_path)
    monkeypatch.setattr(module, "DB_PATH", tmp_path / "documents.db")
    monkeypatch.setattr(module, "collection", collection)
    monkeypatch.setattr(module, "download_pdf", lambda _url: (b"%PDF-1.0", ""))
    monkeypatch.setattr(module, "PdfReader", lambda _path: Mock(pages=[page]))
    monkeypatch.setattr(module, "embed", lambda texts: [[0.1] for _ in texts])

    module.ingest("https://example.com/manual.pdf", "dishwasher", "Bosch", "smv4", "Use guide")

    assert upsert["metadatas"][0]["appliance_type"] == "dishwasher"
    assert upsert["metadatas"][0]["manufacturer"] == "Bosch"
    assert upsert["metadatas"][0]["model"] == "smv4"
    with module.connect_db() as conn:
        row = conn.execute("SELECT * FROM documents").fetchone()
    assert row["manufacturer"] == "Bosch"
    assert row["model"] == "smv4"


def test_infer_appliance_filters_dishwasher():
    module.indexed_profiles = lambda: [
        {"source_url": "dishwasher", "title": None, "appliance_type": "dishwasher", "manufacturer": "Bosch", "model": "smi1"},
        {"source_url": "washer-dryer", "title": None, "appliance_type": "washer_dryer", "manufacturer": "Bosch", "model": "wna1"},
    ]
    route = module.infer_appliance("How do I reset the Bosch dishwasher?")
    assert route["choices"] == []
    assert {"appliance_type": "dishwasher"} in route["where"]["$and"]
    assert {"manufacturer": "Bosch"} in route["where"]["$and"]


def test_infer_appliance_asks_between_legacy_documents():
    module.indexed_profiles = lambda: [
        {"source_url": "one", "title": "Dishwasher manual", "appliance_type": "unknown", "manufacturer": "", "model": ""},
        {"source_url": "two", "title": "Washer dryer manual", "appliance_type": "unknown", "manufacturer": "", "model": ""},
    ]
    route = module.infer_appliance("How do I reset it?")
    assert route["choices"] == [
        {"source_url": "one", "label": "Dishwasher manual"},
        {"source_url": "two", "label": "Washer dryer manual"},
    ]


def test_infer_appliance_asks_when_ambiguous():
    module.indexed_profiles = lambda: [
        {"source_url": "dishwasher", "title": None, "appliance_type": "dishwasher", "manufacturer": "Bosch", "model": "smi1"},
        {"source_url": "washer-dryer", "title": None, "appliance_type": "washer_dryer", "manufacturer": "Bosch", "model": "wna1"},
    ]
    route = module.infer_appliance("How do I clean my Bosch appliance?")
    assert len(route["choices"]) == 2
    assert route["where"] is None


def test_chat_returns_clarification_before_model_call():
    module.indexed_profiles = lambda: [
        {"source_url": "dishwasher", "title": None, "appliance_type": "dishwasher", "manufacturer": "Bosch", "model": ""},
        {"source_url": "washer-dryer", "title": None, "appliance_type": "washer_dryer", "manufacturer": "Bosch", "model": ""},
    ]
    body = module.chat(module.ChatRequest(message="How do I reset it?"))
    assert body["clarification"] is True
    assert body["grounded"] is False
    assert len(body["choices"]) == 2
