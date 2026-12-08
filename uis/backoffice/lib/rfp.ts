// Typed client for the RFP intake API.
//
// POST /rfp/tickets stages the PDF and returns 202 immediately; the pipeline
// runs in Celery. The browser polls GET /rfp/tickets/{id} until a terminal
// status is persisted in PostgreSQL (never Celery's result backend).

import { parseApiError } from "./api/errors";
import { authorizedFetch } from "./auth/client";

export const RFP_API_URL =
  process.env.NEXT_PUBLIC_INVENTORY_API_URL ?? "http://localhost:8001";

export const RFP_POLL_INTERVAL_MS = 2_000;
export const RFP_POLL_TIMEOUT_MS = 10 * 60 * 1000;

export type RfpStatus = "analyzing" | "discarded" | "intake_complete" | "failed";

export const RFP_STATUS_LABELS: Record<RfpStatus, string> = {
  analyzing: "Analyzing",
  discarded: "Discarded",
  intake_complete: "Intake complete",
  failed: "Failed",
};

export interface RfpAccepted {
  ticket_id: string;
  rfp_id: string;
  status: RfpStatus;
  created_at: string;
}

export interface RfpMetadata {
  client_name: string;
  client_hq: string;
  client_hq_raw: string | null;
  currency: string | null;
  services_requested: string[];
  departments_needed: string[];
  language: string | null;
  scope: string;
  deadline: string | null;
  budget_range: string | null;
  volume: Record<string, unknown>;
  missing_fields: string[];
  readability: Record<string, unknown>;
  word_count: number;
  estimated_tokens: number;
}

export interface RfpSection {
  department_id: string;
  department_name: string;
  owner: string;
  key_aspects: {
    summary?: string;
    what_nexova_needs?: string[];
    volume_figures?: Record<string, unknown>;
    estimated_effort?: string | null;
    source_quotes?: string[];
  };
  open_questions: string[];
  relevant_extracts: string[];
  rationale: string | null;
}

export interface RfpSynthesis {
  summary: string;
  what_to_ask: Array<{
    department_id: string;
    owner: string;
    ask: string;
  }>;
  coordination_notes: string[];
  unknown_departments: string[];
}

export interface RfpTicketSummary {
  ticket_id: string;
  rfp_id: string;
  status: RfpStatus;
  source_filename: string;
  created_at: string;
  updated_at: string;
  client_name: string | null;
  client_hq: string | null;
  departments_needed: string[];
  error_message: string | null;
  is_stale: boolean;
}

export interface RfpTicketDetail extends RfpTicketSummary {
  raw_pdf_path: string;
  markdown_path: string | null;
  classification: Record<string, unknown> | null;
  routing_plan: Record<string, unknown> | null;
  metadata: RfpMetadata | null;
  sections: RfpSection[];
  synthesis: RfpSynthesis | null;
  handoff_payload: Record<string, unknown> | null;
}

export function isTerminalStatus(status: string): boolean {
  return (
    status === "intake_complete" ||
    status === "discarded" ||
    status === "failed"
  );
}

export function rfpTicketsUrl(ticketId?: string): string {
  return ticketId
    ? `${RFP_API_URL}/rfp/tickets/${encodeURIComponent(ticketId)}`
    : `${RFP_API_URL}/rfp/tickets`;
}

export function rfpStatusLabel(status: string): string {
  return RFP_STATUS_LABELS[status as RfpStatus] ?? status;
}

export async function uploadRfp(file: File): Promise<RfpAccepted> {
  const formData = new FormData();
  formData.append("file", file);
  const response = await authorizedFetch(rfpTicketsUrl(), {
    method: "POST",
    body: formData,
  });
  const payload = (await response.json().catch(() => null)) as unknown;
  if (!response.ok) {
    throw new Error(parseApiError(payload, "The RFP could not be uploaded."));
  }
  if (
    !payload ||
    typeof (payload as RfpAccepted).ticket_id !== "string" ||
    !(payload as RfpAccepted).ticket_id
  ) {
    throw new Error("The RFP intake did not return a ticket id.");
  }
  return payload as RfpAccepted;
}

export async function fetchRfpTicket(ticketId: string): Promise<RfpTicketDetail> {
  const response = await authorizedFetch(rfpTicketsUrl(ticketId));
  const payload = (await response.json().catch(() => null)) as unknown;
  if (!response.ok || !payload) {
    throw new Error(parseApiError(payload, "The RFP ticket could not be loaded."));
  }
  return payload as RfpTicketDetail;
}

export async function listRfpTickets(
  status?: RfpStatus
): Promise<RfpTicketSummary[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const response = await authorizedFetch(`${rfpTicketsUrl()}${query}`);
  const payload = (await response.json().catch(() => null)) as unknown;
  if (!response.ok) {
    throw new Error(parseApiError(payload, "The RFP tickets could not be loaded."));
  }
  return Array.isArray(payload) ? (payload as RfpTicketSummary[]) : [];
}

export interface PollOptions {
  intervalMs?: number;
  timeoutMs?: number;
  now?: () => number;
  sleep?: (ms: number) => Promise<void>;
  fetcher?: (ticketId: string) => Promise<RfpTicketDetail>;
  shouldContinue?: () => boolean;
  onUpdate?: (ticket: RfpTicketDetail) => void;
}

export async function pollRfpTicket(
  ticketId: string,
  options: PollOptions = {}
): Promise<RfpTicketDetail> {
  const {
    intervalMs = RFP_POLL_INTERVAL_MS,
    timeoutMs = RFP_POLL_TIMEOUT_MS,
    now = Date.now,
    sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    fetcher = fetchRfpTicket,
    shouldContinue = () => true,
    onUpdate,
  } = options;

  const deadline = now() + timeoutMs;
  let ticket = await fetcher(ticketId);
  onUpdate?.(ticket);

  while (!isTerminalStatus(ticket.status)) {
    if (!shouldContinue()) {
      return ticket;
    }
    if (now() >= deadline) {
      throw new Error(
        "The RFP is taking longer than expected. Refresh the ticket or try again shortly."
      );
    }
    await sleep(intervalMs);
    ticket = await fetcher(ticketId);
    onUpdate?.(ticket);
  }
  return ticket;
}
