import { describe, expect, it } from "@jest/globals";

import {
  connectionLabel,
  deriveChatActivity,
} from "../chat-status";

describe("deriveChatActivity", () => {
  it("thinks before the first word and responds once text exists", () => {
    expect(
      deriveChatActivity({
        status: "live",
        isStreaming: true,
        answerHasText: false,
      }),
    ).toBe("thinking");
    expect(
      deriveChatActivity({
        status: "live",
        isStreaming: true,
        answerHasText: true,
      }),
    ).toBe("responding");
  });

  it("lets connection trouble win over generation state", () => {
    expect(
      deriveChatActivity({
        status: "reconnecting",
        isStreaming: true,
        answerHasText: true,
      }),
    ).toBe("reconnecting");
    expect(
      deriveChatActivity({
        status: "offline",
        isStreaming: false,
        answerHasText: false,
      }),
    ).toBe("offline");
  });

  it("returns nothing when the chat is idle", () => {
    expect(
      deriveChatActivity({
        status: "live",
        isStreaming: false,
        answerHasText: false,
      }),
    ).toBeNull();
  });

  it("labels every connection state", () => {
    expect(connectionLabel("live")).toBe("Live");
    expect(connectionLabel("unauthorized")).toBe("Sign in required");
  });
});
