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

from data.pipelines import rag as pipeline_rag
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


# --------------------------------------------------------------------------- #
# Phase 2 fakes: Qdrant search + generation chat
# --------------------------------------------------------------------------- #


class _Hit:
    def __init__(self, payload: dict, score: float) -> None:
        self.payload = payload
        self.score = score


class _QueryResponse:
    def __init__(self, points: list[_Hit]) -> None:
        self.points = points


class FakeSearchQdrant:
    def __init__(self, hits: list[_Hit]) -> None:
        self.hits = hits
        self.calls: list[dict] = []

    def query_points(
        self,
        *,
        collection_name,
        query,
        limit,
        with_payload,
        with_vectors,
    ):
        self.calls.append(
            {
                "collection_name": collection_name,
                "query": query,
                "limit": limit,
                "with_payload": with_payload,
                "with_vectors": with_vectors,
            }
        )
        return _QueryResponse(self.hits[:limit])


def _chat_response(content: str | None):
    if content is None:
        return type("Response", (), {"choices": []})()
    message = type("Message", (), {"content": content})()
    choice = type("Choice", (), {"message": message})()
    return type("Response", (), {"choices": [choice]})()


class _FakeChatCompletions:
    def __init__(
        self, response=None, error: Exception | None = None, stream=None
    ) -> None:
        self.response = response
        self.error = error
        self.stream = stream
        self.calls: list[dict] = []

    def create(self, *, model, messages, temperature, stream=False):
        self.calls.append(
            {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "stream": stream,
            }
        )
        if self.error is not None:
            raise self.error
        return self.stream if stream else self.response


class _FakeChatOpenAI:
    def __init__(self, completions: _FakeChatCompletions) -> None:
        self.chat = type("Chat", (), {"completions": completions})()


def _hit(source_document: str, text: str, score: float) -> _Hit:
    return _Hit(
        {
            "source_document": source_document,
            "section": "section",
            "text": text,
        },
        score,
    )


# --------------------------------------------------------------------------- #
# retrieve()
# --------------------------------------------------------------------------- #


def test_retrieve_returns_payloads_above_threshold(rag_env, monkeypatch):
    monkeypatch.setattr(rag, "embed", lambda text: [0.1, 0.2])
    client = FakeSearchQdrant(
        [
            _hit("pricing-model", "8-week programme starts at 6,200 USD", 0.91),
            _hit("service-lines", "irrelevant", 0.42),
        ]
    )

    results = pipeline_rag.retrieve(
        "how much does an 8 week program cost?", min_score=0.5, client=client
    )

    assert len(results) == 1
    assert results[0]["source_document"] == "pricing-model"
    assert results[0]["score"] == 0.91
    assert isinstance(results[0], dict)
    assert client.calls[0]["collection_name"] == "nexova_knowledge"
    assert client.calls[0]["limit"] == 5
    assert client.calls[0]["with_payload"] is True


def test_retrieve_returns_fewer_than_k_and_respects_k(rag_env, monkeypatch):
    monkeypatch.setattr(rag, "embed", lambda text: [0.1, 0.2])
    client = FakeSearchQdrant(
        [
            _hit("pricing-model", "a", 0.9),
            _hit("service-lines", "b", 0.1),
        ]
    )

    fewer = pipeline_rag.retrieve("q", k=5, min_score=0.5, client=client)
    assert len(fewer) == 1

    limited = pipeline_rag.retrieve("q", k=1, min_score=0.0, client=client)
    assert len(limited) == 1
    assert client.calls[-1]["limit"] == 1


def test_retrieve_uses_configured_default_threshold(rag_env, monkeypatch):
    monkeypatch.setenv("RAG_MIN_SCORE", "0.75")
    monkeypatch.setattr(rag, "embed", lambda text: [0.1])
    client = FakeSearchQdrant(
        [_hit("pricing-model", "keep", 0.8), _hit("service-lines", "drop", 0.7)]
    )

    results = pipeline_rag.retrieve("q", client=client)

    assert [item["text"] for item in results] == ["keep"]


def test_retrieve_rejects_empty_question(rag_env):
    with pytest.raises(ValueError):
        pipeline_rag.retrieve("   ", min_score=0.5, client=FakeSearchQdrant([]))


def test_retrieve_rejects_invalid_k(rag_env):
    with pytest.raises(ValueError):
        pipeline_rag.retrieve("q", k=0, min_score=0.5, client=FakeSearchQdrant([]))


def test_retrieve_rejects_invalid_threshold(rag_env):
    with pytest.raises(ValueError):
        pipeline_rag.retrieve(
            "q", min_score=1.5, client=FakeSearchQdrant([])
        )


# --------------------------------------------------------------------------- #
# generate_answer()
# --------------------------------------------------------------------------- #


def test_generate_answer_returns_model_output_with_context(rag_env, monkeypatch):
    completions = _FakeChatCompletions(
        response=_chat_response("The 8-week programme starts at 6,200 USD.")
    )
    monkeypatch.setattr(
        rag, "_openai_client", lambda: _FakeChatOpenAI(completions)
    )

    answer = pipeline_rag.generate_answer(
        "how much is the 8 week program?",
        [{"source_document": "pricing-model", "section": "Corporate training", "text": "8-week program: starting at 6,200 USD"}],
    )

    assert answer == "The 8-week programme starts at 6,200 USD."
    call = completions.calls[0]
    assert call["model"] == "test-llm-model"
    assert call["temperature"] == pipeline_rag.DEFAULT_TEMPERATURE
    assert "8-week program: starting at 6,200 USD" in call["messages"][1]["content"]
    assert "22%" in call["messages"][0]["content"]


def test_generate_answer_without_context_still_calls_model(rag_env, monkeypatch):
    completions = _FakeChatCompletions(
        response=_chat_response(
            "The knowledge base does not have that information."
        )
    )
    monkeypatch.setattr(
        rag, "_openai_client", lambda: _FakeChatOpenAI(completions)
    )

    answer = pipeline_rag.generate_answer("unrelated question", [])

    assert "does not have that information" in answer
    user_message = completions.calls[0]["messages"][1]["content"]
    assert "no relevant documents were retrieved" in user_message


def test_generate_answer_rejects_empty_question(rag_env):
    with pytest.raises(ValueError):
        pipeline_rag.generate_answer("  ", [])


def test_generate_answer_raises_when_model_returns_no_choices(rag_env, monkeypatch):
    completions = _FakeChatCompletions(response=_chat_response(None))
    monkeypatch.setattr(
        rag, "_openai_client", lambda: _FakeChatOpenAI(completions)
    )

    with pytest.raises(RuntimeError):
        pipeline_rag.generate_answer("q", [])


def test_generate_answer_raises_when_model_returns_empty_text(rag_env, monkeypatch):
    completions = _FakeChatCompletions(response=_chat_response("   "))
    monkeypatch.setattr(
        rag, "_openai_client", lambda: _FakeChatOpenAI(completions)
    )

    with pytest.raises(RuntimeError):
        pipeline_rag.generate_answer("q", [])


def test_generate_answer_propagates_provider_errors(rag_env, monkeypatch):
    completions = _FakeChatCompletions(error=RuntimeError("gateway down"))
    monkeypatch.setattr(
        rag, "_openai_client", lambda: _FakeChatOpenAI(completions)
    )

    with pytest.raises(RuntimeError, match="gateway down"):
        pipeline_rag.generate_answer("q", [])


def _delta_chunk(content: str | None):
    delta = type("Delta", (), {"content": content})()
    choice = type("Choice", (), {"delta": delta})()
    return type("Chunk", (), {"choices": [choice]})()


class _FakeDeltaStream:
    """Minimal stand-in for the OpenAI streaming response."""

    def __init__(self, tokens: list[str]) -> None:
        self.tokens = tokens
        self.closed = False

    def __iter__(self):
        # A usage-only chunk with no choices must be skipped.
        yield type("Chunk", (), {"choices": []})()
        for token in self.tokens:
            yield _delta_chunk(token)

    def close(self) -> None:
        self.closed = True


class _AbortGeneration(BaseException):
    pass


def test_generate_answer_streams_tokens_and_returns_text(rag_env, monkeypatch):
    stream = _FakeDeltaStream(["Sure", ", ", "here."])
    completions = _FakeChatCompletions(stream=stream)
    monkeypatch.setattr(
        rag, "_openai_client", lambda: _FakeChatOpenAI(completions)
    )

    received: list[str] = []
    answer = pipeline_rag.generate_answer(
        "q", [], on_token=received.append
    )

    assert received == ["Sure", ", ", "here."]
    assert answer == "Sure, here."
    assert completions.calls[0]["stream"] is True
    assert stream.closed is True


def test_generate_answer_stream_closes_on_callback_abort(rag_env, monkeypatch):
    stream = _FakeDeltaStream(["one", "two", "three"])
    completions = _FakeChatCompletions(stream=stream)
    monkeypatch.setattr(
        rag, "_openai_client", lambda: _FakeChatOpenAI(completions)
    )

    received: list[str] = []

    def abort_after_first(token: str) -> None:
        received.append(token)
        raise _AbortGeneration("stop")

    with pytest.raises(_AbortGeneration):
        pipeline_rag.generate_answer("q", [], on_token=abort_after_first)

    assert received == ["one"]
    assert stream.closed is True


def test_generate_answer_stream_rejects_an_empty_answer(rag_env, monkeypatch):
    completions = _FakeChatCompletions(stream=_FakeDeltaStream([]))
    monkeypatch.setattr(
        rag, "_openai_client", lambda: _FakeChatOpenAI(completions)
    )

    with pytest.raises(RuntimeError, match="empty answer"):
        pipeline_rag.generate_answer("q", [], on_token=lambda _token: None)


def test_generate_answer_without_callback_does_not_request_a_stream(
    rag_env, monkeypatch
):
    completions = _FakeChatCompletions(response=_chat_response("ok"))
    monkeypatch.setattr(
        rag, "_openai_client", lambda: _FakeChatOpenAI(completions)
    )

    assert pipeline_rag.generate_answer("q", []) == "ok"
    assert completions.calls[0]["stream"] is False


# --------------------------------------------------------------------------- #
# query()
# --------------------------------------------------------------------------- #


def test_query_composes_retrieve_and_generate(rag_env, monkeypatch):
    context = [{"source_document": "pricing-model", "section": "Corporate training", "text": "RAW CHUNK TEXT"}]
    seen: dict = {}

    def fake_retrieve(question, *, k=5, min_score=None):
        seen["question"] = question
        seen["k"] = k
        seen["min_score"] = min_score
        return context

    def fake_generate(question, received_context, **kwargs):
        seen["context"] = received_context
        seen["untrusted_context"] = kwargs.get("untrusted_context")
        return "MODEL OUTPUT"

    monkeypatch.setattr(pipeline_rag, "retrieve", fake_retrieve)
    monkeypatch.setattr(pipeline_rag, "generate_answer", fake_generate)

    answer = pipeline_rag.query("  cost of training?  ", min_score=0.5)

    assert answer == "MODEL OUTPUT"
    assert "RAW CHUNK TEXT" not in answer
    assert seen["question"] == "cost of training?"
    assert seen["min_score"] == 0.5
    assert seen["context"] is context
    assert seen["untrusted_context"] is True


def test_query_with_no_retrieval_passes_empty_context(rag_env, monkeypatch):
    seen: dict = {}

    monkeypatch.setattr(pipeline_rag, "retrieve", lambda question, **kw: [])
    monkeypatch.setattr(
        pipeline_rag,
        "generate_answer",
        lambda question, context, **kwargs: seen.setdefault("context", context)
        or "No information available.",
    )

    answer = pipeline_rag.query("unrelated question")

    assert answer == "No information available."
    assert seen["context"] == []


def test_query_rejects_empty_question_before_calling_pipeline(rag_env, monkeypatch):
    called = {"retrieve": False}

    def fake_retrieve(*args, **kwargs):
        called["retrieve"] = True
        return []

    monkeypatch.setattr(pipeline_rag, "retrieve", fake_retrieve)

    with pytest.raises(ValueError):
        pipeline_rag.query("   ")
    assert called["retrieve"] is False
