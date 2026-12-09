"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  EMPTY_CHAT_STATE,
  applyChatEvent,
  chatWebSocketUrl,
  parseChatServerEvent,
  type ChatState,
} from "@/lib/chat";
import { createChatSession, getChatSession } from "@/lib/chat-session";
import { redirectToLogin } from "@/lib/auth/client";
import { getToken } from "@/lib/auth/storage";
import type { ChatConnectionStatus } from "@/lib/chat-status";
import { INVENTORY_API_URL } from "@/lib/inventory";
import { computeBackoffDelay } from "@/lib/realtime";

const SESSION_KEY = "nexova.chat.session_id";

export type { ChatConnectionStatus } from "@/lib/chat-status";

export type ChatSendResult =
  | { ok: true }
  | {
      ok: false;
      reason: "empty" | "not-ready" | "socket-closed" | "no-session";
    };

export interface AssistantChatController {
  messages: ChatState["messages"];
  status: ChatConnectionStatus;
  ready: boolean;
  isStreaming: boolean;
  error: string;
  sessionId: string | null;
  sendMessage: (text: string) => ChatSendResult;
  clearError: () => void;
}

function readStoredSessionId(): string | null {
  if (typeof window === "undefined") {
    return null;
  }
  try {
    return window.localStorage.getItem(SESSION_KEY);
  } catch {
    return null;
  }
}

function storeSessionId(sessionId: string): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.localStorage.setItem(SESSION_KEY, sessionId);
  } catch {
    // Storage can be unavailable; the in-memory id still works.
  }
}

function clearStoredSessionId(): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.localStorage.removeItem(SESSION_KEY);
  } catch {
    // Ignore storage failures during recovery.
  }
}

export function useAssistantChat(): AssistantChatController {
  const [state, setState] = useState<ChatState>(EMPTY_CHAT_STATE);
  const [status, setStatus] =
    useState<ChatConnectionStatus>("connecting");
  const [ready, setReady] = useState(false);
  const [connectionError, setConnectionError] = useState("");
  const [sessionId, setSessionId] = useState<string | null>(null);

  const stateRef = useRef(state);
  const sessionIdRef = useRef<string | null>(null);
  const sessionPromiseRef = useRef<Promise<string> | null>(null);
  const socketRef = useRef<WebSocket | null>(null);
  const readyRef = useRef(false);
  const attemptRef = useRef(0);
  const reconnectTimerRef = useRef<number | null>(null);

  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  useEffect(() => {
    let cancelled = false;

    const setReadyState = (value: boolean) => {
      readyRef.current = value;
      setReady(value);
    };

    const ensureSessionId = async (): Promise<string> => {
      if (sessionIdRef.current) {
        return sessionIdRef.current;
      }
      if (!sessionPromiseRef.current) {
        sessionPromiseRef.current = (async () => {
          const stored = readStoredSessionId();
          if (stored) {
            const existing = await getChatSession(stored);
            if (existing) {
              sessionIdRef.current = stored;
              setSessionId(stored);
              return stored;
            }
          }
          const created = await createChatSession();
          storeSessionId(created.session_id);
          sessionIdRef.current = created.session_id;
          setSessionId(created.session_id);
          return created.session_id;
        })().finally(() => {
          sessionPromiseRef.current = null;
        });
      }
      return sessionPromiseRef.current;
    };

    const scheduleReconnect = (delayMs?: number) => {
      if (cancelled) {
        return;
      }
      if (reconnectTimerRef.current !== null) {
        window.clearTimeout(reconnectTimerRef.current);
      }
      const delay =
        delayMs ?? computeBackoffDelay(attemptRef.current);
      attemptRef.current += 1;
      reconnectTimerRef.current = window.setTimeout(() => {
        reconnectTimerRef.current = null;
        void connect();
      }, delay);
    };

    const connect = async (): Promise<void> => {
      if (cancelled) {
        return;
      }
      setStatus(sessionIdRef.current ? "reconnecting" : "connecting");

      let id: string;
      try {
        id = await ensureSessionId();
      } catch {
        if (!cancelled) {
          setConnectionError(
            "Unable to start a chat session. Check your connection and try again.",
          );
          setStatus("offline");
          scheduleReconnect();
        }
        return;
      }
      if (cancelled) {
        return;
      }

      const token = getToken();
      if (!token) {
        setStatus("unauthorized");
        redirectToLogin();
        return;
      }

      let socket: WebSocket;
      try {
        socket = new WebSocket(chatWebSocketUrl(INVENTORY_API_URL, id, token));
      } catch {
        setStatus("offline");
        scheduleReconnect();
        return;
      }
      socketRef.current = socket;

      socket.onopen = () => {
        if (cancelled) {
          socket.close();
          return;
        }
        // Stay "connecting" until the rehydration snapshot arrives, so the
        // composer never sends before history is restored.
        setStatus("connecting");
        attemptRef.current = 0;
      };

      socket.onmessage = (message) => {
        let raw: unknown;
        try {
          raw = JSON.parse(String(message.data));
        } catch {
          return;
        }
        const event = parseChatServerEvent(raw);
        if (!event || event.sessionId !== id) {
          return;
        }
        if (event.type === "session_snapshot") {
          attemptRef.current = 0;
          setConnectionError("");
          setStatus("live");
          setReadyState(true);
        }
        if (event.type === "generation_started") {
          setConnectionError("");
        }
        setState((current) => {
          const next = applyChatEvent(current, event);
          stateRef.current = next;
          return next;
        });
      };

      socket.onerror = () => {
        // The close handler owns the retry decision.
      };

      socket.onclose = (closeEvent) => {
        if (cancelled) {
          return;
        }
        socketRef.current = null;
        setReadyState(false);

        if (closeEvent.code === 4401) {
          setStatus("unauthorized");
          redirectToLogin();
          return;
        }
        if (closeEvent.code === 4404) {
          // The API restarted (in-memory sessions are gone): start fresh.
          clearStoredSessionId();
          sessionIdRef.current = null;
          setSessionId(null);
          stateRef.current = EMPTY_CHAT_STATE;
          setState(EMPTY_CHAT_STATE);
          setStatus("connecting");
          scheduleReconnect(0);
          return;
        }

        setStatus("reconnecting");
        scheduleReconnect();
      };
    };

    void connect();

    return () => {
      cancelled = true;
      if (reconnectTimerRef.current !== null) {
        window.clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
      const socket = socketRef.current;
      socketRef.current = null;
      if (socket) {
        socket.onopen = null;
        socket.onmessage = null;
        socket.onerror = null;
        socket.onclose = null;
        socket.close(1000);
      }
    };
  }, []);

  const sendMessage = useCallback((raw: string): ChatSendResult => {
    const text = raw.trim();
    if (!text) {
      return { ok: false, reason: "empty" };
    }

    const socket = socketRef.current;
    const id = sessionIdRef.current;
    if (!id) {
      return { ok: false, reason: "no-session" };
    }
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      return { ok: false, reason: "socket-closed" };
    }
    if (!readyRef.current) {
      return { ok: false, reason: "not-ready" };
    }

    setConnectionError("");
    const streaming = stateRef.current.activeMessageId !== null;
    const frame = streaming
      ? {
          event: "interrupt_requested",
          data: { session_id: id, new_input: text },
        }
      : { event: "user_message", data: { session_id: id, text } };
    try {
      socket.send(JSON.stringify(frame));
    } catch {
      setConnectionError(
        "The assistant is reconnecting. Your draft is kept — try again in a moment.",
      );
      return { ok: false, reason: "socket-closed" };
    }
    return { ok: true };
  }, []);

  const clearError = useCallback(() => {
    setConnectionError("");
    setState((current) =>
      current.error ? { ...current, error: "" } : current,
    );
  }, []);

  return {
    messages: state.messages,
    status,
    ready,
    isStreaming: state.activeMessageId !== null,
    error: state.error || connectionError,
    sessionId,
    sendMessage,
    clearError,
  };
}
