"""Phase 1 tests for the Nexova RAG knowledge base (setup/embed/chunking).

Everything here is unit-level: Qdrant and the embeddings provider are replaced
with in-memory fakes, so the suite needs no network, no API key and no live
Qdrant instance.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data.process import rag


# --------------------------------------------------------------------------- #
# Fakes
# --------------------------------------------------------------------------- #


class FakeQdrant:
    def __init__(self, *, exists: bool = False) -> None:
        self.exists = exists
        self.deleted: list[str] = []
        self.created: list[tuple[str, object]] = []
        self.upserts: list[tuple[str, list]] = []

    def collection_exists(self, name: str) -> bool:
        return self.exists

    def delete_collection(self, name: str) -> None:
        self.deleted.append(name)
        self.exists = False

    def create_collection(self, collection_name: str, vectors_config) -> None:
        self.created.append((collection_name, vectors_config))
        self.exists = True

    def upsert(self, collection_name: str, points, wait: bool) -> None:
        self.upserts.append((collection_name, list(points)))


class _EmbeddingsResource:
    def __init__(self, vector, error: Exception | None = None) -> None:
        self.vector = vector
        self.error = error
        self.calls: list[tuple[str, str]] = []

    def create(self, *, model: str, input: str):
        self.calls.append((model, input))
        if self.error is not None:
            raise self.error
        if self.vector is None:
            return type("Response", (), {"data": []})()
        data_item = type("Embedding", (), {"embedding": list(self.vector)})()
        return type("Response", (), {"data": [data_item]})()


class _FakeOpenAI:
    def __init__(self, embeddings: _EmbeddingsResource) -> None:
        self.embeddings = embeddings


@pytest.fixture
def rag_env(monkeypatch):
    """Provide required model settings without touching the real .env file."""

    monkeypatch.setattr(rag, "_load_environment", lambda: None)
    monkeypatch.setenv("4GEEKS_API_KEY", "test-key")
    monkeypatch.setenv("4GEEKS_BASE_URL", "https://llm.example")
    monkeypatch.setenv("4GEEKS_EMBEDDING_MODEL", "test-embedding-model")
    monkeypatch.setenv("4GEEKS_LLM", "test-llm-model")
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.delenv("QDRANT_API_KEY", raising=False)
    monkeypatch.delenv("RAG_COLLECTION", raising=False)
    monkeypatch.delenv("RAG_MIN_SCORE", raising=False)


# --------------------------------------------------------------------------- #
# Documents + chunking
# --------------------------------------------------------------------------- #


def test_load_documents_reads_all_four_sources():
    documents = rag.load_documents()

    assert set(documents) == set(rag.SOURCE_DOCUMENTS.values())
    for text in documents.values():
        assert text.strip()


def test_load_documents_reports_missing_sources(tmp_path):
    with pytest.raises(FileNotFoundError):
        rag.load_documents(docs_dir=tmp_path)


def test_every_document_produces_at_least_three_chunks():
    chunks = rag.chunk_documents(rag.load_documents())

    per_document: dict[str, int] = {}
    for chunk in chunks:
        per_document[chunk.source_document] = (
            per_document.get(chunk.source_document, 0) + 1
        )

    assert set(per_document) == set(rag.SOURCE_DOCUMENTS.values())
    assert all(count >= 3 for count in per_document.values()), per_document


def test_chunk_payload_contains_briefing_fields_and_text():
    chunks = rag.chunk_documents(rag.load_documents())

    for chunk in chunks:
        payload = chunk.payload()
        assert set(payload) == {
            "company",
            "source_document",
            "section",
            "language",
            "chunk_index",
            "text",
        }
        assert payload["company"] == "nexova"
        assert payload["language"] == "en"
        assert payload["text"].strip()
        assert payload["section"].strip()


def test_point_ids_are_deterministic_and_unique():
    chunks = rag.chunk_documents(rag.load_documents())
    again = rag.chunk_documents(rag.load_documents())

    ids = [chunk.point_id for chunk in chunks]
    assert ids == [chunk.point_id for chunk in again]
    assert len(ids) == len(set(ids))


def test_chunk_text_is_self_contained_with_document_title():
    documents = rag.load_documents()
    for source_document, raw_text in documents.items():
        title = raw_text.splitlines()[0].lstrip("# ").strip()
        for chunk in rag.chunk_document(source_document, raw_text):
            assert title in chunk.text


# --------------------------------------------------------------------------- #
# embed()
# --------------------------------------------------------------------------- #


def test_embed_returns_a_float_vector_and_uses_embedding_model(rag_env, monkeypatch):
    resource = _EmbeddingsResource([0.1, 0.2, 0.3])
    monkeypatch.setattr(
        rag, "_openai_client", lambda: _FakeOpenAI(resource)
    )

    vector = rag.embed("  how much does training cost?  ")

    assert vector == [0.1, 0.2, 0.3]
    assert resource.calls == [
        ("test-embedding-model", "how much does training cost?")
    ]


def test_embed_rejects_empty_text(rag_env):
    with pytest.raises(ValueError):
        rag.embed("   ")


def test_embed_raises_when_provider_returns_no_data(rag_env, monkeypatch):
    monkeypatch.setattr(
        rag, "_openai_client", lambda: _FakeOpenAI(_EmbeddingsResource(None))
    )

    with pytest.raises(RuntimeError):
        rag.embed("question")


def test_embed_propagates_provider_errors(rag_env, monkeypatch):
    resource = _EmbeddingsResource([0.1], error=RuntimeError("gateway down"))
    monkeypatch.setattr(
        rag, "_openai_client", lambda: _FakeOpenAI(resource)
    )

    with pytest.raises(RuntimeError, match="gateway down"):
        rag.embed("question")


# --------------------------------------------------------------------------- #
# setup()
# --------------------------------------------------------------------------- #


def test_setup_indexes_every_chunk_with_payload(rag_env, monkeypatch):
    monkeypatch.setattr(rag, "embed", lambda text: [0.1, 0.2, 0.3])
    client = FakeQdrant(exists=False)

    summary = rag.setup(client=client)

    chunks = rag.chunk_documents(rag.load_documents())
    assert summary["chunks"] == len(chunks)
    assert summary["documents"] == 4
    assert summary["vector_size"] == 3
    assert summary["created"] is True
    assert len(client.created) == 1
    assert client.created[0][0] == "nexova_knowledge"

    points = [point for _, batch in client.upserts for point in batch]
    assert len(points) == len(chunks)
    assert {point.payload["source_document"] for point in points} == set(
        rag.SOURCE_DOCUMENTS.values()
    )
    assert all(len(point.vector) == 3 for point in points)


def test_setup_recreate_drops_existing_collection(rag_env, monkeypatch):
    monkeypatch.setattr(rag, "embed", lambda text: [0.1, 0.2, 0.3])
    client = FakeQdrant(exists=True)

    summary = rag.setup(client=client, recreate=True)

    assert client.deleted == ["nexova_knowledge"]
    assert summary["created"] is True
    assert summary["recreated"] is True


def test_setup_keeps_existing_collection_when_not_recreating(rag_env, monkeypatch):
    monkeypatch.setattr(rag, "embed", lambda text: [0.1, 0.2, 0.3])
    client = FakeQdrant(exists=True)

    summary = rag.setup(client=client, recreate=False)

    assert client.deleted == []
    assert client.created == []
    assert summary["created"] is False


def test_setup_is_idempotent_across_reruns(rag_env, monkeypatch):
    monkeypatch.setattr(rag, "embed", lambda text: [0.1, 0.2, 0.3])
    client = FakeQdrant(exists=False)

    rag.setup(client=client)
    ids_first = [point.id for _, batch in client.upserts for point in batch]
    client.upserts.clear()
    rag.setup(client=client)
    ids_second = [point.id for _, batch in client.upserts for point in batch]

    assert ids_first == ids_second
    assert len(ids_first) == len(set(ids_first))


def test_setup_rejects_missing_documents(rag_env, tmp_path):
    with pytest.raises(FileNotFoundError):
        rag.setup(client=FakeQdrant(), docs_dir=tmp_path)


def test_setup_rejects_empty_chunk_set(rag_env, monkeypatch):
    monkeypatch.setattr(rag, "chunk_documents", lambda documents: [])

    with pytest.raises(RuntimeError):
        rag.setup(client=FakeQdrant())
