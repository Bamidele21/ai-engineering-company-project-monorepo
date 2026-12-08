"use client";

import {
  canStartResponse,
  rfpStatusLabel,
  type RfpApprovalAction,
  type RfpEvaluationResult,
  type RfpMetadata,
  type RfpSection,
  type RfpTicketDetail as RfpTicketDetailData,
} from "@/lib/rfp";
import { RfpApprovalPanel } from "@/components/rfp/RfpApprovalPanel";

interface RfpTicketDetailProps {
  ticket: RfpTicketDetailData | null;
  isLoading: boolean;
  error: string;
  onRefresh: () => void;
  onGenerate: (ticketId: string) => void;
  onStartApproval: (ticketId: string) => void;
  onDecision: (
    ticketId: string,
    departmentId: string,
    action: RfpApprovalAction,
    feedback: string
  ) => void;
  actionPending: boolean;
  actionError: string;
  approvalPending: boolean;
  approvalError: string;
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

function provisionalSections(ticket: RfpTicketDetailData): RfpSection[] {
  return ticket.sections.filter(
    (section) =>
      section.evaluation_results?.review_status === "needs_human_review" ||
      section.evaluation_results?.overall_pass === false
  );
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
      title: ticket.handoff_payload ? "Response generation failed" : "Intake failed",
      body:
        ticket.error_message ??
        (ticket.handoff_payload
          ? "The proposal draft stopped before finishing. The intake analysis is preserved; retry generation when ready."
          : "The pipeline stopped before finishing. An operator can requeue the ticket."),
    };
  }
  if (ticket.status === "done") {
    return {
      tone: "success",
      title: "Final proposal ready",
      body: "Every active department signed off and the final document is stored below, ready for Sales to send.",
    };
  }
  if (ticket.status === "waiting_for_approval") {
    const pending = ticket.approval?.pending_departments ?? [];
    return {
      tone: "info",
      title: "Awaiting department sign-off",
      body:
        pending.length > 0
          ? `Each department approves independently. Pending: ${pending
              .map((id) => DEPARTMENT_LABELS[id] ?? id)
              .join(", ")}. This page refreshes automatically.`
          : "The approval run is starting. This page refreshes automatically.",
    };
  }
  if (ticket.status === "needs_human_review") {
    const provisional = provisionalSections(ticket);
    const names = provisional
      .map((section) => section.department_name)
      .join(", ");
    return {
      tone: "warning",
      title: "Provisional sections need human review",
      body: names
        ? `${names} reached the iteration limit without passing evaluation. The last draft and its evaluation are still available for Part 3.`
        : "At least one section reached the iteration limit without passing evaluation. The last draft and its evaluation are still available for Part 3.",
    };
  }
  if (ticket.status === "drafting") {
    return {
      tone: "info",
      title: "Drafting proposal sections",
      body: "The department generators are writing the proposal. This page refreshes automatically.",
    };
  }
  if (ticket.status === "under_evaluation") {
    if (ticket.response_state === "complete") {
      return {
        tone: "success",
        title: "Proposal draft ready for Part 3",
        body: "Every active department passed readability, relevance, and compliance evaluation.",
      };
    }
    return {
      tone: "info",
      title: "Evaluating proposal sections",
      body: "Readability, relevance, and compliance evaluators are running in parallel. Failed sections return to their generator with feedback.",
    };
  }
  if (ticket.status === "intake_complete") {
    if (ticket.response_state === "queued") {
      return {
        tone: "info",
        title: "Response generation queued",
        body: "The proposal draft will start shortly. This page refreshes automatically.",
      };
    }
    return {
      tone: "success",
      title: "Intake complete",
      body: "Sales can review the summary, department key aspects, and owners below. Generate the first proposal draft when ready.",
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

function EvaluationBadge({
  label,
  pass,
  detail,
}: {
  label: string;
  pass: boolean;
  detail?: string;
}) {
  return (
    <span
      className={`rfp-eval-chip ${pass ? "rfp-eval-pass" : "rfp-eval-fail"}`}
      role="listitem"
    >
      <strong>{label}</strong> {pass ? "pass" : "fail"}
      {detail ? <small>{detail}</small> : null}
    </span>
  );
}

function EvaluationBlock({ evaluation }: { evaluation: RfpEvaluationResult }) {
  const missing = evaluation.relevance.missing_aspects ?? [];
  const violations = evaluation.compliance.violations ?? [];
  const score =
    typeof evaluation.readability.score === "number"
      ? `score ${evaluation.readability.score}`
      : undefined;
  return (
    <div className="rfp-evaluation">
      <div
        className="rfp-eval-badges"
        role="list"
        aria-label="Section evaluation results"
      >
        <EvaluationBadge
          label="Readability"
          pass={evaluation.readability.pass}
          detail={score}
        />
        <EvaluationBadge label="Relevance" pass={evaluation.relevance.pass} />
        <EvaluationBadge label="Compliance" pass={evaluation.compliance.pass} />
        <span className="rfp-eval-chip rfp-eval-neutral" role="listitem">
          Iterations: {evaluation.iterations ?? evaluation.attempt ?? "—"}
        </span>
      </div>

      {missing.length > 0 ? (
        <div className="rfp-questions">
          <h4>Missing aspects</h4>
          <ul>
            {missing.map((aspect) => (
              <li key={aspect}>{aspect}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {violations.length > 0 ? (
        <div className="rfp-questions">
          <h4>Compliance violations</h4>
          <ul>
            {violations.map((violation) => (
              <li key={`${violation.rule_id}-${violation.message}`}>
                <strong>{violation.rule_id}</strong> — {violation.message}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {!evaluation.overall_pass && evaluation.feedback_for_generator ? (
        <details className="rfp-extracts">
          <summary>Feedback sent to the generator</summary>
          <p className="rfp-feedback">{evaluation.feedback_for_generator}</p>
        </details>
      ) : null}
    </div>
  );
}

function ProposalDraft({ section }: { section: RfpSection }) {
  if (!section.draft_content) {
    return null;
  }
  const evaluation = section.evaluation_results;
  const passed = evaluation?.overall_pass === true;
  return (
    <div className="rfp-proposal">
      <div className="rfp-proposal-header">
        <h4>Proposal draft</h4>
        {evaluation ? (
          <span
            className={`rfp-review-badge ${
              passed ? "rfp-review-pass" : "rfp-review-fail"
            }`}
          >
            {passed ? "Passed evaluation" : "Provisional — needs review"}
          </span>
        ) : null}
      </div>
      <div className="rfp-draft">{section.draft_content}</div>
      {evaluation ? <EvaluationBlock evaluation={evaluation} /> : null}
    </div>
  );
}

function ResponseActions({
  ticket,
  onGenerate,
  actionPending,
}: {
  ticket: RfpTicketDetailData;
  onGenerate: (ticketId: string) => void;
  actionPending: boolean;
}) {
  const responseState = ticket.response_state;
  const running = responseState === "queued" || responseState === "running";
  const complete = responseState === "complete";
  const canStart = canStartResponse(ticket);
  const noActiveDepartments = ticket.departments_needed.length === 0;

  if (!ticket.handoff_payload) {
    return null;
  }

  if (noActiveDepartments && !running && !complete) {
    return (
      <section
        className="rfp-response-actions"
        aria-labelledby="rfp-response-actions-title"
      >
        <div>
          <h3 id="rfp-response-actions-title">Proposal draft</h3>
          <p>
            No supported departments were identified for this RFP. Escalate to
            Marcos Ibáñez instead of generating a proposal.
          </p>
        </div>
      </section>
    );
  }

  if (!running && !complete && !canStart) {
    return null;
  }

  const buttonLabel =
    responseState === "not_started"
      ? "Generate response draft"
      : responseState === "needs_human_review"
        ? "Regenerate response"
        : "Retry response generation";

  return (
    <section
      className="rfp-response-actions"
      aria-labelledby="rfp-response-actions-title"
    >
      <div>
        <h3 id="rfp-response-actions-title">Proposal draft</h3>
        <p>
          {running
            ? "The generators and evaluators are working. This page refreshes automatically."
            : complete
              ? "The draft is ready for Part 3 approval."
              : "Start the per-department draft, evaluation, and retry loop."}
        </p>
      </div>
      {running ? (
        <button type="button" className="rfp-generate" disabled aria-busy="true">
          Generating…
        </button>
      ) : complete ? (
        <span className="rfp-complete-note">Ready for Part 3</span>
      ) : (
        <button
          type="button"
          className="rfp-generate"
          onClick={() => onGenerate(ticket.ticket_id)}
          disabled={actionPending}
        >
          {actionPending ? "Starting…" : buttonLabel}
        </button>
      )}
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

      <ProposalDraft section={section} />
    </article>
  );
}

export function RfpTicketDetail({
  ticket,
  isLoading,
  error,
  onRefresh,
  onGenerate,
  onStartApproval,
  onDecision,
  actionPending,
  actionError,
  approvalPending,
  approvalError,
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

      {actionError ? (
        <div className="rfp-action-error" role="alert">
          {actionError}
        </div>
      ) : null}

      <ResponseActions
        ticket={ticket}
        onGenerate={onGenerate}
        actionPending={actionPending}
      />

      <RfpApprovalPanel
        ticket={ticket}
        actionPending={approvalPending}
        actionError={approvalError}
        onStartApproval={onStartApproval}
        onDecision={(departmentId, action, feedback) =>
          onDecision(ticket.ticket_id, departmentId, action, feedback)
        }
      />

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
