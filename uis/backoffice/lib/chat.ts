// Pure protocol helpers for the support-agent WebSocket chat.
//
// Kept free of React and browser side effects (except a guarded relative-URL
// helper) so the event reducer and parser are unit-testable with Jest.

import type { MemoryDecision, MemoryProposal } from "./assistant";

export type ChatMessageStatus =
  | "streaming"
  | "completed"
  | "interrupted"
  | "failed";

export interface ChatMessageState {
  id: string;
  role: "user" | "assistant";
  text: string;
  status: ChatMessageStatus;
  sequence: number;
  proposal?: MemoryProposal | null;
  decision?: MemoryDecision | null;
  replaced?: boolean;
}

export interface ChatState {
  messages: ChatMessageState[];
  activeMessageId: string | null;
  error: string;
}

export const EMPTY_CHAT_STATE: ChatState = {
  messages: [],
  activeMessageId: null,
  error: "",
};

export type ChatServerEvent =
  | {
      type: "session_snapshot";
      sessionId: string;
      messages: ChatMessageState[];
    }
  | { type: "user_message"; sessionId: string; text: string }
  | { type: "generation_started"; sessionId: string; messageId: string }
  | {
      type: "token_chunk";
      sessionId: string;
      token: string;
      sequence: number;
    }
  | {
      type: "generation_finalized";
      sessionId: string;
      messageId: string;
      answer: string;
      replaced: boolean;
      memoryProposal: MemoryProposal | null;
      memoryDecision: MemoryDecision | null;
    }
  | {
      type: "generation_completed";
      sessionId: string;
      messageId: string;
    }
  | {
      type: "generation_interrupted";
      sessionId: string;
      messageId: string;
    }
  | { type: "error"; sessionId: string; code: string; detail: string };

const MESSAGE_STATUSES: ReadonlySet<string> = new Set([
  "streaming",
  "completed",
  "interrupted",
  "failed",
]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function asString(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

function asRecordOrNull(value: unknown): Record<string, unknown> | null {
  return isRecord(value) ? value : null;
}

function parseServerMessage(value: unknown): ChatMessageState | null {
  if (!isRecord(value)) {
    return null;
  }

  const id = asString(value.message_id);
  const role = value.role;
  const text = asString(value.text);
  const status = asString(value.status);
  const sequence =
    typeof value.sequence === "number" && Number.isFinite(value.sequence)
      ? value.sequence
      : 0;

  if (
    !id ||
    (role !== "user" && role !== "assistant") ||
    text === null ||
    !status ||
    !MESSAGE_STATUSES.has(status)
  ) {
    return null;
  }

  const proposal = asRecordOrNull(value.memory_proposal);
  const decision = asRecordOrNull(value.memory_decision);

  return {
    id,
    role,
    text,
    status: status as ChatMessageStatus,
    sequence,
    proposal: (proposal as MemoryProposal | null) ?? null,
    decision: (decision as MemoryDecision | null) ?? null,
  };
}

/** Validate one server frame; malformed or unknown frames return null. */
export function parseChatServerEvent(raw: unknown): ChatServerEvent | null {
  if (!isRecord(raw)) {
    return null;
  }

  const event = asString(raw.event);
  const data = asRecordOrNull(raw.data);
  if (!event || !data) {
    return null;
  }

  const sessionId = asString(data.session_id);
  if (!sessionId) {
    return null;
  }

  switch (event) {
    case "session_snapshot": {
      if (!Array.isArray(data.messages)) {
        return null;
      }
      const messages: ChatMessageState[] = [];
      for (const item of data.messages) {
        const message = parseServerMessage(item);
        if (!message) {
          return null;
        }
        messages.push(message);
      }
      return { type: "session_snapshot", sessionId, messages };
    }
    case "user_message": {
      const text = asString(data.text);
      return text === null
        ? null
        : { type: "user_message", sessionId, text };
    }
    case "generation_started": {
      const messageId = asString(data.message_id);
      return messageId
        ? { type: "generation_started", sessionId, messageId }
        : null;
    }
    case "token_chunk": {
      const token = asString(data.token);
      const sequence =
        typeof data.sequence === "number" && Number.isFinite(data.sequence)
          ? data.sequence
          : null;
      if (token === null || sequence === null) {
        return null;
      }
      return { type: "token_chunk", sessionId, token, sequence };
    }
    case "generation_finalized": {
      const messageId = asString(data.message_id);
      const answer = asString(data.answer);
      if (!messageId || answer === null) {
        return null;
      }
      return {
        type: "generation_finalized",
        sessionId,
        messageId,
        answer,
        replaced: data.replaced === true,
        memoryProposal: asRecordOrNull(
          data.memory_proposal,
        ) as unknown as MemoryProposal | null,
        memoryDecision: asRecordOrNull(
          data.memory_decision,
        ) as unknown as MemoryDecision | null,
      };
    }
    case "generation_completed": {
      const messageId = asString(data.message_id);
      return messageId
        ? { type: "generation_completed", sessionId, messageId }
        : null;
    }
    case "generation_interrupted": {
      const messageId = asString(data.message_id);
      return messageId
        ? { type: "generation_interrupted", sessionId, messageId }
        : null;
    }
    case "error": {
      return {
        type: "error",
        sessionId,
        code: asString(data.code) ?? "error",
        detail:
          asString(data.detail) ?? "The chat connection reported an error.",
      };
    }
    default:
      return null;
  }
}

let localUserMessageCounter = 0;

function nextLocalUserId(): string {
  localUserMessageCounter += 1;
  return `user-local-${Date.now()}-${localUserMessageCounter}`;
}

function updateMessage(
  state: ChatState,
  messageId: string,
  updater: (message: ChatMessageState) => ChatMessageState,
): ChatState {
  let changed = false;
  const messages = state.messages.map((message) => {
    if (message.id !== messageId) {
      return message;
    }
    const next = updater(message);
    if (next !== message) {
      changed = true;
    }
    return next;
  });
  return changed ? { ...state, messages } : state;
}

/** Pure reducer: apply one validated server event to the transcript. */
export function applyChatEvent(
  state: ChatState,
  event: ChatServerEvent,
): ChatState {
  switch (event.type) {
    case "session_snapshot": {
      const active = event.messages.find(
        (message) =>
          message.role === "assistant" && message.status === "streaming",
      );
      return {
        messages: event.messages.map((message) => ({ ...message })),
        activeMessageId: active ? active.id : null,
        error: "",
      };
    }
    case "user_message":
      return {
        ...state,
        error: "",
        messages: [
          ...state.messages,
          {
            id: nextLocalUserId(),
            role: "user",
            text: event.text,
            status: "completed",
            sequence: 0,
          },
        ],
      };
    case "generation_started": {
      if (state.messages.some((message) => message.id === event.messageId)) {
        return {
          ...state,
          activeMessageId: event.messageId,
          error: "",
        };
      }
      return {
        ...state,
        activeMessageId: event.messageId,
        error: "",
        messages: [
          ...state.messages,
          {
            id: event.messageId,
            role: "assistant",
            text: "",
            status: "streaming",
            sequence: 0,
          },
        ],
      };
    }
    case "token_chunk": {
      if (!state.activeMessageId) {
        return state;
      }
      return updateMessage(state, state.activeMessageId, (message) => {
        if (event.sequence <= message.sequence) {
          return message;
        }
        return {
          ...message,
          text: message.text + event.token,
          sequence: event.sequence,
        };
      });
    }
    case "generation_finalized":
      return updateMessage(state, event.messageId, (message) => ({
        ...message,
        text: event.answer,
        status: "completed",
        replaced: event.replaced,
        proposal: event.memoryProposal ?? message.proposal,
        decision: event.memoryDecision ?? message.decision,
      }));
    case "generation_completed": {
      const next = updateMessage(state, event.messageId, (message) => ({
        ...message,
        status: "completed",
      }));
      return {
        ...next,
        activeMessageId:
          next.activeMessageId === event.messageId
            ? null
            : next.activeMessageId,
      };
    }
    case "generation_interrupted": {
      const next = updateMessage(state, event.messageId, (message) => ({
        ...message,
        status: "interrupted",
      }));
      return {
        ...next,
        activeMessageId:
          next.activeMessageId === event.messageId
            ? null
            : next.activeMessageId,
      };
    }
    case "error":
      return { ...state, error: event.detail };
    default:
      return state;
  }
}

function websocketBase(baseUrl: string): string {
  const trimmed = baseUrl.trim();
  if (/^https?:\/\//i.test(trimmed)) {
    return trimmed.replace(/^http/i, "ws").replace(/\/+$/, "");
  }
  if (typeof window === "undefined") {
    throw new Error("A relative inventory API URL needs a browser window.");
  }
  const origin = window.location.origin.replace(/^http/i, "ws");
  const path = trimmed.startsWith("/") ? trimmed : `/${trimmed}`;
  return `${origin}${path}`.replace(/\/+$/, "");
}

/** Build the native WebSocket URL; the JWT travels as the briefing's query param. */
export function chatWebSocketUrl(
  baseUrl: string,
  sessionId: string,
  token: string,
): string {
  if (!sessionId.trim()) {
    throw new Error("A chat session id is required.");
  }
  if (!token.trim()) {
    throw new Error("An access token is required.");
  }
  const base = websocketBase(baseUrl);
  return `${base}/chat/ws?session_id=${encodeURIComponent(
    sessionId,
  )}&token=${encodeURIComponent(token)}`;
}

export function isStreaming(state: ChatState): boolean {
  return state.activeMessageId !== null;
}
