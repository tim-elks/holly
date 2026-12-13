import os
from unittest.mock import Mock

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
