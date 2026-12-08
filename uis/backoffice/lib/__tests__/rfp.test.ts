import { describe, expect, it, jest } from "@jest/globals";

jest.mock("../auth/client", () => ({
  authorizedFetch: jest.fn(),
}));

import { authorizedFetch } from "../auth/client";
import {
  fetchRfpTicket,
  listRfpTickets,
  pollRfpTicket,
  uploadRfp,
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

function detail(status: string): RfpTicketDetail {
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
    raw_pdf_path: "data/raw/rfp/t-1/original.pdf",
    markdown_path: "data/raw/rfp/t-1/document.md",
    classification: null,
    routing_plan: null,
    metadata: null,
    sections: [],
    synthesis: null,
    handoff_payload: null,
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

  it("stops immediately on discarded and failed", async () => {
    const discarded = jest.fn(async () => detail("discarded"));
    expect((await pollRfpTicket("t-1", { fetcher: discarded })).status).toBe(
      "discarded"
    );
    expect(discarded).toHaveBeenCalledTimes(1);

    const failed = jest.fn(async () => detail("failed"));
    expect((await pollRfpTicket("t-2", { fetcher: failed })).status).toBe(
      "failed"
    );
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
});
