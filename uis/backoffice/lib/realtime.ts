// Client-side consumer for the backend's Server-Sent Events stream.
//
// The backoffice cannot use the native EventSource API because it cannot set
// the Authorization header; this module uses fetch + ReadableStream, parses the
// SSE wire format incrementally, and reconnects with progressive backoff while
// carrying the Last-Event-ID cursor for server-side replay.

import type { RfpTicketSummary } from "./rfp";

export const RFP_TICKET_CREATED_EVENT = "rfp_ticket_created";
export const REPLAY_GAP_EVENT = "replay_gap";

export type RealtimeStatus = "connecting" | "live" | "reconnecting" | "stopped";

export interface SseFrame {
  id?: string;
  event?: string;
  data: string;
  retry?: number;
}

export interface RfpTicketCreatedEvent {
  ticket_id: string;
  rfp_id: string;
  client_name: string | null;
  client_hq: string | null;
  services_requested: string[];
  status: "analyzing";
  created_at: string;
}

export interface ReplayGapEvent {
  reason?: string;
  requested_id?: string;
  oldest_available_id?: string;
  latest_available_id?: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Incrementally parse an SSE byte stream into frames.
 *
 * Handles UTF-8 chunks split mid-character, CRLF/LF line endings, comments
 * (`: ping`), multi-line `data:` fields, and a final unterminated frame.
 */
export async function* parseEventStream(
  body: ReadableStream<Uint8Array>
): AsyncGenerator<SseFrame> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let dataLines: string[] = [];
  let eventName: string | undefined;
  let lastId: string | undefined;
  let retry: number | undefined;

  const dispatch = (): SseFrame | null => {
    if (dataLines.length === 0 && eventName === undefined) {
      dataLines = [];
      eventName = undefined;
      retry = undefined;
      return null;
    }
    const frame: SseFrame = { data: dataLines.join("\n") };
    if (eventName !== undefined) {
      frame.event = eventName;
    }
    if (lastId !== undefined) {
      frame.id = lastId;
    }
    if (retry !== undefined) {
      frame.retry = retry;
    }
    dataLines = [];
    eventName = undefined;
    retry = undefined;
    return frame;
  };

  const processLine = (line: string): SseFrame | null => {
    if (line === "") {
      return dispatch();
    }
    if (line.startsWith(":")) {
      return null;
    }
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) {
      value = value.slice(1);
    }
    switch (field) {
      case "data":
        dataLines.push(value);
        break;
      case "event":
        eventName = value;
        break;
      case "id":
        if (!value.includes("\0")) {
          lastId = value;
        }
        break;
      case "retry": {
        const parsed = Number(value);
        if (Number.isInteger(parsed) && parsed >= 0) {
          retry = parsed;
        }
        break;
      }
      default:
        break;
    }
    return null;
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        break;
      }
      buffer += decoder.decode(value, { stream: true });
      let newline = buffer.indexOf("\n");
      while (newline !== -1) {
        let line = buffer.slice(0, newline);
        buffer = buffer.slice(newline + 1);
        if (line.endsWith("\r")) {
          line = line.slice(0, -1);
        }
        const frame = processLine(line);
        if (frame) {
          yield frame;
        }
        newline = buffer.indexOf("\n");
      }
    }
    buffer += decoder.decode();
    if (buffer.length > 0) {
      if (buffer.endsWith("\r")) {
        buffer = buffer.slice(0, -1);
      }
      const frame = processLine(buffer);
      if (frame) {
        yield frame;
      }
    }
    const finalFrame = dispatch();
    if (finalFrame) {
      yield finalFrame;
    }
  } finally {
    reader.releaseLock();
  }
}

export function parseRfpTicketCreated(
  frame: SseFrame
): RfpTicketCreatedEvent | null {
  if (frame.event !== RFP_TICKET_CREATED_EVENT) {
    return null;
  }
  let payload: unknown;
  try {
    payload = JSON.parse(frame.data);
  } catch {
    return null;
  }
  if (!isRecord(payload)) {
    return null;
  }
  if (typeof payload.ticket_id !== "string" || !payload.ticket_id) {
    return null;
  }
  if (typeof payload.rfp_id !== "string" || !payload.rfp_id) {
    return null;
  }
  if (payload.status !== "analyzing") {
    return null;
  }
  if (
    typeof payload.created_at !== "string" ||
    Number.isNaN(Date.parse(payload.created_at))
  ) {
    return null;
  }
  if (!Array.isArray(payload.services_requested)) {
    return null;
  }
  const services = payload.services_requested.filter(
    (item): item is string => typeof item === "string"
  );
  return {
    ticket_id: payload.ticket_id,
    rfp_id: payload.rfp_id,
    client_name:
      typeof payload.client_name === "string" && payload.client_name
        ? payload.client_name
        : null,
    client_hq:
      typeof payload.client_hq === "string" && payload.client_hq
        ? payload.client_hq
        : null,
    services_requested: services,
    status: "analyzing",
    created_at: payload.created_at,
  };
}

export function parseReplayGap(frame: SseFrame): ReplayGapEvent | null {
  if (frame.event !== REPLAY_GAP_EVENT) {
    return null;
  }
  try {
    const payload: unknown = JSON.parse(frame.data);
    return isRecord(payload) ? (payload as ReplayGapEvent) : {};
  } catch {
    return {};
  }
}

/** Build the temporary list row for a ticket announced by SSE. */
export function ticketSummaryFromEvent(
  event: RfpTicketCreatedEvent
): RfpTicketSummary {
  return {
    ticket_id: event.ticket_id,
    rfp_id: event.rfp_id,
    status: "analyzing",
    source_filename: "",
    created_at: event.created_at,
    updated_at: event.created_at,
    client_name: event.client_name,
    client_hq: event.client_hq,
    departments_needed: [],
    error_message: null,
    is_stale: false,
    response_state: "pending_intake",
    approval_state: "not_started",
    realtime: true,
  };
}

/**
 * Merge an event into the list without duplicating or downgrading a row that
 * has already advanced past `analyzing`.
 */
export function mergeRfpTicketEvent(
  tickets: RfpTicketSummary[],
  event: RfpTicketCreatedEvent
): { tickets: RfpTicketSummary[]; added: boolean } {
  const index = tickets.findIndex(
    (ticket) => ticket.ticket_id === event.ticket_id
  );
  if (index === -1) {
    return { tickets: [ticketSummaryFromEvent(event), ...tickets], added: true };
  }

  const existing = tickets[index];
  if (existing.status !== "analyzing") {
    return { tickets, added: false };
  }

  const merged: RfpTicketSummary = {
    ...existing,
    client_name: existing.client_name ?? event.client_name,
    client_hq: existing.client_hq ?? event.client_hq,
    realtime: existing.realtime ?? true,
  };
  if (
    merged.client_name === existing.client_name &&
    merged.client_hq === existing.client_hq &&
    merged.realtime === existing.realtime
  ) {
    return { tickets, added: false };
  }
  const next = [...tickets];
  next[index] = merged;
  return { tickets: next, added: false };
}

const REALTIME_GRACE_MS = 5 * 60 * 1000;

/**
 * Merge a fresh server page with the list currently on screen. Event-derived
 * client metadata is preserved when the server row has not caught up yet, and
 * very recent live rows missing from the page are kept.
 */
export function mergeServerTickets(
  server: RfpTicketSummary[],
  previous: RfpTicketSummary[],
  now: number = Date.now()
): RfpTicketSummary[] {
  const serverIds = new Set(server.map((ticket) => ticket.ticket_id));
  const previousById = new Map(
    previous.map((ticket) => [ticket.ticket_id, ticket])
  );
  const merged = server.map((ticket) => {
    const live = previousById.get(ticket.ticket_id);
    if (!live) {
      return ticket;
    }
    return {
      ...ticket,
      client_name: ticket.client_name ?? live.client_name,
      client_hq: ticket.client_hq ?? live.client_hq,
      realtime: live.realtime ?? ticket.realtime,
    };
  });
  const recentLive = previous.filter((ticket) => {
    if (!ticket.realtime || serverIds.has(ticket.ticket_id)) {
      return false;
    }
    const createdAt = Date.parse(ticket.created_at);
    return !Number.isNaN(createdAt) && now - createdAt < REALTIME_GRACE_MS;
  });
  return [...recentLive, ...merged];
}

export function computeBackoffDelay(
  attempt: number,
  random: () => number = Math.random,
  maxDelayMs = 30_000
): number {
  const base = Math.min(maxDelayMs, 1000 * 2 ** Math.max(0, attempt));
  return Math.min(maxDelayMs, base + Math.max(0, random()) * 250);
}

export type SseFetcher = (url: string, init: RequestInit) => Promise<Response>;

export interface ConnectOptions {
  url: string;
  fetcher: SseFetcher;
  signal: AbortSignal;
  onFrame: (frame: SseFrame) => void;
  onStatus?: (status: RealtimeStatus) => void;
  initialLastEventId?: string | null;
  sleep?: (ms: number) => Promise<void>;
  random?: () => number;
  maxDelayMs?: number;
}

function abortableSleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve();
      return;
    }
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      resolve();
    };
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

async function consumeOnce(
  options: ConnectOptions,
  lastEventId: string | null
): Promise<{ receivedFrame: boolean; lastEventId: string | null; status: number }> {
  const headers = new Headers({ Accept: "text/event-stream" });
  if (lastEventId) {
    headers.set("Last-Event-ID", lastEventId);
  }
  const response = await options.fetcher(options.url, {
    headers,
    signal: options.signal,
    cache: "no-store",
  });
  if (!response.ok) {
    return { receivedFrame: false, lastEventId, status: response.status };
  }
  if (!response.body) {
    throw new Error("The realtime stream returned no body.");
  }

  options.onStatus?.("live");
  let cursor = lastEventId;
  let receivedFrame = false;
  for await (const frame of parseEventStream(response.body)) {
    receivedFrame = true;
    if (frame.id) {
      cursor = frame.id;
    }
    options.onFrame(frame);
  }
  return { receivedFrame, lastEventId: cursor, status: response.status };
}

/**
 * Keep one SSE connection open, reconnecting with progressive backoff until
 * the signal aborts or the server rejects the token (401).
 */
export async function connectWithReconnect(
  options: ConnectOptions
): Promise<void> {
  const { signal } = options;
  const sleep =
    options.sleep ?? ((ms: number) => abortableSleep(ms, signal));
  const random = options.random ?? Math.random;
  const maxDelayMs = options.maxDelayMs ?? 30_000;

  let attempt = 0;
  let lastEventId = options.initialLastEventId ?? null;
  options.onStatus?.("connecting");

  while (!signal.aborted) {
    let receivedFrame = false;
    let status = 0;
    try {
      const result = await consumeOnce(options, lastEventId);
      lastEventId = result.lastEventId;
      receivedFrame = result.receivedFrame;
      status = result.status;
    } catch (error) {
      if (signal.aborted || (error as { name?: string } | null)?.name === "AbortError") {
        break;
      }
    }

    if (signal.aborted) {
      break;
    }
    if (status === 401) {
      options.onStatus?.("stopped");
      return;
    }

    if (receivedFrame) {
      attempt = 0;
    }
    options.onStatus?.("reconnecting");
    const delay = computeBackoffDelay(attempt, random, maxDelayMs);
    attempt += 1;
    await sleep(delay);
  }

  options.onStatus?.("stopped");
}
