import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  jest,
} from "@jest/globals";
import { act, renderHook, waitFor } from "@testing-library/react";

import { useAssistantChat } from "../useAssistantChat";

jest.mock("@/lib/chat-session", () => ({
  createChatSession: jest.fn(async () => ({ session_id: "chat_1" })),
  getChatSession: jest.fn(async () => null),
}));

jest.mock("@/lib/auth/storage", () => ({
  getToken: jest.fn(() => "token"),
}));

jest.mock("@/lib/auth/client", () => ({
  redirectToLogin: jest.fn(),
}));

class FakeWebSocket {
  static OPEN = 1;
  static CONNECTING = 0;
  static CLOSING = 2;
  static CLOSED = 3;
  static instances: FakeWebSocket[] = [];

  readyState = FakeWebSocket.CONNECTING;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;

  constructor(public url: string) {
    FakeWebSocket.instances.push(this);
  }

  send(data: string) {
    this.sent.push(data);
  }

  close() {
    this.readyState = FakeWebSocket.CLOSED;
  }

  open() {
    this.readyState = FakeWebSocket.OPEN;
    this.onopen?.();
  }

  receive(payload: unknown) {
    this.onmessage?.({ data: JSON.stringify(payload) });
  }
}

const originalWebSocket = global.WebSocket;

beforeEach(() => {
  window.localStorage.clear();
  FakeWebSocket.instances = [];
  global.WebSocket = FakeWebSocket as unknown as typeof WebSocket;
});

afterEach(() => {
  global.WebSocket = originalWebSocket;
});

async function openChat() {
  const rendered = renderHook(() => useAssistantChat());
  await waitFor(() => expect(FakeWebSocket.instances).toHaveLength(1));
  const socket = FakeWebSocket.instances[0];
  act(() => {
    socket.open();
  });
  act(() => {
    socket.receive({
      event: "session_snapshot",
      data: { session_id: "chat_1", messages: [] },
    });
  });
  return { ...rendered, socket };
}

describe("useAssistantChat", () => {
  it("refuses an empty message before touching the socket", async () => {
    const { result } = await openChat();

    expect(result.current.sendMessage("   ")).toEqual({
      ok: false,
      reason: "empty",
    });
  });

  it("waits for the snapshot before reporting ready", async () => {
    const { result } = renderHook(() => useAssistantChat());
    await waitFor(() => expect(FakeWebSocket.instances).toHaveLength(1));
    const socket = FakeWebSocket.instances[0];
    act(() => {
      socket.open();
    });

    expect(result.current.sendMessage("hello")).toEqual({
      ok: false,
      reason: "not-ready",
    });

    act(() => {
      socket.receive({
        event: "session_snapshot",
        data: { session_id: "chat_1", messages: [] },
      });
    });
    expect(result.current.ready).toBe(true);
  });

  it("sends a user turn and an interrupt frame with the right shape", async () => {
    const { result, socket } = await openChat();

    let outcome;
    act(() => {
      outcome = result.current.sendMessage("hello");
    });
    expect(outcome).toEqual({ ok: true });
    expect(
      JSON.parse(socket.sent[socket.sent.length - 1] ?? "{}"),
    ).toEqual({
      event: "user_message",
      data: { session_id: "chat_1", text: "hello" },
    });

    act(() => {
      socket.receive({
        event: "generation_started",
        data: { session_id: "chat_1", message_id: "msg_a" },
      });
    });
    expect(result.current.isStreaming).toBe(true);

    act(() => {
      outcome = result.current.sendMessage("redirect");
    });
    expect(outcome).toEqual({ ok: true });
    expect(
      JSON.parse(socket.sent[socket.sent.length - 1] ?? "{}"),
    ).toEqual({
      event: "interrupt_requested",
      data: { session_id: "chat_1", new_input: "redirect" },
    });
  });

  it("reports a closed socket and keeps the draft safe", async () => {
    const { result, socket } = await openChat();
    socket.readyState = FakeWebSocket.CLOSED;

    expect(result.current.sendMessage("hello")).toEqual({
      ok: false,
      reason: "socket-closed",
    });
  });

  it("clears a recoverable server error", async () => {
    const { result, socket } = await openChat();

    act(() => {
      socket.receive({
        event: "error",
        data: {
          session_id: "chat_1",
          code: "generation_in_progress",
          detail: "A response is already being generated.",
        },
      });
    });
    expect(result.current.error).toBe("A response is already being generated.");

    act(() => {
      result.current.clearError();
    });
    expect(result.current.error).toBe("");
  });
});
