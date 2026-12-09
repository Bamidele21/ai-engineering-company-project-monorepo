import { describe, expect, it, jest } from "@jest/globals";

import {
  chatSessionUrl,
  createChatSession,
  createChatSessionUrl,
  getChatSession,
  parseChatSession,
  type ChatFetcher,
} from "../chat-session";

const SESSION = {
  session_id: "chat_0157",
  agent_id: "first_line_support",
  user_id: "1",
  client_id: "client_abc",
  status: "active",
  created_at: "2026-12-08T10:00:00Z",
};

function jsonResponse(payload: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => payload,
  } as unknown as Response;
}

describe("parseChatSession", () => {
  it("accepts the briefing entity", () => {
    expect(parseChatSession(SESSION)).toEqual(SESSION);
  });

  it("rejects incomplete or wrong-agent payloads", () => {
    expect(() => parseChatSession(null)).toThrow(/empty session/i);
    expect(() =>
      parseChatSession({ ...SESSION, session_id: "" }),
    ).toThrow(/session id/i);
    expect(() =>
      parseChatSession({ ...SESSION, agent_id: "other_agent" }),
    ).toThrow(/unexpected agent/i);
    expect(() =>
      parseChatSession({ ...SESSION, status: "paused" }),
    ).toThrow(/invalid session status/i);
  });
});

describe("chat session URLs", () => {
  it("builds the create and lookup URLs", () => {
    expect(createChatSessionUrl()).toMatch(/\/chat\/sessions$/);
    expect(chatSessionUrl("chat 1")).toMatch(
      /\/chat\/sessions\/chat%201$/,
    );
  });
});

describe("createChatSession", () => {
  it("posts the agent id and parses the session", async () => {
    const fetcher = jest.fn(async () => jsonResponse(SESSION, 201)) as unknown as ChatFetcher;

    const session = await createChatSession(fetcher);

    expect(session).toEqual(SESSION);
    expect(fetcher).toHaveBeenCalledWith(createChatSessionUrl(), {
      method: "POST",
      body: JSON.stringify({ agent_id: "first_line_support" }),
    });
  });

  it("surfaces the API error detail", async () => {
    const fetcher = jest.fn(async () =>
      jsonResponse({ detail: "Authentication required" }, 401),
    ) as unknown as ChatFetcher;

    await expect(createChatSession(fetcher)).rejects.toThrow(
      "Authentication required",
    );
  });
});

describe("getChatSession", () => {
  it("returns the session payload", async () => {
    const fetcher = jest.fn(async () =>
      jsonResponse(SESSION),
    ) as unknown as ChatFetcher;

    await expect(getChatSession("chat_0157", fetcher)).resolves.toEqual(
      SESSION,
    );
    expect(fetcher).toHaveBeenCalledWith(chatSessionUrl("chat_0157"));
  });

  it("returns null on 404 so the caller can create a new session", async () => {
    const fetcher = jest.fn(async () =>
      jsonResponse({ detail: "Chat session not found" }, 404),
    ) as unknown as ChatFetcher;

    await expect(getChatSession("chat_missing", fetcher)).resolves.toBeNull();
  });
});
