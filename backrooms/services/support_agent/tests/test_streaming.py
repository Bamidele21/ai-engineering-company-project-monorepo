"""Unit tests for the chat token-sink streaming hook."""

from __future__ import annotations

import threading

import pytest

from services.support_agent import nodes, streaming


@pytest.fixture(autouse=True)
def _clear_sinks():
    streaming.reset_token_sinks()
    yield
    streaming.reset_token_sinks()


def test_generation_aborted_is_a_base_exception():
    assert issubclass(streaming.GenerationAborted, BaseException)
    assert not issubclass(streaming.GenerationAborted, Exception)


def test_sink_forwards_and_skips_empty_tokens():
    written: list[dict] = []
    sink = streaming.TokenSink(run_id="run-1")

    sink.emit("Hello", written.append)
    sink.emit("", written.append)

    assert written == [{"type": "token", "token": "Hello"}]


def test_sink_raises_when_the_generation_is_aborted():
    sink = streaming.TokenSink(run_id="run-1")
    sink.abort_event.set()

    with pytest.raises(streaming.GenerationAborted):
        sink.emit("Hello", lambda _chunk: None)


def test_registry_register_get_and_unregister():
    sink = streaming.TokenSink(run_id="run-1")
    streaming.register_token_sink(sink)

    assert streaming.get_token_sink("run-1") is sink
    assert streaming.get_token_sink("missing") is None
    assert streaming.get_token_sink(None) is None

    streaming.unregister_token_sink("run-1")
    assert streaming.get_token_sink("run-1") is None


def test_node_streams_through_the_registered_sink_and_writer(monkeypatch):
    written: list[dict] = []
    captured: dict = {}

    def fake_generate(question, context, **kwargs):
        captured["question"] = question
        captured["on_token"] = kwargs.get("on_token")
        kwargs["on_token"]("Hi")
        kwargs["on_token"](" there")
        return "Hi there"

    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", fake_generate)
    monkeypatch.setattr(nodes, "get_stream_writer", lambda: written.append)

    sink = streaming.TokenSink(run_id="run-1")
    sink.abort_event = threading.Event()
    streaming.register_token_sink(sink)

    update = nodes.generate_answer(
        {"question": "hello", "run_id": "run-1", "context": []}
    )

    assert captured["question"] == "hello"
    assert callable(captured["on_token"])
    assert written == [
        {"type": "token", "token": "Hi"},
        {"type": "token", "token": " there"},
    ]
    assert update == {"answer": "Hi there", "outcome": "answered"}


def test_node_does_not_pass_the_callback_without_a_sink(monkeypatch):
    captured: dict = {}

    def fake_generate(question, context, **kwargs):
        captured.update(kwargs)
        return "plain"

    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", fake_generate)

    update = nodes.generate_answer(
        {"question": "hello", "run_id": "no-sink", "context": []}
    )

    assert "on_token" not in captured
    assert update == {"answer": "plain", "outcome": "answered"}


def test_node_stops_before_generation_when_already_aborted(monkeypatch):
    called = {"value": False}

    def fake_generate(*args, **kwargs):  # pragma: no cover - must not run
        called["value"] = True
        return "unused"

    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", fake_generate)

    sink = streaming.TokenSink(run_id="run-1")
    sink.abort_event.set()
    streaming.register_token_sink(sink)

    with pytest.raises(streaming.GenerationAborted):
        nodes.generate_answer(
            {"question": "hello", "run_id": "run-1", "context": []}
        )

    assert called["value"] is False
