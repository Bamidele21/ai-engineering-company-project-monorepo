import { describe, expect, it, jest } from "@jest/globals";

jest.mock("../auth/client", () => ({
  authorizedFetch: jest.fn(),
}));

import { authorizedFetch } from "../auth/client";
import {
  canDecideDepartment,
  canStartApproval,
  canStartResponse,
  fetchRfpFinalDocument,
  fetchRfpTicket,
  isTicketSettled,
  listRfpTickets,
  pollRfpTicket,
  startRfpApproval,
  submitRfpApproval,
  triggerRfpResponse,
  uploadRfp,
  type RfpApprovalState,
  type RfpResponseState,
  type RfpTicketDetail,
} from "../rfp";

const authorizedFetchMock = authorizedFetch as jest.MockedFunction<
  typeof authorizedFetch
>;

function jsonResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as unknown as Response;
}

function responseStateFor(status: string): RfpResponseState {
  if (status === "analyzing") return "pending_intake";
  if (status === "intake_complete") return "not_started";
  if (status === "drafting" || status === "under_evaluation") return "running";
  if (status === "needs_human_review") return "needs_human_review";
  if (status === "failed") return "failed";
  if (status === "discarded") return "discarded";
  return "unavailable";
}

function approvalStateFor(status: string): RfpApprovalState {
  if (status === "waiting_for_approval") return "waiting_for_approval";
  if (status === "done") return "complete";
  return "not_started";
}

function detail(
  status: string,
  responseState?: RfpResponseState,
  approvalState?: RfpApprovalState
): RfpTicketDetail {
  return {
    ticket_id: "t-1",
    rfp_id: "NXV-RFP-1A2B3C4D",
    status: status as RfpTicketDetail["status"],
    source_filename: "rfp.pdf",
    created_at: "2026-12-07T10:00:00Z",
    updated_at: "2026-12-07T10:01:00Z",
    client_name: "Vantex Retail Group",
    client_hq: "spain",
    departments_needed: ["seleccion"],
    error_message: null,
    is_stale: false,
    response_state: responseState ?? responseStateFor(status),
    approval_state: approvalState ?? approvalStateFor(status),
    raw_pdf_path: "data/raw/rfp/t-1/original.pdf",
    markdown_path: "data/raw/rfp/t-1/document.md",
    classification: null,
    routing_plan: null,
    metadata: null,
    sections: [],
    synthesis: null,
    handoff_payload: { schema: "rfp_intake.handoff.v1" },
    response_handoff: { schema: "rfp_response.handoff.v1" },
    response_run_id: null,
    response_phase: null,
    approval: {
      run_id: null,
      state: approvalState ?? approvalStateFor(status),
      phase: null,
      thread_id: null,
      pending_departments: [],
      arbitration: {},
      tasks: [],
      trace: [],
      final_document: null,
      error_message: null,
    },
    my_approval_departments: [],
    can_arbitrate: false,
  };
}

describe("uploadRfp", () => {
  it("posts the PDF as multipart data and returns the accepted ticket", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(202, {
        ticket_id: "t-1",
        rfp_id: "NXV-RFP-1A2B3C4D",
        status: "analyzing",
        created_at: "2026-12-07T10:00:00Z",
      })
    );
    const file = new File(["%PDF-1.4"], "rfp.pdf", {
      type: "application/pdf",
    });

    const accepted = await uploadRfp(file);

    expect(accepted.ticket_id).toBe("t-1");
    expect(accepted.status).toBe("analyzing");
    const [url, init] = authorizedFetchMock.mock.calls[0];
    expect(url).toContain("/rfp/tickets");
    expect(init?.method).toBe("POST");
    expect((init?.body as FormData).get("file")).toBe(file);
  });

  it("surfaces the API detail when the upload is rejected", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(400, { detail: "Only PDF files are accepted." })
    );
    await expect(
      uploadRfp(new File(["x"], "rfp.txt", { type: "text/plain" }))
    ).rejects.toThrow("Only PDF files are accepted.");
  });

  it("fails when the response has no ticket id", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(202, { status: "analyzing" })
    );
    await expect(
      uploadRfp(new File(["%PDF-1.4"], "rfp.pdf"))
    ).rejects.toThrow("did not return a ticket id");
  });
});

describe("fetchRfpTicket and listRfpTickets", () => {
  it("returns a ticket detail", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(200, detail("analyzing"))
    );
    const ticket = await fetchRfpTicket("t-1");
    expect(ticket.rfp_id).toBe("NXV-RFP-1A2B3C4D");
  });

  it("returns an array of ticket summaries", async () => {
    authorizedFetchMock.mockResolvedValue(jsonResponse(200, [detail("failed")]));
    const tickets = await listRfpTickets();
    expect(tickets).toHaveLength(1);
  });

  it("surfaces a list error", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(500, { detail: "boom" })
    );
    await expect(listRfpTickets()).rejects.toThrow("boom");
  });
});

describe("triggerRfpResponse", () => {
  it("posts to the response endpoint and returns the run id", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(202, {
        ticket_id: "t-1",
        run_id: "run-1",
        status: "drafting",
      })
    );

    const accepted = await triggerRfpResponse("t-1");

    expect(accepted.run_id).toBe("run-1");
    const [url, init] = authorizedFetchMock.mock.calls[0];
    expect(url).toContain("/rfp/tickets/t-1/response");
    expect(init?.method).toBe("POST");
  });

  it("surfaces a conflict when generation is already running", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(409, { detail: "already active" })
    );
    await expect(triggerRfpResponse("t-1")).rejects.toThrow("already active");
  });

  it("fails when the response has no run id", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(202, { ticket_id: "t-1", status: "drafting" })
    );
    await expect(triggerRfpResponse("t-1")).rejects.toThrow(
      "did not return a run id"
    );
  });
});

describe("response state helpers", () => {
  it("settles only when the response run is terminal", () => {
    expect(isTicketSettled(detail("drafting", "running"))).toBe(false);
    expect(isTicketSettled(detail("under_evaluation", "running"))).toBe(false);
    expect(isTicketSettled(detail("under_evaluation", "complete"))).toBe(true);
    expect(isTicketSettled(detail("intake_complete", "not_started"))).toBe(true);
    expect(isTicketSettled(detail("needs_human_review"))).toBe(true);
  });

  it("allows generation from ready, review, and retryable failure states", () => {
    expect(canStartResponse(detail("intake_complete", "not_started"))).toBe(true);
    expect(canStartResponse(detail("needs_human_review"))).toBe(true);
    expect(canStartResponse(detail("failed", "failed"))).toBe(true);
    expect(canStartResponse(detail("drafting", "running"))).toBe(false);
    expect(canStartResponse(detail("under_evaluation", "complete"))).toBe(false);
  });
});

describe("pollRfpTicket", () => {
  it("polls until intake_complete and reports each update", async () => {
    const statuses = ["analyzing", "intake_complete"];
    const fetcher = jest.fn(async () => detail(statuses.shift() ?? "intake_complete"));
    const updates: string[] = [];

    const ticket = await pollRfpTicket("t-1", {
      fetcher,
      sleep: async () => undefined,
      onUpdate: (value) => updates.push(value.status),
    });

    expect(ticket.status).toBe("intake_complete");
    expect(updates).toEqual(["analyzing", "intake_complete"]);
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it("polls through drafting and under_evaluation until the response completes", async () => {
    const tickets = [
      detail("drafting", "running"),
      detail("under_evaluation", "running"),
      detail("under_evaluation", "complete"),
    ];
    const fetcher = jest.fn(async () => tickets.shift() ?? detail("under_evaluation", "complete"));
    const updates: string[] = [];

    const ticket = await pollRfpTicket("t-1", {
      fetcher,
      sleep: async () => undefined,
      onUpdate: (value) => updates.push(value.response_state),
    });

    expect(ticket.response_state).toBe("complete");
    expect(updates).toEqual(["running", "running", "complete"]);
    expect(fetcher).toHaveBeenCalledTimes(3);
  });

  it("stops immediately on discarded, failed, and needs_human_review", async () => {
    const discarded = jest.fn(async () => detail("discarded"));
    expect((await pollRfpTicket("t-1", { fetcher: discarded })).status).toBe(
      "discarded"
    );
    expect(discarded).toHaveBeenCalledTimes(1);

    const failed = jest.fn(async () => detail("failed"));
    expect((await pollRfpTicket("t-2", { fetcher: failed })).status).toBe(
      "failed"
    );

    const review = jest.fn(async () => detail("needs_human_review"));
    expect((await pollRfpTicket("t-3", { fetcher: review })).status).toBe(
      "needs_human_review"
    );
    expect(review).toHaveBeenCalledTimes(1);
  });

  it("times out with an actionable message", async () => {
    let clock = 0;
    await expect(
      pollRfpTicket("t-1", {
        fetcher: async () => detail("analyzing"),
        now: () => clock,
        sleep: async (ms) => {
          clock += ms;
        },
        intervalMs: 10,
        timeoutMs: 25,
      })
    ).rejects.toThrow("taking longer than expected");
  });

  it("keeps polling through waiting_for_approval and stops on done", async () => {
    const tickets = [
      detail("waiting_for_approval"),
      detail("waiting_for_approval"),
      detail("done"),
    ];
    const fetcher = jest.fn(async () => tickets.shift() ?? detail("done"));
    const updates: string[] = [];

    const ticket = await pollRfpTicket("t-1", {
      fetcher,
      sleep: async () => undefined,
      onUpdate: (value) => updates.push(value.status),
    });

    expect(ticket.status).toBe("done");
    expect(updates).toEqual(["waiting_for_approval", "waiting_for_approval", "done"]);
    expect(fetcher).toHaveBeenCalledTimes(3);
  });
});

describe("approval client and permissions", () => {
  it("starts an approval run", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(202, {
        ticket_id: "t-1",
        run_id: "approval-1",
        approval_state: "queued",
      })
    );

    const accepted = await startRfpApproval("t-1");

    expect(accepted.run_id).toBe("approval-1");
    const [url, init] = authorizedFetchMock.mock.calls[0];
    expect(url).toContain("/rfp/tickets/t-1/approval");
    expect(init?.method).toBe("POST");
  });

  it("posts a decision with feedback to the department endpoint", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(202, {
        ticket_id: "t-1",
        run_id: "approval-1",
        task_id: "task-1",
        department_id: "soporte",
        action: "request_changes",
        approval_state: "resuming",
      })
    );

    await submitRfpApproval("t-1", "soporte", {
      action: "request_changes",
      feedback: "Add the 24h SLA.",
    });

    const [url, init] = authorizedFetchMock.mock.calls[0];
    expect(url).toContain("/rfp/tickets/t-1/approvals/soporte");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({
      action: "request_changes",
      feedback: "Add the 24h SLA.",
    });
  });

  it("fetches the final document", async () => {
    authorizedFetchMock.mockResolvedValue(
      jsonResponse(200, {
        document_id: "doc-1",
        ticket_id: "t-1",
        currency: "EUR",
        generated_at: "2026-12-08T00:00:00Z",
        content_markdown: "# Proposal",
        sections: [],
      })
    );

    const document = await fetchRfpFinalDocument("t-1");
    expect(document.currency).toBe("EUR");
    const [url] = authorizedFetchMock.mock.calls[0];
    expect(url).toContain("/rfp/tickets/t-1/final-document");
  });

  it("settles and gates actions by approval state", () => {
    expect(isTicketSettled(detail("waiting_for_approval"))).toBe(false);
    expect(isTicketSettled(detail("done"))).toBe(true);
    expect(isTicketSettled(detail("under_evaluation", "complete", "running"))).toBe(
      false
    );
    expect(canStartResponse(detail("waiting_for_approval"))).toBe(false);
    expect(canStartResponse(detail("done"))).toBe(false);
    expect(canStartApproval(detail("under_evaluation", "complete", "not_started"))).toBe(
      true
    );
    expect(
      canStartApproval(detail("waiting_for_approval", "complete", "waiting_for_approval"))
    ).toBe(false);
  });

  it("only exposes decision controls to the assigned owner or arbiter", () => {
    const own = { ...detail("waiting_for_approval"), my_approval_departments: ["soporte"] };
    expect(canDecideDepartment(own, "soporte")).toBe(true);
    expect(canDecideDepartment(own, "seleccion")).toBe(false);
    const arbiter = { ...own, can_arbitrate: true };
    expect(canDecideDepartment(arbiter, "seleccion")).toBe(true);
  });
});
