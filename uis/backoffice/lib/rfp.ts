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
export const RFP_POLL_TIMEOUT_MS = 30 * 60 * 1000;

export type RfpStatus =
  | "analyzing"
  | "discarded"
  | "intake_complete"
  | "drafting"
  | "under_evaluation"
  | "needs_human_review"
  | "failed";

export type RfpResponseState =
  | "pending_intake"
  | "queued"
  | "not_started"
  | "running"
  | "complete"
  | "needs_human_review"
  | "failed"
  | "discarded"
  | "unavailable";

export const RFP_STATUS_LABELS: Record<RfpStatus, string> = {
  analyzing: "Analyzing",
  discarded: "Discarded",
  intake_complete: "Intake complete",
  drafting: "Drafting",
  under_evaluation: "Evaluating",
  needs_human_review: "Needs review",
  failed: "Failed",
};

export const RFP_RESPONSE_STATE_LABELS: Record<RfpResponseState, string> = {
  pending_intake: "Intake running",
  queued: "Response queued",
  not_started: "Ready to generate",
  running: "Generating response",
  complete: "Draft ready",
  needs_human_review: "Needs human review",
  failed: "Response failed",
  discarded: "Discarded",
  unavailable: "Unavailable",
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

export interface RfpEvaluationResult {
  section_id?: string;
  department_id?: string;
  attempt?: number;
  max_attempts?: number;
  readability: {
    pass: boolean;
    score?: number | null;
    details?: Record<string, unknown>;
  };
  relevance: {
    pass: boolean;
    missing_aspects?: string[];
    details?: string;
  };
  compliance: {
    pass: boolean;
    rule_ids?: string[];
    violations?: Array<{ rule_id: string; message: string }>;
    commitments?: Record<string, unknown>;
  };
  overall_pass: boolean;
  evaluator_error?: boolean;
  feedback_for_generator?: string;
  review_status?: string;
  iterations?: number;
  open_questions?: string[];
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
  draft_content: string | null;
  evaluation_results: RfpEvaluationResult | null;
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
  response_state: RfpResponseState;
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
  response_handoff: Record<string, unknown> | null;
  response_run_id: string | null;
  response_phase: string | null;
}

export interface RfpResponseAccepted {
  ticket_id: string;
  run_id: string;
  status: RfpStatus;
  message?: string | null;
}

const SETTLED_RESPONSE_STATES = new Set<RfpResponseState>([
  "not_started",
  "complete",
  "needs_human_review",
  "failed",
  "discarded",
  "unavailable",
]);

export function isTerminalStatus(status: string): boolean {
  return (
    status === "discarded" ||
    status === "intake_complete" ||
    status === "needs_human_review" ||
    status === "failed"
  );
}

export function isTicketSettled(
  ticket: Pick<RfpTicketSummary, "status" | "response_state">
): boolean {
  if (ticket.response_state) {
    return SETTLED_RESPONSE_STATES.has(ticket.response_state);
  }
  return isTerminalStatus(ticket.status);
}

export function canStartResponse(ticket: RfpTicketDetail): boolean {
  return (
    ticket.response_state === "not_started" ||
    ticket.response_state === "needs_human_review" ||
    (ticket.response_state === "failed" && ticket.handoff_payload !== null)
  );
}

export function rfpTicketsUrl(ticketId?: string): string {
  return ticketId
    ? `${RFP_API_URL}/rfp/tickets/${encodeURIComponent(ticketId)}`
    : `${RFP_API_URL}/rfp/tickets`;
}

export function rfpResponseUrl(ticketId: string): string {
  return `${rfpTicketsUrl(ticketId)}/response`;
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

export async function triggerRfpResponse(
  ticketId: string
): Promise<RfpResponseAccepted> {
  const response = await authorizedFetch(rfpResponseUrl(ticketId), {
    method: "POST",
  });
  const payload = (await response.json().catch(() => null)) as unknown;
  if (!response.ok) {
    throw new Error(
      parseApiError(payload, "The proposal draft could not be started.")
    );
  }
  if (
    !payload ||
    typeof (payload as RfpResponseAccepted).run_id !== "string" ||
    !(payload as RfpResponseAccepted).run_id
  ) {
    throw new Error("The response run did not return a run id.");
  }
  return payload as RfpResponseAccepted;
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

  while (!isTicketSettled(ticket)) {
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
