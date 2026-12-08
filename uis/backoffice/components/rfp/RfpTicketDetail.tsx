"use client";

import {
  rfpStatusLabel,
  type RfpMetadata,
  type RfpSection,
  type RfpTicketDetail as RfpTicketDetailData,
} from "@/lib/rfp";

interface RfpTicketDetailProps {
  ticket: RfpTicketDetailData | null;
  isLoading: boolean;
  error: string;
  onRefresh: () => void;
}

const DEPARTMENT_LABELS: Record<string, string> = {
  seleccion: "Talent selection",
  capacitacion: "Corporate training",
  soporte: "Customer support",
};

function formatValue(value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  if (Array.isArray(value)) {
    return value.length > 0 ? value.map(String).join(", ") : "—";
  }
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .map(([key, item]) => `${key.replaceAll("_", " ")}: ${String(item)}`)
      .join(" · ");
  }
  return String(value);
}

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

function statusMessage(ticket: RfpTicketDetailData): {
  tone: "info" | "warning" | "success" | "error";
  title: string;
  body: string;
} {
  if (ticket.status === "discarded") {
    const reason =
      typeof ticket.classification?.reason === "string"
        ? ticket.classification.reason
        : "The classifier did not accept this document as a Nexova RFP.";
    return { tone: "warning", title: "Document discarded", body: reason };
  }
  if (ticket.status === "failed") {
    return {
      tone: "error",
      title: "Intake failed",
      body:
        ticket.error_message ??
        "The pipeline stopped before finishing. An operator can requeue the ticket.",
    };
  }
  if (ticket.status === "intake_complete") {
    return {
      tone: "success",
      title: "Intake complete",
      body: "Sales can review the summary, department key aspects, and owners below.",
    };
  }
  return {
    tone: ticket.is_stale ? "warning" : "info",
    title: ticket.is_stale ? "Still analyzing — longer than expected" : "Analyzing the document",
    body: ticket.is_stale
      ? "The ticket has been analyzing longer than expected. Refresh to check again; an operator can requeue it if it stays stuck."
      : "Converting the PDF, classifying it, and routing it to departments. This page refreshes automatically.",
  };
}

function MetadataGrid({ metadata }: { metadata: RfpMetadata }) {
  const volumeEntries = Object.entries(metadata.volume ?? {});
  const readability = metadata.readability ?? {};
  return (
    <section className="rfp-block" aria-labelledby="rfp-metadata-title">
      <header className="rfp-block-header">
        <h3 id="rfp-metadata-title">RFP metadata</h3>
      </header>
      <p className="rfp-scope">{metadata.scope || "No scope summary was extracted."}</p>
      <dl className="rfp-meta-grid">
        <div>
          <dt>Client</dt>
          <dd>{metadata.client_name || "—"}</dd>
        </div>
        <div>
          <dt>Headquarters</dt>
          <dd>
            {metadata.client_hq_raw || metadata.client_hq || "—"}
            {metadata.currency ? ` (${metadata.currency})` : ""}
          </dd>
        </div>
        <div>
          <dt>Services requested</dt>
          <dd>{formatValue(metadata.services_requested)}</dd>
        </div>
        <div>
          <dt>Deadline</dt>
          <dd>{metadata.deadline ?? "Not stated"}</dd>
        </div>
        <div>
          <dt>Budget range</dt>
          <dd>{metadata.budget_range ?? "Not stated"}</dd>
        </div>
        <div>
          <dt>Volume</dt>
          <dd>{volumeEntries.length > 0 ? formatValue(metadata.volume) : "Not stated"}</dd>
        </div>
        <div>
          <dt>Readability</dt>
          <dd>
            {metadata.word_count > 0 ? `${metadata.word_count} words` : "—"}
            {typeof readability.estimated_reading_minutes === "number"
              ? ` · ~${readability.estimated_reading_minutes} min read`
              : ""}
            {typeof readability.estimated_tokens === "number"
              ? ` · ~${readability.estimated_tokens} tokens`
              : ""}
          </dd>
        </div>
        <div>
          <dt>Open metadata questions</dt>
          <dd>
            {metadata.missing_fields.length > 0
              ? metadata.missing_fields.map((field) => field.replaceAll("_", " ")).join(", ")
              : "None"}
          </dd>
        </div>
      </dl>
    </section>
  );
}

function DepartmentSection({ section }: { section: RfpSection }) {
  const keyAspects = section.key_aspects ?? {};
  const volumeEntries = Object.entries(keyAspects.volume_figures ?? {});
  return (
    <article className="rfp-department">
      <header className="rfp-department-header">
        <div>
          <h3>{section.department_name}</h3>
          <span>Owner: {section.owner}</span>
        </div>
        <small>{DEPARTMENT_LABELS[section.department_id] ?? section.department_id}</small>
      </header>

      <p className="rfp-department-summary">
        {keyAspects.summary || "No summary was produced for this department."}
      </p>

      {(keyAspects.what_nexova_needs?.length ?? 0) > 0 ? (
        <div className="rfp-department-list">
          <h4>What Nexova needs</h4>
          <ul>
            {keyAspects.what_nexova_needs?.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {volumeEntries.length > 0 ? (
        <div className="rfp-department-list">
          <h4>Figures in the RFP</h4>
          <dl className="rfp-figures">
            {volumeEntries.map(([key, value]) => (
              <div key={key}>
                <dt>{key.replaceAll("_", " ")}</dt>
                <dd>{String(value)}</dd>
              </div>
            ))}
          </dl>
        </div>
      ) : null}

      {keyAspects.estimated_effort ? (
        <p className="rfp-effort">
          <strong>Estimated effort:</strong> {keyAspects.estimated_effort}
        </p>
      ) : null}

      {section.open_questions.length > 0 ? (
        <div className="rfp-questions">
          <h4>Open questions</h4>
          <ul>
            {section.open_questions.map((question) => (
              <li key={question}>{question}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {section.relevant_extracts.length > 0 ? (
        <details className="rfp-extracts">
          <summary>Source extracts ({section.relevant_extracts.length})</summary>
          <ul>
            {section.relevant_extracts.map((extract) => (
              <li key={extract}>{extract}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </article>
  );
}

export function RfpTicketDetail({
  ticket,
  isLoading,
  error,
  onRefresh,
}: RfpTicketDetailProps) {
  if (error) {
    return (
      <section className="rfp-panel rfp-detail" id="detail" aria-labelledby="rfp-detail-title">
        <h2 id="rfp-detail-title" className="rfp-visually-hidden">
          RFP ticket detail
        </h2>
        <div className="rfp-list-state" role="alert">
          <span>{error}</span>
          <button type="button" onClick={onRefresh}>
            Try again
          </button>
        </div>
      </section>
    );
  }

  if (!ticket) {
    return (
      <section className="rfp-panel rfp-detail" id="detail" aria-labelledby="rfp-detail-title">
        <h2 id="rfp-detail-title" className="rfp-visually-hidden">
          RFP ticket detail
        </h2>
        <p className="rfp-list-state" role="status">
          {isLoading
            ? "Loading ticket…"
            : "Select a ticket from the queue to see its analysis."}
        </p>
      </section>
    );
  }

  const status = statusMessage(ticket);
  const metadata = ticket.metadata;

  return (
    <section className="rfp-panel rfp-detail" id="detail" aria-labelledby="rfp-detail-title">
      <header className="rfp-panel-header">
        <div>
          <p>03 / Analysis</p>
          <h2 id="rfp-detail-title">{ticket.rfp_id}</h2>
          <span>
            {ticket.source_filename} · created {formatDate(ticket.created_at)} · updated{" "}
            {formatDate(ticket.updated_at)}
          </span>
        </div>
        <div className="rfp-detail-actions">
          <span className={`rfp-badge rfp-badge-${ticket.status}`}>
            {rfpStatusLabel(ticket.status)}
          </span>
          <button type="button" className="rfp-refresh" onClick={onRefresh}>
            Refresh
          </button>
        </div>
      </header>

      <div
        className={`rfp-status-banner rfp-status-${status.tone}`}
        role={status.tone === "error" ? "alert" : "status"}
        aria-live="polite"
      >
        <strong>{status.title}</strong>
        <p>{status.body}</p>
      </div>

      {ticket.is_stale && ticket.status !== "analyzing" ? (
        <p className="rfp-stale">This ticket has not been updated recently.</p>
      ) : null}

      {metadata ? <MetadataGrid metadata={metadata} /> : null}

      {ticket.synthesis ? (
        <section className="rfp-block" aria-labelledby="rfp-summary-title">
          <header className="rfp-block-header">
            <h3 id="rfp-summary-title">Sales summary</h3>
          </header>
          <p className="rfp-scope">{ticket.synthesis.summary}</p>
          {ticket.synthesis.what_to_ask.length > 0 ? (
            <ul className="rfp-asks">
              {ticket.synthesis.what_to_ask.map((item) => (
                <li key={`${item.department_id}-${item.ask}`}>
                  <strong>{item.owner}</strong>
                  <span>{item.ask}</span>
                </li>
              ))}
            </ul>
          ) : null}
          {ticket.synthesis.coordination_notes.length > 0 ? (
            <div className="rfp-questions">
              <h4>Notes for Sales</h4>
              <ul>
                {ticket.synthesis.coordination_notes.map((note) => (
                  <li key={note}>{note}</li>
                ))}
              </ul>
            </div>
          ) : null}
          {ticket.synthesis.unknown_departments.length > 0 ? (
            <p className="rfp-unknown">
              Unsupported requests: {ticket.synthesis.unknown_departments.join(", ")}
            </p>
          ) : null}
        </section>
      ) : null}

      {ticket.sections.length > 0 ? (
        <section aria-labelledby="rfp-departments-title">
          <header className="rfp-block-header">
            <h3 id="rfp-departments-title">Department key aspects</h3>
          </header>
          <div className="rfp-departments">
            {ticket.sections.map((section) => (
              <DepartmentSection key={section.department_id} section={section} />
            ))}
          </div>
        </section>
      ) : null}
    </section>
  );
}
