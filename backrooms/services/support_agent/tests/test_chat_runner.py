"""Runner tests: the real support-agent graph with a fake RAG generator."""

from __future__ import annotations

import asyncio
import time

from services.support_agent import nodes, routing
from services.support_agent.chat import runner as runner_module
from services.support_agent.chat.hub import ChatHub
from services.support_agent.chat.runner import ChatRunner
from services.support_agent.graph import get_compiled_graph
from services.support_agent.routing import (
    ROUTE_INVENTORY,
    ROUTE_RAG,
    SOURCE_INVENTORY,
    SOURCE_RAG,
    InventoryQuery,
    RouteDecision,
)
from services.support_agent.tools.contracts import (
    TOOL_FOUND,
    InventoryLookupResult,
)

PRICING_CONTEXT = {
    "source_document": "pricing-model",
    "section": "Corporate training",
    "text": "8-week program: starting at 6,200 USD for up to 15 people.",
    "score": 0.9,
}
PRICING_ANSWER = "An 8-week programme starts at 6,200 USD."
PRICING_QUESTION = "How much is the 8-week programme?"


def _force_rag(monkeypatch):
    def rag_decision(question: str) -> RouteDecision:
        return RouteDecision(
            route=ROUTE_RAG,
            source_plan=(SOURCE_RAG,),
            policy_question=question,
        )

    monkeypatch.setattr(routing, "classify_request", rag_decision)
    monkeypatch.setattr(
        nodes.rag_pipeline,
        "retrieve",
        lambda question, **kwargs: [dict(PRICING_CONTEXT)],
    )


def _install_generate(monkeypatch, *, chunks, answer=PRICING_ANSWER, delay=0.0):
    calls: list[str] = []

    def fake_generate(question, context, *, on_token=None, **kwargs):
        calls.append(question)
        if on_token is not None:
            for chunk in chunks:
                if delay:
                    time.sleep(delay)
                on_token(chunk)
        return answer

    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", fake_generate)
    return calls


def _messages(hub: ChatHub, session_id: str) -> list[dict]:
    return hub.snapshot_payload(session_id)["messages"]


def test_runner_streams_tokens_and_finalizes(monkeypatch):
    _force_rag(monkeypatch)
    _install_generate(
        monkeypatch,
        chunks=["An ", "8-week ", "programme ", "starts ", "at ", "6,200 ", "USD."],
    )

    async def scenario():
        hub = ChatHub()
        runner = ChatRunner(hub, graph_factory=get_compiled_graph)
        session = hub.create_session(user_id="7")

        await runner.handle_user_message(
            session_id=session.session_id,
            text=PRICING_QUESTION,
            user_id="7",
        )
        await runner.wait_for_idle()

        messages = _messages(hub, session.session_id)
        assert [message["role"] for message in messages] == [
            "user",
            "assistant",
        ]
        assistant = messages[-1]
        assert assistant["status"] == "completed"
        assert assistant["text"] == PRICING_ANSWER
        assert assistant["sequence"] == 7
        assert messages[0]["text"] == PRICING_QUESTION

    asyncio.run(scenario())


def test_runner_interrupt_aborts_and_starts_a_new_turn(monkeypatch):
    _force_rag(monkeypatch)

    def fake_generate(question, context, *, on_token=None, **kwargs):
        if "invoice" in question:
            chunks = ["Invoice ", "answer."]
            delay = 0.0
        else:
            chunks = ["Slow ", "one ", "two ", "three ", "four"]
            delay = 0.05
        if on_token is not None:
            for chunk in chunks:
                if delay:
                    time.sleep(delay)
                on_token(chunk)
        return "".join(chunks)

    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", fake_generate)

    thread_ids: list[str] = []
    original = runner_module.build_run_config

    def capture_config(*args, **kwargs):
        thread_ids.append(kwargs["thread_id"])
        return original(*args, **kwargs)

    monkeypatch.setattr(runner_module, "build_run_config", capture_config)

    async def scenario():
        hub = ChatHub()
        runner = ChatRunner(hub, graph_factory=get_compiled_graph)
        session = hub.create_session(user_id="7")

        await runner.handle_user_message(
            session_id=session.session_id,
            text=PRICING_QUESTION,
            user_id="7",
        )
        for _ in range(200):
            messages = _messages(hub, session.session_id)
            assistant = messages[-1]
            if assistant["status"] == "streaming" and assistant["sequence"] >= 1:
                break
            await asyncio.sleep(0.005)
        else:  # pragma: no cover - diagnostics
            raise AssertionError("the first token never arrived")

        await runner.handle_interrupt(
            session_id=session.session_id,
            new_input="actually my question was about the invoice",
            user_id="7",
        )
        await runner.wait_for_idle()

        messages = _messages(hub, session.session_id)
        assert [message["role"] for message in messages] == [
            "user",
            "assistant",
            "user",
            "assistant",
        ]
        interrupted = messages[1]
        assert interrupted["status"] == "interrupted"
        assert interrupted["text"].startswith("Slow ")
        assert messages[2]["text"] == "actually my question was about the invoice"
        redirect = messages[3]
        assert redirect["status"] == "completed"
        assert redirect["text"] == "Invoice answer."
        assert len(thread_ids) == 2
        assert thread_ids[0] != thread_ids[1]
        assert all(
            thread_id.startswith(f"{session.session_id}:")
            for thread_id in thread_ids
        )

    asyncio.run(scenario())


def test_runner_finalizes_a_deterministic_answer_without_tokens(monkeypatch):
    record = {
        "id": "3",
        "name": "Ergonomic mouse",
        "sku": "NXV-PER-001",
        "category": "onboarding_equipment",
        "office": "Valencia",
        "programme_id": 3,
        "min_stock": 10,
        "current_stock": 30,
    }

    def inventory_decision(question: str) -> RouteDecision:
        return RouteDecision(
            route=ROUTE_INVENTORY,
            source_plan=(SOURCE_INVENTORY,),
            inventory_query=InventoryQuery(name="Ergonomic mouse"),
            inventory_question="stock?",
        )

    monkeypatch.setattr(routing, "classify_request", inventory_decision)
    monkeypatch.setattr(
        nodes.mcp_tools,
        "lookup_inventory",
        lambda query: InventoryLookupResult(TOOL_FOUND, [record]),
    )

    async def scenario():
        hub = ChatHub()
        runner = ChatRunner(hub, graph_factory=get_compiled_graph)
        session = hub.create_session(user_id="7")

        await runner.handle_user_message(
            session_id=session.session_id,
            text="Do we have stock of the Ergonomic mouse?",
            user_id="7",
        )
        await runner.wait_for_idle()

        assistant = _messages(hub, session.session_id)[-1]
        assert assistant["status"] == "completed"
        assert "30 units" in assistant["text"]
        assert assistant["sequence"] == 0

    asyncio.run(scenario())


def test_runner_emits_ordered_events_and_the_replaced_flag(monkeypatch):
    _force_rag(monkeypatch)
    # The model streams a draft, but the final guarded answer differs.
    _install_generate(monkeypatch, chunks=["draft"], answer="final answer")

    async def scenario():
        hub = ChatHub()
        runner = ChatRunner(hub, graph_factory=get_compiled_graph)
        session = hub.create_session(user_id="7")
        subscription = hub.subscribe(
            session.session_id, asyncio.get_running_loop()
        )

        await runner.handle_user_message(
            session_id=session.session_id,
            text=PRICING_QUESTION,
            user_id="7",
        )
        await runner.wait_for_idle()
        await asyncio.sleep(0)

        events = []
        while not subscription.queue.empty():
            events.append(subscription.queue.get_nowait())
        # First event is the rehydration snapshot queued at subscribe time.
        assert events[0]["event"] == "session_snapshot"
        names = [event["event"] for event in events[1:]]
        assert names == [
            "user_message",
            "generation_started",
            "token_chunk",
            "generation_finalized",
            "generation_completed",
        ]
        token = events[3]["data"]
        assert token == {
            "session_id": session.session_id,
            "token": "draft",
            "sequence": 1,
        }
        finalized = events[4]["data"]
        assert finalized["answer"] == "final answer"
        assert finalized["replaced"] is True

        assistant = _messages(hub, session.session_id)[-1]
        assert assistant["status"] == "completed"
        assert assistant["text"] == "final answer"

    asyncio.run(scenario())


def test_runner_reports_a_failed_generation(monkeypatch):
    _force_rag(monkeypatch)

    def boom(question, context, **kwargs):
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(nodes.rag_pipeline, "generate_answer", boom)

    async def scenario():
        hub = ChatHub()
        runner = ChatRunner(hub, graph_factory=get_compiled_graph)
        session = hub.create_session(user_id="7")

        await runner.handle_user_message(
            session_id=session.session_id,
            text=PRICING_QUESTION,
            user_id="7",
        )
        await runner.wait_for_idle()

        assistant = _messages(hub, session.session_id)[-1]
        assert assistant["status"] == "failed"
        assert assistant["text"] == ""

    asyncio.run(scenario())
