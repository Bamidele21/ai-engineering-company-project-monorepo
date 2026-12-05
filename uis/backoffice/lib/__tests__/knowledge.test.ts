import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  jest,
} from "@jest/globals";
import { INVENTORY_API_URL } from "../inventory";
import { askKnowledgeBase, knowledgeQueryUrl } from "../knowledge";

const fetchMock = jest.fn();

function jsonResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as unknown as Response;
}

beforeEach(() => {
  global.fetch = fetchMock as unknown as typeof fetch;
});

afterEach(() => {
  fetchMock.mockReset();
});

describe("knowledgeQueryUrl", () => {
  it("points at the inventory API knowledge endpoint", () => {
    expect(knowledgeQueryUrl()).toBe(
      `${INVENTORY_API_URL}/knowledge/query`
    );
  });
});

describe("askKnowledgeBase", () => {
  it("posts the trimmed question and returns the generated answer", async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(200, { answer: "  The fee is 22%.  " })
    );

    const answer = await askKnowledgeBase("  How much is the fee?  ");

    expect(answer).toBe("The fee is 22%.");

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(`${INVENTORY_API_URL}/knowledge/query`);
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({
      question: "How much is the fee?",
    });
  });

  it("rejects a blank question without calling the API", async () => {
    await expect(askKnowledgeBase("   ")).rejects.toThrow(
      "Please enter a question."
    );
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("surfaces the API error detail", async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(503, { detail: "Knowledge base unavailable" })
    );

    await expect(askKnowledgeBase("anything")).rejects.toThrow(
      "Knowledge base unavailable"
    );
  });

  it("rejects an empty answer payload", async () => {
    fetchMock.mockResolvedValue(jsonResponse(200, { answer: "   " }));

    await expect(askKnowledgeBase("anything")).rejects.toThrow(
      "empty answer"
    );
  });

  it("rejects a malformed answer payload", async () => {
    fetchMock.mockResolvedValue(jsonResponse(200, { chunks: [] }));

    await expect(askKnowledgeBase("anything")).rejects.toThrow(
      "empty answer"
    );
  });

  it("falls back to a readable error when the body is not JSON", async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 500,
      json: async () => {
        throw new Error("invalid json");
      },
    } as unknown as Response);

    await expect(askKnowledgeBase("anything")).rejects.toThrow(
      "Unable to reach the knowledge base."
    );
  });
});
