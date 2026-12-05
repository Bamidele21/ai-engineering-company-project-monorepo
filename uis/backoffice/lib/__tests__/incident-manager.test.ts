import { describe, expect, it, jest } from "@jest/globals";
import {
  INCIDENTS_PAGE_SIZE,
  IncidentRequestError,
  createIncident,
  fetchIncidentSummary,
  listIncidents,
  nextStatuses,
  paginate,
  parseIncidentApiError,
  updateIncidentStatus,
  validateIncidentForm,
  type Incident,
  type IncidentFetcher,
} from "../incident-manager";

const API = "http://incidents.test";

function jsonResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as unknown as Response;
}

function fetcherReturning(status: number, body: unknown): IncidentFetcher {
  return jest.fn(async () => jsonResponse(status, body));
}

const SAMPLE: Incident = {
  id: "11111111-1111-1111-1111-111111111111",
  title: "ATS is unreachable",
  description: "The applicant tracking system returns 502.",
  category: "technical_failure",
  status: "open",
  origin: "branch",
  branch: "miami_office",
  created_at: "2024-01-18T00:00:00Z",
  updated_at: "2024-01-18T00:00:00Z",
};

describe("listIncidents", () => {
  it("builds the filter query string and returns rows", async () => {
    const fetcher = fetcherReturning(200, [SAMPLE]);

    const rows = await listIncidents(
      { status: "open", origin: "branch", branch: "miami_office", category: "" },
      { apiUrl: API, fetcher }
    );

    expect(rows).toEqual([SAMPLE]);
    const [url, init] = (fetcher as jest.Mock).mock.calls[0] as [
      string,
      RequestInit,
    ];
    expect(url).toBe(
      `${API}/api/incidents?status=open&origin=branch&branch=miami_office`
    );
    expect(init.method).toBe("GET");
  });

  it("handles an empty list", async () => {
    const fetcher = fetcherReturning(200, []);
    await expect(
      listIncidents({}, { apiUrl: API, fetcher })
    ).resolves.toEqual([]);
  });

  it("defends against a non-array payload", async () => {
    const fetcher = fetcherReturning(200, { unexpected: true });
    await expect(
      listIncidents({}, { apiUrl: API, fetcher })
    ).resolves.toEqual([]);
  });

  it("throws a readable error when the request fails", async () => {
    const fetcher = fetcherReturning(500, { detail: "The incidents could not be loaded." });

    await expect(
      listIncidents({}, { apiUrl: API, fetcher })
    ).rejects.toThrow("The incidents could not be loaded.");
  });
});

describe("fetchIncidentSummary", () => {
  it("returns the aggregated metrics", async () => {
    const summary = {
      total: 1,
      by_status: { open: 1, in_progress: 0, resolved: 0, discarded: 0 },
      by_category: {
        technical_failure: 1,
        process_error: 0,
        client_complaint: 0,
        candidate_issue: 0,
        staff_issue: 0,
        sla_breach: 0,
        data_quality: 0,
        other: 0,
      },
      by_origin: { customer: 0, branch: 1, internal: 0 },
      by_branch: {
        central: 0,
        valencia_operations: 0,
        miami_office: 1,
        remote: 0,
      },
    };
    const fetcher = fetcherReturning(200, summary);

    await expect(
      fetchIncidentSummary({ apiUrl: API, fetcher })
    ).resolves.toEqual(summary);
  });

  it("surfaces a failure without breaking the caller", async () => {
    const fetcher = fetcherReturning(500, { detail: "boom" });
    await expect(
      fetchIncidentSummary({ apiUrl: API, fetcher })
    ).rejects.toThrow("boom");
  });
});

describe("createIncident", () => {
  it("posts the payload and returns the created incident", async () => {
    const fetcher = fetcherReturning(201, SAMPLE);

    const created = await createIncident(
      {
        title: "ATS is unreachable",
        description: "The applicant tracking system returns 502.",
        category: "technical_failure",
        origin: "branch",
        branch: "miami_office",
      },
      { apiUrl: API, fetcher }
    );

    expect(created.id).toBe(SAMPLE.id);
    const [url, init] = (fetcher as jest.Mock).mock.calls[0] as [
      string,
      RequestInit,
    ];
    expect(url).toBe(`${API}/api/incidents`);
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toMatchObject({
      title: "ATS is unreachable",
      branch: "miami_office",
    });
  });

  it("exposes per-field validation messages on a 400", async () => {
    const fetcher = fetcherReturning(400, {
      detail: {
        errors: [{ field: "title", message: "Title is required." }],
      },
    });

    await expect(
      createIncident(
        {
          title: "",
          description: "desc",
          category: "technical_failure",
          origin: "branch",
          branch: "central",
        },
        { apiUrl: API, fetcher }
      )
    ).rejects.toMatchObject({
      name: "IncidentRequestError",
      fields: { title: "Title is required." },
      message: "Title is required.",
    });
  });

  it("propagates a network failure", async () => {
    const fetcher: IncidentFetcher = jest.fn(async () => {
      throw new Error("Network error — unable to reach the server.");
    });

    await expect(
      createIncident(
        {
          title: "x",
          description: "y",
          category: "technical_failure",
          origin: "branch",
          branch: "central",
        },
        { apiUrl: API, fetcher }
      )
    ).rejects.toThrow("unable to reach the server");
  });
});

describe("updateIncidentStatus", () => {
  it("patches the status endpoint", async () => {
    const fetcher = fetcherReturning(200, { ...SAMPLE, status: "in_progress" });

    const updated = await updateIncidentStatus(SAMPLE.id, "in_progress", {
      apiUrl: API,
      fetcher,
    });

    expect(updated.status).toBe("in_progress");
    const [url, init] = (fetcher as jest.Mock).mock.calls[0] as [
      string,
      RequestInit,
    ];
    expect(url).toBe(`${API}/api/incidents/${SAMPLE.id}/status`);
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(String(init.body))).toEqual({ status: "in_progress" });
  });

  it("throws a field-scoped error for an invalid transition", async () => {
    const fetcher = fetcherReturning(400, {
      detail: {
        errors: [
          { field: "status", message: "An incident cannot move from 'open' to 'resolved'." },
        ],
      },
    });

    await expect(
      updateIncidentStatus(SAMPLE.id, "resolved", { apiUrl: API, fetcher })
    ).rejects.toBeInstanceOf(IncidentRequestError);
  });
});

describe("validateIncidentForm", () => {
  it("accepts a complete form", () => {
    expect(
      validateIncidentForm({
        title: "Server down",
        description: "ATS unreachable",
        category: "technical_failure",
        origin: "branch",
        branch: "central",
      })
    ).toEqual({});
  });

  it("flags blank required text fields", () => {
    const errors = validateIncidentForm({
      title: "   ",
      description: "",
      category: "technical_failure",
      origin: "branch",
      branch: "central",
    });

    expect(errors).toEqual({
      title: "Title is required.",
      description: "Description is required.",
    });
  });

  it("flags an invalid enum value", () => {
    const errors = validateIncidentForm({
      title: "x",
      description: "y",
      category: "nonsense" as never,
      origin: "branch",
      branch: "central",
    });

    expect(errors.category).toBe("Choose a valid category.");
  });
});

describe("nextStatuses", () => {
  it("returns the allowed lifecycle transitions", () => {
    expect(nextStatuses("open")).toEqual(["in_progress", "discarded"]);
    expect(nextStatuses("in_progress")).toEqual(["resolved", "discarded"]);
    expect(nextStatuses("resolved")).toEqual([]);
    expect(nextStatuses("discarded")).toEqual([]);
  });
});

describe("paginate", () => {
  const make = (count: number) =>
    Array.from({ length: count }, (_, index) => index + 1);

  it("slices 30 per page and reports the page count", () => {
    const result = paginate(make(96), 1);

    expect(result.items).toHaveLength(INCIDENTS_PAGE_SIZE);
    expect(result.items[0]).toBe(1);
    expect(result.items[result.items.length - 1]).toBe(30);
    expect(result.total).toBe(96);
    expect(result.totalPages).toBe(4);
  });

  it("returns the partial last page", () => {
    const result = paginate(make(96), 4);

    expect(result.items).toHaveLength(6);
    expect(result.items[0]).toBe(91);
    expect(result.page).toBe(4);
  });

  it("handles an exact multiple and an empty list", () => {
    const exact = paginate(make(30), 1);
    expect(exact.totalPages).toBe(1);
    expect(exact.items).toHaveLength(30);

    expect(paginate([], 1)).toEqual({
      items: [],
      page: 1,
      pageSize: INCIDENTS_PAGE_SIZE,
      total: 0,
      totalPages: 1,
    });
  });

  it("clamps out-of-range and invalid pages", () => {
    expect(paginate(make(96), 99).page).toBe(4);
    expect(paginate(make(96), 0).page).toBe(1);
    expect(paginate(make(96), -5).page).toBe(1);
    expect(paginate(make(96), Number.NaN).page).toBe(1);
  });
});

describe("parseIncidentApiError", () => {
  it("flattens FastAPI's default 422 list", () => {
    const parsed = parseIncidentApiError(
      { detail: [{ msg: "field required" }, { msg: "invalid value" }] },
      "fallback"
    );
    expect(parsed.message).toBe("field required. invalid value");
    expect(parsed.fields).toEqual({});
  });

  it("falls back when the payload is empty", () => {
    expect(parseIncidentApiError(null, "fallback").message).toBe("fallback");
  });
});
