// HTTP helpers for creating and preflighting a chat session.
//
// The WebSocket itself is native; these calls establish the ChatSession entity
// the socket binds to and detect a server restart (404) so the UI can recover.

import { parseApiError } from "./api/errors";
import { authorizedFetch } from "./auth/client";
import { INVENTORY_API_URL } from "./inventory";

export type ChatSessionStatus = "active" | "interrupted" | "closed";
export type ChatAgentId = "first_line_support";

export interface ChatSessionPayload {
  session_id: string;
  agent_id: ChatAgentId;
  user_id: string;
  client_id: string;
  status: ChatSessionStatus;
  created_at: string;
}

export type ChatFetcher = (
  url: string,
  init?: RequestInit,
) => Promise<Response>;

const SESSION_STATUSES: ReadonlySet<string> = new Set([
  "active",
  "interrupted",
  "closed",
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Validate the ChatSession entity returned by the API. */
export function parseChatSession(payload: unknown): ChatSessionPayload {
  if (!isRecord(payload)) {
    throw new Error("The chat service returned an empty session.");
  }

  const sessionId =
    typeof payload.session_id === "string" ? payload.session_id.trim() : "";
  const agentId = payload.agent_id;
  const userId =
    typeof payload.user_id === "string" ? payload.user_id.trim() : "";
  const clientId =
    typeof payload.client_id === "string" ? payload.client_id.trim() : "";
  const status = payload.status;
  const createdAt =
    typeof payload.created_at === "string" ? payload.created_at : "";

  if (!sessionId) {
    throw new Error("The chat service did not return a session id.");
  }
  if (agentId !== "first_line_support") {
    throw new Error("The chat service returned an unexpected agent.");
  }
  if (!userId || !clientId || !createdAt) {
    throw new Error("The chat service returned an incomplete session.");
  }
  if (typeof status !== "string" || !SESSION_STATUSES.has(status)) {
    throw new Error("The chat service returned an invalid session status.");
  }

  return {
    session_id: sessionId,
    agent_id: agentId,
    user_id: userId,
    client_id: clientId,
    status: status as ChatSessionStatus,
    created_at: createdAt,
  };
}

export function createChatSessionUrl(): string {
  return `${INVENTORY_API_URL}/chat/sessions`;
}

export function chatSessionUrl(sessionId: string): string {
  return `${INVENTORY_API_URL}/chat/sessions/${encodeURIComponent(sessionId)}`;
}

export async function createChatSession(
  fetcher: ChatFetcher = authorizedFetch,
): Promise<ChatSessionPayload> {
  const response = await fetcher(createChatSessionUrl(), {
    method: "POST",
    body: JSON.stringify({ agent_id: "first_line_support" }),
  });
  const payload = await response.json().catch(() => null);

  if (!response.ok) {
    throw new Error(
      parseApiError(payload, "Unable to start a chat session."),
    );
  }
  return parseChatSession(payload);
}

/** Return null on 404 so the caller can create a fresh session. */
export async function getChatSession(
  sessionId: string,
  fetcher: ChatFetcher = authorizedFetch,
): Promise<ChatSessionPayload | null> {
  const response = await fetcher(chatSessionUrl(sessionId));
  if (response.status === 404) {
    return null;
  }
  const payload = await response.json().catch(() => null);

  if (!response.ok) {
    throw new Error(
      parseApiError(payload, "Unable to load the chat session."),
    );
  }
  return parseChatSession(payload);
}
