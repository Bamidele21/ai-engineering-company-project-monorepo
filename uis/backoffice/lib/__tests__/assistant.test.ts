import { describe, expect, it, jest } from "@jest/globals";

jest.mock("../auth/client", () => ({
  authorizedFetch: jest.fn(),
}));

import { authorizedFetch } from "../auth/client";
import {
  assistantQueryUrl,
  parseAssistantReply,
  sendAssistantMessage,
} from "../assistant";

const authorizedFetchMock = authorizedFetch as jest.MockedFunction<
  typeof authorizedFetch
>;

function jsonResponse(payload: unknown, ok = true): Response {
  return {
    ok,
    status: ok ? 200 : 503,
    json: async () => payload,
  } as unknown as Response;
}

describe("parseAssistantReply", () => {
  it("parses a full reply with proposal and decision", () => {
    const reply = parseAssistantReply({
      answer: "  Retail payroll tickets now resolve in 24 hours.  ",
      run_id: "run-1",
      conversation_id: "conv-1",
      memory_proposal: {
        proposal_id: "prop-1",
        kind: "corrected_escalation_procedure",
        business_line: "support_outsourcing",
        text: "Payroll tickets resolve in 24 hours.",
      },
      memory_decision: {
        proposal_id: "prop-0",
        decision: "approved",
        applied: true,
      },
    });

    expect(reply.answer).toBe("Retail payroll tickets now resolve in 24 hours.");
    expect(reply.conversation_id).toBe("conv-1");
    expect(reply.memory_proposal?.kind).toBe("corrected_escalation_procedure");
    expect(reply.memory_decision?.decision).toBe("approved");
  });

  it("treats missing optional fields as null and tolerates a missing run id", () => {
    const reply = parseAssistantReply({
      answer: "ok",
      conversation_id: "conv-2",
    });

    expect(reply.run_id).toBe("");
    expect(reply.memory_proposal).toBeNull();
    expect(reply.memory_decision).toBeNull();
  });

  it("rejects a reply with no answer or no conversation id", () => {
    expect(() => parseAssistantReply({ conversation_id: "c" })).toThrow(
      /empty answer/i,
    );
    expect(() => parseAssistantReply({ answer: "ok" })).toThrow(
      /conversation id/i,
    );
    expect(() => parseAssistantReply(null)).toThrow(/empty response/i);
  });
});

describe("sendAssistantMessage", () => {
  it("posts the question and conversation id to the agent endpoint", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse({
        answer: "Noted.",
        run_id: "run-1",
        conversation_id: "conv-9",
      }),
    );

    const reply = await sendAssistantMessage("  hello  ", "conv-9");

    expect(authorizedFetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = authorizedFetchMock.mock.calls[0];
    expect(url).toBe(assistantQueryUrl());
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({
      question: "hello",
      conversation_id: "conv-9",
    });
    expect(reply.conversation_id).toBe("conv-9");
  });

  it("omits the conversation id when none is supplied", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse({ answer: "ok", conversation_id: "conv-new" }),
    );

    await sendAssistantMessage("hello");

    const [, init] = authorizedFetchMock.mock.calls[0];
    expect(JSON.parse(String(init?.body))).toEqual({ question: "hello" });
  });

  it("rejects blank input without calling the API", async () => {
    await expect(sendAssistantMessage("   ")).rejects.toThrow(/message/i);
    expect(authorizedFetchMock).not.toHaveBeenCalled();
  });

  it("surfaces the API error detail on failure", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse({ detail: "Support agent unavailable" }, false),
    );

    await expect(sendAssistantMessage("hello")).rejects.toThrow(
      "Support agent unavailable",
    );
  });
});
