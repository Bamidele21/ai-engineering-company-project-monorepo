"use client";

import type { RfpTicketCreatedEvent } from "@/lib/realtime";

interface RfpRealtimeNoticeProps {
  notice: RfpTicketCreatedEvent | null;
  recovered: boolean;
  onDismiss: () => void;
  onView: (ticketId: string) => void;
}

function formatHq(value: string | null): string {
  if (!value) {
    return "";
  }
  if (value.toLowerCase() === "spain") {
    return "Spain";
  }
  if (value.toLowerCase() === "miami") {
    return "Miami";
  }
  return value;
}

function formatServices(services: string[]): string {
  return services.length > 0 ? services.join(", ") : "services pending";
}

export function RfpRealtimeNotice({
  notice,
  recovered,
  onDismiss,
  onView,
}: RfpRealtimeNoticeProps) {
  if (!notice && !recovered) {
    return null;
  }

  return (
    <section
      className="rfp-realtime"
      role="status"
      aria-live="polite"
      aria-label="New RFP notification"
    >
      <div className="rfp-realtime-copy">
        {notice ? (
          <>
            <strong>
              New RFP from {notice.client_name ?? "a client"} — needs processing
            </strong>
            <p>
              {[formatHq(notice.client_hq), formatServices(notice.services_requested)]
                .filter(Boolean)
                .join(" · ")}
              {notice.rfp_id ? ` · ${notice.rfp_id}` : ""}
            </p>
          </>
        ) : (
          <>
            <strong>Ticket list recovered</strong>
            <p>
              The connection dropped and reconnected; the ticket list has been
              refreshed with what arrived while you were away.
            </p>
          </>
        )}
      </div>
      <div className="rfp-realtime-actions">
        {notice ? (
          <button
            type="button"
            className="rfp-realtime-view"
            onClick={() => onView(notice.ticket_id)}
          >
            View ticket
          </button>
        ) : null}
        <button
          type="button"
          className="rfp-realtime-dismiss"
          onClick={onDismiss}
          aria-label="Dismiss new RFP notification"
        >
          Dismiss
        </button>
      </div>
    </section>
  );
}
