import { describe, expect, it, jest } from "@jest/globals";

import type { RfpTicketSummary } from "../rfp";
import {
  computeBackoffDelay,
  connectWithReconnect,
  mergeRfpTicketEvent,
  mergeServerTickets,
  parseEventStream,
  parseReplayGap,
  parseRfpTicketCreated,
  ticketSummaryFromEvent,
  type RealtimeStatus,
  type RfpTicketCreatedEvent,
  type SseFetcher,
  type SseFrame,
} from "../realtime";

const RFP_EVENT: RfpTicketCreatedEvent = {
  ticket_id: "tkt-1",
  rfp_id: "NXV-RFP-1",
  client_name: "NubeSoft",
  client_hq: "miami",
  services_requested: ["soporte"],
  status: "analyzing",
  created_at: "2026-12-08T10:00:00Z",
};

function encodedStream(chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
}

async function parseChunks(chunks: string[]): Promise<SseFrame[]> {
  const frames: SseFrame[] = [];
  for await (const frame of parseEventStream(encodedStream(chunks))) {
    frames.push(frame);
  }
  return frames;
}

function sseResponse(text: string): Response {
  return new Response(encodedStream([text]), {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

function ticket(overrides: Partial<RfpTicketSummary> = {}): RfpTicketSummary {
  return {
    ticket_id: "tkt-1",
    rfp_id: "NXV-RFP-1",
    status: "analyzing",
    source_filename: "rfp.pdf",
    created_at: "2026-12-08T10:00:00Z",
    updated_at: "2026-12-08T10:00:00Z",
    client_name: "NubeSoft",
    client_hq: "miami",
    departments_needed: [],
    error_message: null,
    is_stale: false,
    response_state: "pending_intake",
    approval_state: "not_started",
    ...overrides,
  };
}

describe("parseEventStream", () => {
  it("parses a named event with an id and JSON data", async () => {
    const frames = await parseChunks([
      'id: 1-0\nevent: rfp_ticket_created\ndata: {"ticket_id":"tkt-1"}\n\n',
    ]);

    expect(frames).toEqual([
      {
        id: "1-0",
        event: "rfp_ticket_created",
        data: '{"ticket_id":"tkt-1"}',
      },
    ]);
  });

  it("reassembles frames split across arbitrary chunks", async () => {
    const frames = await parseChunks([
      "id: 1-0\nev",
      'ent: rfp_ticket_created\ndata: {"ticket_id":',
      '"tkt-1"}\n\n',
    ]);

    expect(frames).toHaveLength(1);
    expect(frames[0].event).toBe("rfp_ticket_created");
    expect(frames[0].data).toBe('{"ticket_id":"tkt-1"}');
  });

  it("handles CRLF line endings without creating empty frames", async () => {
    const frames = await parseChunks([
      'id: 1-0\r\nevent: rfp_ticket_created\r\ndata: {"ticket_id":"tkt-1"}\r\n\r\n',
    ]);

    expect(frames).toHaveLength(1);
    expect(frames[0].id).toBe("1-0");
  });

  it("joins multi-line data and ignores keep-alive comments", async () => {
    const frames = await parseChunks([
      ': ping\n\nevent: custom\ndata: first\ndata: second\n\n',
    ]);

    expect(frames).toEqual([{ event: "custom", data: "first\nsecond" }]);
  });

  it("parses multiple frames from one chunk", async () => {
    const frames = await parseChunks(["event: a\ndata: 1\n\nevent: b\ndata: 2\n\n"]);

    expect(frames.map((frame) => frame.event)).toEqual(["a", "b"]);
  });

  it("flushes a trailing frame that has no blank-line terminator", async () => {
    const frames = await parseChunks(["event: a\ndata: 1"]);

    expect(frames).toEqual([{ event: "a", data: "1" }]);
  });
});

describe("RFP event parsing", () => {
  function frame(data: unknown, event = "rfp_ticket_created"): SseFrame {
    return { event, data: JSON.stringify(data) };
  }

  it("accepts the briefing payload", () => {
    expect(parseRfpTicketCreated(frame(RFP_EVENT))).toEqual(RFP_EVENT);
  });

  it("rejects malformed payloads without throwing", () => {
    expect(parseRfpTicketCreated({ event: "rfp_ticket_created", data: "{" })).toBeNull();
    expect(parseRfpTicketCreated(frame({ ...RFP_EVENT, ticket_id: "" }))).toBeNull();
    expect(
      parseRfpTicketCreated(frame({ ...RFP_EVENT, status: "intake_complete" }))
    ).toBeNull();
    expect(
      parseRfpTicketCreated(frame({ ...RFP_EVENT, services_requested: "soporte" }))
    ).toBeNull();
    expect(
      parseRfpTicketCreated(frame({ ...RFP_EVENT, created_at: "not-a-date" }))
    ).toBeNull();
    expect(parseRfpTicketCreated(frame(RFP_EVENT, "other_event"))).toBeNull();
  });

  it("parses a replay_gap control frame", () => {
    expect(
      parseReplayGap({
        event: "replay_gap",
        data: '{"reason":"history_trimmed"}',
      })
    ).toEqual({ reason: "history_trimmed" });
    expect(parseReplayGap(frame(RFP_EVENT))).toBeNull();
  });

  it("maps the event to a provisional analyzing summary", () => {
    const summary = ticketSummaryFromEvent(RFP_EVENT);

    expect(summary.status).toBe("analyzing");
    expect(summary.updated_at).toBe(RFP_EVENT.created_at);
    expect(summary.response_state).toBe("pending_intake");
    expect(summary.realtime).toBe(true);
  });
});

describe("list merging", () => {
  it("prepends a new ticket and reports it as added", () => {
    const result = mergeRfpTicketEvent([ticket()], {
      ...RFP_EVENT,
      ticket_id: "tkt-2",
    });

    expect(result.added).toBe(true);
    expect(result.tickets.map((item) => item.ticket_id)).toEqual([
      "tkt-2",
      "tkt-1",
    ]);
  });

  it("does not duplicate an existing ticket", () => {
    const result = mergeRfpTicketEvent([ticket()], RFP_EVENT);

    expect(result.added).toBe(false);
    expect(result.tickets).toHaveLength(1);
  });

  it("does not downgrade a ticket that already advanced past analyzing", () => {
    const advanced = ticket({ status: "intake_complete" });
    const result = mergeRfpTicketEvent([advanced], {
      ...RFP_EVENT,
      client_name: "Other",
    });

    expect(result.tickets[0]).toBe(advanced);
    expect(result.tickets[0].status).toBe("intake_complete");
  });

  it("fills missing client metadata from the event", () => {
    const result = mergeRfpTicketEvent(
      [ticket({ client_name: null, client_hq: null })],
      RFP_EVENT
    );

    expect(result.tickets[0].client_name).toBe("NubeSoft");
    expect(result.tickets[0].client_hq).toBe("miami");
  });

  it("preserves live client metadata when a server row is still null", () => {
    const server = [ticket({ client_name: null, client_hq: null })];
    const previous = [ticket({ realtime: true })];

    const merged = mergeServerTickets(
      server,
      previous,
      Date.parse("2026-12-08T10:01:00Z")
    );

    expect(merged[0].client_name).toBe("NubeSoft");
    expect(merged[0].client_hq).toBe("miami");
  });

  it("keeps a very recent live row missing from the server page", () => {
    const server = [ticket({ ticket_id: "tkt-old" })];
    const previous = [
      ticket({
        ticket_id: "tkt-live",
        realtime: true,
        created_at: "2026-12-08T10:00:00Z",
      }),
    ];

    const merged = mergeServerTickets(
      server,
      previous,
      Date.parse("2026-12-08T10:01:00Z")
    );

    expect(merged.map((item) => item.ticket_id)).toEqual([
      "tkt-live",
      "tkt-old",
    ]);
  });

  it("drops a stale live row missing from the server page", () => {
    const server = [ticket({ ticket_id: "tkt-old" })];
    const previous = [
      ticket({
        ticket_id: "tkt-live",
        realtime: true,
        created_at: "2026-12-08T09:00:00Z",
      }),
    ];

    const merged = mergeServerTickets(
      server,
      previous,
      Date.parse("2026-12-08T10:01:00Z")
    );

    expect(merged.map((item) => item.ticket_id)).toEqual(["tkt-old"]);
  });
});

describe("reconnection", () => {
  it("replays from the last event id and stops on 401", async () => {
    const fetcher = jest.fn() as jest.MockedFunction<SseFetcher>;
    fetcher
      .mockResolvedValueOnce(
        sseResponse(
          `id: 1-0\nevent: rfp_ticket_created\ndata: ${JSON.stringify(RFP_EVENT)}\n\n`
        )
      )
      .mockResolvedValueOnce(new Response(null, { status: 401 }));
    const sleep = jest.fn(async () => {});
    const statuses: RealtimeStatus[] = [];
    const frames: SseFrame[] = [];

    await connectWithReconnect({
      url: "http://localhost:8001/events",
      fetcher,
      signal: new AbortController().signal,
      onFrame: (frame) => frames.push(frame),
      onStatus: (status) => statuses.push(status),
      sleep,
      random: () => 0,
    });

    expect(fetcher).toHaveBeenCalledTimes(2);
    const firstHeaders = new Headers(
      (fetcher.mock.calls[0][1] as RequestInit).headers
    );
    const secondHeaders = new Headers(
      (fetcher.mock.calls[1][1] as RequestInit).headers
    );
    expect(firstHeaders.get("Last-Event-ID")).toBeNull();
    expect(firstHeaders.get("Accept")).toBe("text/event-stream");
    expect(secondHeaders.get("Last-Event-ID")).toBe("1-0");
    expect(frames).toHaveLength(1);
    expect(statuses).toContain("live");
    expect(statuses[statuses.length - 1]).toBe("stopped");
    expect(sleep).toHaveBeenCalledWith(1000);
  });

  it("backs off progressively and caps the delay", async () => {
    const delays: number[] = [];
    const controller = new AbortController();
    const fetcher = jest.fn(async () => new Response(null, { status: 500 }));
    const sleep = jest.fn(async (ms: number) => {
      delays.push(ms);
      if (delays.length === 3) {
        controller.abort();
      }
    });

    await connectWithReconnect({
      url: "http://localhost:8001/events",
      fetcher,
      signal: controller.signal,
      onFrame: () => {},
      sleep,
      random: () => 0,
      maxDelayMs: 30_000,
    });

    expect(delays).toEqual([1000, 2000, 4000]);
    expect(computeBackoffDelay(10, () => 0, 30_000)).toBe(30_000);
  });

  it("stops immediately when the signal aborts", async () => {
    const controller = new AbortController();
    const fetcher = jest.fn(async () => {
      controller.abort();
      throw Object.assign(new Error("aborted"), { name: "AbortError" });
    });

    await connectWithReconnect({
      url: "http://localhost:8001/events",
      fetcher,
      signal: controller.signal,
      onFrame: () => {},
      sleep: jest.fn(async () => {}),
    });

    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});
