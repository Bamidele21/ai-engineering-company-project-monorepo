import { describe, expect, it } from "@jest/globals";

import {
  EMPTY_CHAT_STATE,
  applyChatEvent,
  chatWebSocketUrl,
  findRetryText,
  isRecoverableChatError,
  parseChatServerEvent,
  type ChatMessageState,
  type ChatState,
} from "../chat";

function snapshotMessage(overrides: Record<string, unknown> = {}) {
  return {
    message_id: "msg_1",
    role: "user",
    text: "hello",
    status: "completed",
    sequence: 0,
    created_at: "2026-12-08T10:00:00Z",
    memory_proposal: null,
    memory_decision: null,
    ...overrides,
  };
}

function streamingState(): ChatState {
  return applyChatEvent(EMPTY_CHAT_STATE, {
    type: "generation_started",
    sessionId: "chat_1",
    messageId: "msg_a",
  });
}

describe("chatWebSocketUrl", () => {
  it("converts http to ws and carries the session and token", () => {
    expect(chatWebSocketUrl("http://localhost:8001", "chat_1", "a.b-c")).toBe(
      "ws://localhost:8001/chat/ws?session_id=chat_1&token=a.b-c",
    );
  });

  it("converts https to wss and tolerates a trailing slash", () => {
    expect(
      chatWebSocketUrl("https://api.nexova.test/", "chat_1", "token"),
    ).toBe("wss://api.nexova.test/chat/ws?session_id=chat_1&token=token");
  });

  it("encodes values and rejects missing inputs", () => {
    expect(
      chatWebSocketUrl("http://localhost:8001", "chat 1", "a+b/c"),
    ).toBe(
      "ws://localhost:8001/chat/ws?session_id=chat%201&token=a%2Bb%2Fc",
    );
    expect(() => chatWebSocketUrl("http://x", "", "t")).toThrow(/session/i);
    expect(() => chatWebSocketUrl("http://x", "s", "")).toThrow(/token/i);
  });
});

describe("parseChatServerEvent", () => {
  it("parses a snapshot with messages", () => {
    const event = parseChatServerEvent({
      event: "session_snapshot",
      data: { session_id: "chat_1", messages: [snapshotMessage()] },
    });

    expect(event).toEqual({
      type: "session_snapshot",
      sessionId: "chat_1",
      messages: [
        expect.objectContaining({
          id: "msg_1",
          role: "user",
          text: "hello",
          status: "completed",
        }),
      ],
    });
  });

  it("parses the briefing event payloads", () => {
    expect(
      parseChatServerEvent({
        event: "token_chunk",
        data: { session_id: "chat_1", token: "Sure", sequence: 4 },
      }),
    ).toEqual({
      type: "token_chunk",
      sessionId: "chat_1",
      token: "Sure",
      sequence: 4,
    });
    expect(
      parseChatServerEvent({
        event: "generation_interrupted",
        data: {
          session_id: "chat_1",
          message_id: "msg_1",
          status: "interrupted",
        },
      }),
    ).toEqual({
      type: "generation_interrupted",
      sessionId: "chat_1",
      messageId: "msg_1",
    });
    expect(
      parseChatServerEvent({
        event: "generation_completed",
        data: { session_id: "chat_1", message_id: "msg_2" },
      }),
    ).toEqual({
      type: "generation_completed",
      sessionId: "chat_1",
      messageId: "msg_2",
    });
  });

  it("parses a finalized answer with memory fields", () => {
    const event = parseChatServerEvent({
      event: "generation_finalized",
      data: {
        session_id: "chat_1",
        message_id: "msg_2",
        answer: "final",
        replaced: true,
        memory_proposal: { proposal_id: "p1" },
        memory_decision: null,
      },
    });

    expect(event).toEqual({
      type: "generation_finalized",
      sessionId: "chat_1",
      messageId: "msg_2",
      answer: "final",
      replaced: true,
      memoryProposal: { proposal_id: "p1" },
      memoryDecision: null,
    });
  });

  it("rejects malformed and unknown frames", () => {
    expect(parseChatServerEvent(null)).toBeNull();
    expect(parseChatServerEvent({ event: "nope", data: {} })).toBeNull();
    expect(
      parseChatServerEvent({ event: "token_chunk", data: { session_id: "c" } }),
    ).toBeNull();
    expect(
      parseChatServerEvent({
        event: "session_snapshot",
        data: { session_id: "c", messages: [{}] },
      }),
    ).toBeNull();
  });
});

describe("applyChatEvent", () => {
  it("replaces the transcript from a snapshot and marks a streaming message", () => {
    const state = applyChatEvent(EMPTY_CHAT_STATE, {
      type: "session_snapshot",
      sessionId: "chat_1",
      messages: [
        {
          id: "msg_user",
          role: "user",
          text: "hi",
          status: "completed",
          sequence: 0,
        },
        {
          id: "msg_stream",
          role: "assistant",
          text: "part",
          status: "streaming",
          sequence: 1,
        },
      ],
    });

    expect(state.messages).toHaveLength(2);
    expect(state.activeMessageId).toBe("msg_stream");
  });

  it("appends the user echo and streams tokens in sequence order", () => {
    let state = applyChatEvent(EMPTY_CHAT_STATE, {
      type: "user_message",
      sessionId: "chat_1",
      text: "hello",
    });
    state = applyChatEvent(state, {
      type: "generation_started",
      sessionId: "chat_1",
      messageId: "msg_a",
    });
    state = applyChatEvent(state, {
      type: "token_chunk",
      sessionId: "chat_1",
      token: "Hello ",
      sequence: 1,
    });
    state = applyChatEvent(state, {
      type: "token_chunk",
      sessionId: "chat_1",
      token: "duplicate",
      sequence: 1,
    });
    state = applyChatEvent(state, {
      type: "token_chunk",
      sessionId: "chat_1",
      token: "world",
      sequence: 2,
    });

    expect(state.messages[1].text).toBe("Hello world");
    expect(state.messages[1].sequence).toBe(2);
    expect(state.activeMessageId).toBe("msg_a");
  });

  it("keeps the partial text and marks it interrupted", () => {
    let state = streamingState();
    state = applyChatEvent(state, {
      type: "token_chunk",
      sessionId: "chat_1",
      token: "partial",
      sequence: 1,
    });
    state = applyChatEvent(state, {
      type: "generation_interrupted",
      sessionId: "chat_1",
      messageId: "msg_a",
    });

    expect(state.messages[0].status).toBe("interrupted");
    expect(state.messages[0].text).toBe("partial");
    expect(state.activeMessageId).toBeNull();
  });

  it("finalizes a replaced answer and carries memory fields", () => {
    let state = streamingState();
    state = applyChatEvent(state, {
      type: "token_chunk",
      sessionId: "chat_1",
      token: "draft",
      sequence: 1,
    });
    state = applyChatEvent(state, {
      type: "generation_finalized",
      sessionId: "chat_1",
      messageId: "msg_a",
      answer: "guarded",
      replaced: true,
      memoryProposal: {
        proposal_id: "p1",
        kind: "corrected_escalation_procedure",
        business_line: "support_outsourcing",
        text: "Payroll tickets resolve in 24 hours.",
      },
      memoryDecision: null,
    });
    state = applyChatEvent(state, {
      type: "generation_completed",
      sessionId: "chat_1",
      messageId: "msg_a",
    });

    expect(state.messages[0]).toMatchObject({
      text: "guarded",
      status: "completed",
      replaced: true,
      proposal: { proposal_id: "p1" },
    });
    expect(state.activeMessageId).toBeNull();
  });

  it("sets a server error and clears it on the next generation", () => {
    let state = applyChatEvent(EMPTY_CHAT_STATE, {
      type: "error",
      sessionId: "chat_1",
      code: "agent_unavailable",
      detail: "The support assistant is unavailable right now.",
    });
    expect(state.error).toMatch(/unavailable/);

    state = applyChatEvent(state, {
      type: "generation_started",
      sessionId: "chat_1",
      messageId: "msg_a",
    });
    expect(state.error).toBe("");
  });

  it("marks a fatal error on the active answer and stops streaming", () => {
    let state = streamingState();
    state = applyChatEvent(state, {
      type: "token_chunk",
      sessionId: "chat_1",
      token: "partial",
      sequence: 1,
    });
    state = applyChatEvent(state, {
      type: "error",
      sessionId: "chat_1",
      code: "agent_unavailable",
      detail: "The support assistant is unavailable right now.",
    });

    expect(state.activeMessageId).toBeNull();
    expect(state.messages[0].status).toBe("failed");
    expect(state.messages[0].text).toBe("partial");
    expect(state.messages[0].error).toMatch(/unavailable/);
    expect(state.error).toBe("");
  });

  it("leaves the active answer alone for a recoverable protocol error", () => {
    let state = streamingState();
    state = applyChatEvent(state, {
      type: "error",
      sessionId: "chat_1",
      code: "generation_in_progress",
      detail: "A response is already being generated.",
    });

    expect(state.activeMessageId).toBe("msg_a");
    expect(state.messages[0].status).toBe("streaming");
    expect(state.error).toMatch(/already being generated/);
  });

  it("stamps live user and assistant messages with the injected time", () => {
    const now = 1_760_000_000_000;
    let state = applyChatEvent(
      EMPTY_CHAT_STATE,
      { type: "user_message", sessionId: "chat_1", text: "hello" },
      now,
    );
    state = applyChatEvent(
      state,
      { type: "generation_started", sessionId: "chat_1", messageId: "msg_a" },
      now + 5,
    );

    expect(state.messages[0].createdAt).toBe(now);
    expect(state.messages[1].createdAt).toBe(now + 5);
  });
});

describe("created_at parsing", () => {
  it("keeps a valid snapshot timestamp", () => {
    const event = parseChatServerEvent({
      event: "session_snapshot",
      data: { session_id: "chat_1", messages: [snapshotMessage()] },
    });

    expect(
      event?.type === "session_snapshot"
        ? event.messages[0].createdAt
        : undefined,
    ).toBe(Date.parse("2026-12-08T10:00:00Z"));
  });

  it("accepts a message with a missing or invalid timestamp", () => {
    for (const created_at of [undefined, "not-a-date", 42]) {
      const event = parseChatServerEvent({
        event: "session_snapshot",
        data: {
          session_id: "chat_1",
          messages: [snapshotMessage({ created_at })],
        },
      });
      expect(event?.type).toBe("session_snapshot");
      if (event?.type === "session_snapshot") {
        expect(event.messages[0].createdAt).toBeNull();
      }
    }
  });
});

describe("findRetryText", () => {
  const messages: ChatMessageState[] = [
    {
      id: "u1",
      role: "user",
      text: "  first question  ",
      status: "completed",
      sequence: 0,
      createdAt: null,
    },
    {
      id: "a1",
      role: "assistant",
      text: "",
      status: "failed",
      sequence: 0,
      createdAt: null,
    },
    {
      id: "u2",
      role: "user",
      text: "second question",
      status: "completed",
      sequence: 0,
      createdAt: null,
    },
    {
      id: "a2",
      role: "assistant",
      text: "",
      status: "failed",
      sequence: 0,
      createdAt: null,
    },
  ];

  it("walks back to the preceding user message", () => {
    expect(findRetryText(messages, "a2")).toBe("second question");
    expect(findRetryText(messages, "a1")).toBe("first question");
  });

  it("returns null for a user row or an unknown id", () => {
    expect(findRetryText(messages, "u1")).toBeNull();
    expect(findRetryText(messages, "missing")).toBeNull();
  });
});

describe("isRecoverableChatError", () => {
  it("separates protocol errors from failed generations", () => {
    expect(isRecoverableChatError("generation_in_progress")).toBe(true);
    expect(isRecoverableChatError("message_too_long")).toBe(true);
    expect(isRecoverableChatError("agent_unavailable")).toBe(false);
    expect(isRecoverableChatError("internal_error")).toBe(false);
  });
});
