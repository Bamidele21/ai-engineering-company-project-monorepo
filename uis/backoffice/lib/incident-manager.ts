// Typed client + domain helpers for the centralized incident manager.
//
// Reads/writes go through the Inventory API (`/api/incidents`) with the
// authenticated fetch wrapper. Tests can inject a `fetcher` so no browser
// storage or telemetry is touched.

import { authorizedFetch } from "./auth/client";

export type IncidentStatus = "open" | "in_progress" | "resolved" | "discarded";
export type IncidentOrigin = "customer" | "branch" | "internal";
export type IncidentBranch =
  | "central"
  | "valencia_operations"
  | "miami_office"
  | "remote";
export type IncidentCategory =
  | "technical_failure"
  | "process_error"
  | "client_complaint"
  | "candidate_issue"
  | "staff_issue"
  | "sla_breach"
  | "data_quality"
  | "other";

export interface Incident {
  id: string;
  title: string;
  description: string;
  category: IncidentCategory;
  status: IncidentStatus;
  origin: IncidentOrigin;
  branch: IncidentBranch;
  created_at: string;
  updated_at: string;
}

export interface IncidentSummary {
  total: number;
  by_status: Record<IncidentStatus, number>;
  by_category: Record<IncidentCategory, number>;
  by_origin: Record<IncidentOrigin, number>;
  by_branch: Record<IncidentBranch, number>;
}

export interface IncidentFilters {
  status?: IncidentStatus | "";
  origin?: IncidentOrigin | "";
  branch?: IncidentBranch | "";
  category?: IncidentCategory | "";
}

export interface IncidentCreatePayload {
  title: string;
  description: string;
  category: IncidentCategory;
  origin: IncidentOrigin;
  branch: IncidentBranch;
  status?: IncidentStatus;
}

export interface IncidentForm {
  title: string;
  description: string;
  category: IncidentCategory;
  origin: IncidentOrigin;
  branch: IncidentBranch;
}

export const INCIDENTS_API_URL =
  process.env.NEXT_PUBLIC_INVENTORY_API_URL ?? "http://localhost:8001";

export const INCIDENTS_PAGE_SIZE = 30;

export const BRANCH_OPTIONS: ReadonlyArray<{
  value: IncidentBranch;
  label: string;
}> = [
  { value: "central", label: "Central — Valencia HQ" },
  { value: "valencia_operations", label: "Valencia — Operations" },
  { value: "miami_office", label: "Miami Office" },
  { value: "remote", label: "Remote (no fixed office)" },
];

export const CATEGORY_OPTIONS: ReadonlyArray<{
  value: IncidentCategory;
  label: string;
}> = [
  { value: "technical_failure", label: "Technical failure" },
  { value: "process_error", label: "Process error" },
  { value: "client_complaint", label: "Client complaint" },
  { value: "candidate_issue", label: "Candidate issue" },
  { value: "staff_issue", label: "Staff issue" },
  { value: "sla_breach", label: "SLA breach" },
  { value: "data_quality", label: "Data quality" },
  { value: "other", label: "Other" },
];

export const ORIGIN_OPTIONS: ReadonlyArray<{
  value: IncidentOrigin;
  label: string;
}> = [
  { value: "customer", label: "Customer" },
  { value: "branch", label: "Branch" },
  { value: "internal", label: "Internal" },
];

export const STATUS_LABELS: Record<IncidentStatus, string> = {
  open: "Open",
  in_progress: "In progress",
  resolved: "Resolved",
  discarded: "Discarded",
};

export const STATUS_TRANSITIONS: Record<IncidentStatus, IncidentStatus[]> = {
  open: ["in_progress", "discarded"],
  in_progress: ["resolved", "discarded"],
  resolved: [],
  discarded: [],
};

export const INITIAL_INCIDENT_FORM: IncidentForm = {
  title: "",
  description: "",
  category: "technical_failure",
  origin: "branch",
  branch: "central",
};

const CATEGORY_VALUES = CATEGORY_OPTIONS.map((option) => option.value);
const ORIGIN_VALUES = ORIGIN_OPTIONS.map((option) => option.value);
const BRANCH_VALUES = BRANCH_OPTIONS.map((option) => option.value);

export function nextStatuses(status: IncidentStatus): IncidentStatus[] {
  return STATUS_TRANSITIONS[status] ?? [];
}

export function validateIncidentForm(form: IncidentForm): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!form.title.trim()) {
    errors.title = "Title is required.";
  }
  if (!form.description.trim()) {
    errors.description = "Description is required.";
  }
  if (!CATEGORY_VALUES.includes(form.category)) {
    errors.category = "Choose a valid category.";
  }
  if (!ORIGIN_VALUES.includes(form.origin)) {
    errors.origin = "Choose a valid origin.";
  }
  if (!BRANCH_VALUES.includes(form.branch)) {
    errors.branch = "Choose a valid branch.";
  }
  return errors;
}

export interface IncidentApiError {
  message: string;
  fields: Record<string, string>;
}

export interface PaginationResult<T> {
  items: T[];
  page: number;
  pageSize: number;
  total: number;
  totalPages: number;
}

/**
 * Slice a list into one page, clamping the requested page into range.
 *
 * An empty list still reports `page: 1` / `totalPages: 1`, so the paginator
 * never renders a blank "page 0 of 0" state. Invalid inputs (0, negative,
 * NaN, or beyond the last page) clamp to the nearest valid page.
 */
export function paginate<T>(
  items: readonly T[],
  page: number,
  pageSize: number = INCIDENTS_PAGE_SIZE
): PaginationResult<T> {
  const safeSize = Number.isFinite(pageSize)
    ? Math.max(1, Math.floor(pageSize))
    : INCIDENTS_PAGE_SIZE;
  const total = items.length;
  const totalPages = Math.max(1, Math.ceil(total / safeSize));
  const requested = Number.isFinite(page) ? Math.floor(page) : 1;
  const safePage = Math.min(Math.max(1, requested), totalPages);
  const start = (safePage - 1) * safeSize;

  return {
    items: items.slice(start, start + safeSize),
    page: safePage,
    pageSize: safeSize,
    total,
    totalPages,
  };
}

export class IncidentRequestError extends Error {
  fields: Record<string, string>;

  constructor(info: IncidentApiError) {
    super(info.message);
    this.name = "IncidentRequestError";
    this.fields = info.fields;
  }
}

/**
 * Normalise FastAPI error bodies into a message plus per-field messages.
 *
 * The incident API returns `{ detail: { errors: [{ field, message }] } }` for
 * validation failures; we also tolerate a plain string detail and FastAPI's
 * default 422 list so no error text ever reaches the user raw.
 */
export function parseIncidentApiError(
  payload: unknown,
  fallback: string
): IncidentApiError {
  const fields: Record<string, string> = {};
  let message = "";

  if (payload && typeof payload === "object") {
    const detail = (payload as { detail?: unknown }).detail;

    if (typeof detail === "string") {
      message = detail;
    } else if (Array.isArray(detail)) {
      const messages = detail
        .map((entry) =>
          entry && typeof entry === "object"
            ? (entry as { msg?: string }).msg
            : undefined
        )
        .filter((entry): entry is string => Boolean(entry));
      message = messages.join(". ");
    } else if (detail && typeof detail === "object") {
      const shaped = detail as {
        message?: unknown;
        field?: unknown;
        errors?: unknown;
      };
      if (Array.isArray(shaped.errors)) {
        for (const entry of shaped.errors) {
          if (!entry || typeof entry !== "object") {
            continue;
          }
          const { field, message: fieldMessage } = entry as {
            field?: unknown;
            message?: unknown;
          };
          if (typeof field === "string" && typeof fieldMessage === "string") {
            fields[field] = fieldMessage;
          }
        }
      } else if (
        typeof shaped.field === "string" &&
        typeof shaped.message === "string"
      ) {
        fields[shaped.field] = shaped.message;
      }
      if (typeof shaped.message === "string") {
        message = shaped.message;
      }
    }
  }

  if (!message) {
    message = Object.values(fields)[0] ?? fallback;
  }

  return { message, fields };
}

export type IncidentFetcher = (
  url: string,
  init?: RequestInit
) => Promise<Response>;

export interface IncidentClientOptions {
  apiUrl?: string;
  fetcher?: IncidentFetcher;
}

const defaultFetcher: IncidentFetcher = (url, init) =>
  authorizedFetch(url, init);

async function requestJson<T>(
  url: string,
  init: RequestInit,
  options: IncidentClientOptions,
  fallback: string
): Promise<T> {
  const fetcher = options.fetcher ?? defaultFetcher;
  const response = await fetcher(url, init);
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    throw new IncidentRequestError(parseIncidentApiError(payload, fallback));
  }
  return payload as T;
}

export async function listIncidents(
  filters: IncidentFilters = {},
  options: IncidentClientOptions = {}
): Promise<Incident[]> {
  const params = new URLSearchParams();
  for (const key of ["status", "origin", "branch", "category"] as const) {
    const value = filters[key];
    if (value) {
      params.set(key, value);
    }
  }
  const query = params.toString();
  const base = options.apiUrl ?? INCIDENTS_API_URL;
  const rows = await requestJson<Incident[]>(
    `${base}/api/incidents${query ? `?${query}` : ""}`,
    { method: "GET" },
    options,
    "The incidents could not be loaded."
  );
  return Array.isArray(rows) ? rows : [];
}

export async function fetchIncidentSummary(
  options: IncidentClientOptions = {}
): Promise<IncidentSummary> {
  const base = options.apiUrl ?? INCIDENTS_API_URL;
  return requestJson<IncidentSummary>(
    `${base}/api/incidents/summary`,
    { method: "GET" },
    options,
    "The incident summary could not be loaded."
  );
}

export async function createIncident(
  payload: IncidentCreatePayload,
  options: IncidentClientOptions = {}
): Promise<Incident> {
  const base = options.apiUrl ?? INCIDENTS_API_URL;
  return requestJson<Incident>(
    `${base}/api/incidents`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    options,
    "The incident could not be created."
  );
}

export async function updateIncidentStatus(
  id: string,
  status: IncidentStatus,
  options: IncidentClientOptions = {}
): Promise<Incident> {
  const base = options.apiUrl ?? INCIDENTS_API_URL;
  return requestJson<Incident>(
    `${base}/api/incidents/${encodeURIComponent(id)}/status`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    },
    options,
    "The incident status could not be updated."
  );
}
