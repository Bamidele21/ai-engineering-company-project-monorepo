"use client";

import {
  isTerminalStatus,
  rfpStatusLabel,
  type RfpTicketSummary,
} from "@/lib/rfp";

interface RfpTicketListProps {
  tickets: RfpTicketSummary[];
  selectedId: string | null;
  isLoading: boolean;
  error: string;
  liveTicketIds?: ReadonlySet<string>;
  realtimeLabel?: string;
  onSelect: (ticketId: string) => void;
  onRefresh: () => void;
}

const DEPARTMENT_LABELS: Record<string, string> = {
  seleccion: "Talent selection",
  capacitacion: "Corporate training",
  soporte: "Customer support",
};

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleString("en-GB", {
    timeZone: "UTC",
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function RfpTicketList({
  tickets,
  selectedId,
  isLoading,
  error,
  liveTicketIds,
  realtimeLabel,
  onSelect,
  onRefresh,
}: RfpTicketListProps) {
  return (
    <section className="rfp-panel rfp-list" id="tickets" aria-labelledby="rfp-list-title">
      <header className="rfp-panel-header">
        <div>
          <p>02 / Tickets</p>
          <h2 id="rfp-list-title">Intake queue</h2>
          <span>Select a ticket to see the Sales-ready summary and department contacts.</span>
        </div>
        <div className="rfp-list-tools">
          {realtimeLabel ? (
            <small className="rfp-live-status" aria-live="polite">
              {realtimeLabel}
            </small>
          ) : null}
          <button type="button" className="rfp-refresh" onClick={onRefresh}>
            Refresh
          </button>
        </div>
      </header>

      {error ? (
        <div className="rfp-list-state" role="alert">
          <span>{error}</span>
          <button type="button" onClick={onRefresh}>
            Try again
          </button>
        </div>
      ) : null}

      {!error && isLoading && tickets.length === 0 ? (
        <p className="rfp-list-state" role="status">
          Loading tickets…
        </p>
      ) : null}

      {!error && !isLoading && tickets.length === 0 ? (
        <p className="rfp-list-state">
          No RFP tickets yet. Upload a PDF above to create the first one.
        </p>
      ) : null}

      {tickets.length > 0 ? (
        <div className="rfp-table-wrap">
          <table className="rfp-table">
            <thead>
              <tr>
                <th scope="col">RFP</th>
                <th scope="col">Client</th>
                <th scope="col">Status</th>
                <th scope="col">Departments</th>
                <th scope="col">Updated</th>
                <th scope="col">
                  <span className="rfp-visually-hidden">Open</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {tickets.map((ticket) => {
                const selected = ticket.ticket_id === selectedId;
                const live = liveTicketIds?.has(ticket.ticket_id) ?? false;
                const rowClass = [
                  selected ? "rfp-row-selected" : "",
                  live ? "rfp-row-live" : "",
                ]
                  .filter(Boolean)
                  .join(" ");
                return (
                  <tr key={ticket.ticket_id} className={rowClass || undefined}>
                    <td>
                      <strong>{ticket.rfp_id}</strong>
                      {ticket.source_filename ? (
                        <small>{ticket.source_filename}</small>
                      ) : null}
                    </td>
                    <td>
                      {ticket.client_name ?? "—"}
                      {ticket.client_hq ? <small>{ticket.client_hq}</small> : null}
                    </td>
                    <td>
                      <span className={`rfp-badge rfp-badge-${ticket.status}`}>
                        {rfpStatusLabel(ticket.status)}
                      </span>
                      {ticket.response_state === "needs_human_review" ? (
                        <small className="rfp-provisional-marker">Provisional</small>
                      ) : null}
                      {ticket.approval_state === "waiting_for_approval" ||
                      ticket.approval_state === "resuming" ? (
                        <small className="rfp-approval-marker">
                          Approval pending
                        </small>
                      ) : null}
                      {ticket.approval_state === "complete" ? (
                        <small className="rfp-approval-marker">Approved</small>
                      ) : null}
                      {ticket.is_stale ? (
                        <small className="rfp-stale">Taking longer than expected</small>
                      ) : null}
                      {live ? (
                        <small className="rfp-live-marker">
                          New — needs processing
                        </small>
                      ) : null}
                    </td>
                    <td>
                      {ticket.departments_needed.length > 0
                        ? ticket.departments_needed
                            .map((id) => DEPARTMENT_LABELS[id] ?? id)
                            .join(", ")
                        : isTerminalStatus(ticket.status)
                          ? "—"
                          : "Pending"}
                    </td>
                    <td>
                      <small>{formatDate(ticket.updated_at)}</small>
                    </td>
                    <td>
                      <button
                        type="button"
                        className="rfp-row-select"
                        aria-pressed={selected}
                        onClick={() => onSelect(ticket.ticket_id)}
                      >
                        {selected ? "Viewing" : "Open"}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
