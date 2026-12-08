"""FastAPI routes for the authenticated support-agent chat WebSocket."""

from __future__ import annotations

import asyncio
import logging

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
)

from services.Supply_directory_API.auth.dependencies import (
    get_current_user,
    resolve_user_from_token,
)
from services.Supply_directory_API.models import AuthenticatedUser

from .events import (
    EVENT_INTERRUPT_REQUESTED,
    EVENT_USER_MESSAGE,
    ChatProtocolError,
    parse_client_event,
)
from .hub import ChatHub, Subscription, get_chat_hub
from .models import AGENT_ID, ChatSession, CreateChatSessionRequest
from .runner import ChatRunner, get_chat_runner

logger = logging.getLogger("nexova.chat.router")

router = APIRouter(prefix="/chat", tags=["chat"])

CLOSE_MISSING_SESSION = 4400
CLOSE_UNAUTHORIZED = 4401
CLOSE_UNKNOWN_SESSION = 4404


@router.post(
    "/sessions",
    response_model=ChatSession,
    status_code=201,
)
def create_chat_session(
    payload: CreateChatSessionRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
    hub: ChatHub = Depends(get_chat_hub),
) -> ChatSession:
    """Create the conversation thread a WebSocket will attach to."""

    return hub.create_session(
        user_id=str(current_user.id),
        agent_id=payload.agent_id,
        client_id=payload.client_id,
    )


@router.get("/sessions/{session_id}", response_model=ChatSession)
def get_chat_session(
    session_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
    hub: ChatHub = Depends(get_chat_hub),
) -> ChatSession:
    """Preflight lookup used by the UI to recover after an API restart."""

    session = hub.get_session(session_id)
    if session is None or session.user_id != str(current_user.id):
        raise HTTPException(status_code=404, detail="Chat session not found")
    return session


@router.websocket("/ws")
async def chat_websocket(
    websocket: WebSocket,
    token: str | None = Query(default=None),
    session_id: str | None = Query(default=None),
    hub: ChatHub = Depends(get_chat_hub),
    runner: ChatRunner = Depends(get_chat_runner),
) -> None:
    """One authenticated socket per chat session.

    Authentication and session ownership are checked before ``accept()`` so an
    unauthenticated client never receives a chat event.
    """

    user = resolve_user_from_token(token) if token else None
    if user is None:
        await websocket.close(code=CLOSE_UNAUTHORIZED)
        return
    if not session_id:
        await websocket.close(code=CLOSE_MISSING_SESSION)
        return

    session = hub.get_session(session_id)
    if (
        session is None
        or session.user_id != str(user.id)
        or session.agent_id != AGENT_ID
    ):
        await websocket.close(code=CLOSE_UNKNOWN_SESSION)
        return

    await websocket.accept()
    loop = asyncio.get_running_loop()
    subscription = hub.subscribe(session_id, loop)
    if subscription is None:  # pragma: no cover - the session existed above
        await websocket.close(code=CLOSE_UNKNOWN_SESSION)
        return

    sender = asyncio.create_task(_send_events(websocket, subscription))
    receiver = asyncio.create_task(
        _receive_events(websocket, session_id, str(user.id), runner, hub)
    )
    try:
        done, pending = await asyncio.wait(
            {sender, receiver}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        for task in done:
            if task.cancelled():
                continue
            exception = task.exception()
            if exception is not None and not isinstance(
                exception, WebSocketDisconnect
            ):
                logger.warning("chat websocket task failed: %s", exception)
    finally:
        for task in (sender, receiver):
            task.cancel()
        hub.unsubscribe(subscription)
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001 - teardown must not raise
            pass


async def _send_events(
    websocket: WebSocket, subscription: Subscription
) -> None:
    """The only writer for this socket; drains the session's subscriber queue."""

    try:
        while True:
            event = await subscription.queue.get()
            await websocket.send_json(event)
    except (WebSocketDisconnect, RuntimeError):
        return


async def _receive_events(
    websocket: WebSocket,
    session_id: str,
    user_id: str,
    runner: ChatRunner,
    hub: ChatHub,
) -> None:
    """Parse inbound frames and dispatch them to the runner."""

    while True:
        try:
            raw = await websocket.receive_json()
        except WebSocketDisconnect:
            return
        except (TypeError, ValueError):
            hub.publish_error(
                session_id,
                code="invalid_frame",
                detail="frame must be a valid JSON object",
            )
            continue

        try:
            event, data = parse_client_event(raw)
        except ChatProtocolError as error:
            hub.publish_error(
                session_id, code=error.code, detail=error.detail
            )
            continue

        if data["session_id"] != session_id:
            hub.publish_error(
                session_id,
                code="session_mismatch",
                detail="frame session_id does not match this socket",
            )
            continue

        if event == EVENT_USER_MESSAGE:
            await runner.handle_user_message(
                session_id=session_id, text=data["text"], user_id=user_id
            )
        elif event == EVENT_INTERRUPT_REQUESTED:
            await runner.handle_interrupt(
                session_id=session_id,
                new_input=data["new_input"],
                user_id=user_id,
            )


__all__ = ["router"]
