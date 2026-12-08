"use client";

import { useState } from "react";

import {
  APPROVAL_DEPARTMENT_LABELS,
  type ApprovalDepartment,
} from "@/lib/approvers";
import {
  RFP_APPROVAL_STATE_LABELS,
  canDecideDepartment,
  canStartApproval,
  type RfpApprovalAction,
  type RfpApprovalTask,
  type RfpArbitrationConflict,
  type RfpFinalDocument,
  type RfpTicketDetail,
} from "@/lib/rfp";

interface RfpApprovalPanelProps {
  ticket: RfpTicketDetail;
  actionPending: boolean;
  actionError: string;
  onStartApproval: (ticketId: string) => void;
  onDecision: (
    departmentId: string,
    action: RfpApprovalAction,
    feedback: string
  ) => void;
}

const STATUS_LABELS: Record<string, string> = {
  awaiting_approval: "Awaiting approval",
  decision_pending: "Recording decision",
  approved: "Approved",
  rejected: "Rejected",
  needs_human_review: "Needs human review",
  revising: "Regenerating",
  pending_approval: "Pending",
};

function departmentLabel(departmentId: string): string {
  return (
    APPROVAL_DEPARTMENT_LABELS[departmentId as ApprovalDepartment] ??
    departmentId
  );
}

function conflictFeedback(conflict: RfpArbitrationConflict): string {
  if (typeof conflict.feedback === "string") {
    return conflict.feedback;
  }
  return Object.values(conflict.feedback ?? {}).join(" ");
}

function ArbitrationBanner({ task }: { task: RfpApprovalTask }) {
  if (!task.arbitration?.length) {
    return null;
  }
  return (
    <div className="rfp-arbitration" role="note">
      <strong>Arbitration findings</strong>
      <ul>
        {task.arbitration.map((conflict) => (
          <li key={`${task.task_id}-${conflict.trigger_id}`}>
            <span className="rfp-arbitration-trigger">{conflict.trigger_id}</span>
            <span className="rfp-arbitration-arbiter">
              Arbiter: {conflict.arbiter}
            </span>
            <p>{conflictFeedback(conflict)}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ApprovalCard({
  ticket,
  task,
  actionPending,
  onDecision,
}: {
  ticket: RfpTicketDetail;
  task: RfpApprovalTask;
  actionPending: boolean;
  onDecision: (
    departmentId: string,
    action: RfpApprovalAction,
    feedback: string
  ) => void;
}) {
  const [feedback, setFeedback] = useState("");
  const canDecide =
    task.status === "awaiting_approval" &&
    task.interrupt_pending &&
    canDecideDepartment(ticket, task.department_id);
  const needsFeedback = (action: RfpApprovalAction) => action !== "approve";
  const submit = (action: RfpApprovalAction) => {
    if (needsFeedback(action) && feedback.trim().length < 3) {
      return;
    }
    onDecision(task.department_id, action, feedback.trim());
  };

  return (
    <article className="rfp-approval-card">
      <header className="rfp-approval-card-header">
        <div>
          <h4>{departmentLabel(task.department_id)}</h4>
          <span>
            Owner: {task.owner || "—"} · revision {task.revision_round + 1}
          </span>
        </div>
        <span className={`rfp-approval-status rfp-approval-${task.status}`}>
          {STATUS_LABELS[task.status] ?? task.status}
        </span>
      </header>

      <ArbitrationBanner task={task} />

      {task.approver ? (
        <p className="rfp-approval-meta">
          Signed off by <strong>{task.approver}</strong>
          {task.approved_at ? ` · ${task.approved_at}` : ""}
        </p>
      ) : null}

      {task.decision?.feedback ? (
        <p className="rfp-approval-feedback">
          Decision feedback: {String(task.decision.feedback)}
        </p>
      ) : null}

      {task.draft_content ? (
        <details className="rfp-approval-draft">
          <summary>Review the section draft</summary>
          <div className="rfp-draft">{task.draft_content}</div>
          {task.evaluation_result ? (
            <p className="rfp-approval-meta">
              Evaluator verdict:{" "}
              {task.evaluation_result.overall_pass ? "passed" : "needs review"}
              {task.evaluation_result.compliance?.violations?.length
                ? ` · ${task.evaluation_result.compliance.violations.length} compliance issue(s)`
                : ""}
            </p>
          ) : null}
        </details>
      ) : null}

      {task.error ? (
        <p className="rfp-approval-error" role="alert">
          {task.error}
        </p>
      ) : null}

      {canDecide ? (
        <div className="rfp-approval-controls">
          <label htmlFor={`feedback-${task.task_id}`}>
            Feedback for request changes or rejection
          </label>
          <textarea
            id={`feedback-${task.task_id}`}
            value={feedback}
            rows={3}
            onChange={(event) => setFeedback(event.target.value)}
            placeholder="Tell the generator exactly what to fix before resubmitting."
          />
          <div className="rfp-approval-buttons">
            <button
              type="button"
              className="rfp-approve"
              disabled={actionPending}
              onClick={() => submit("approve")}
            >
              Approve section
            </button>
            <button
              type="button"
              className="rfp-request-changes"
              disabled={actionPending || feedback.trim().length < 3}
              onClick={() => submit("request_changes")}
            >
              Request changes
            </button>
            <button
              type="button"
              className="rfp-reject"
              disabled={actionPending || feedback.trim().length < 3}
              onClick={() => submit("reject")}
            >
              Reject section
            </button>
          </div>
        </div>
      ) : task.status === "awaiting_approval" ? (
        <p className="rfp-approval-meta">
          Waiting for the assigned department owner to sign off.
        </p>
      ) : null}
    </article>
  );
}

function TraceTimeline({ ticket }: { ticket: RfpTicketDetail }) {
  const trace = ticket.approval?.trace ?? [];
  if (!trace.length) {
    return null;
  }
  return (
    <details className="rfp-trace">
      <summary>Run trace ({trace.length} events)</summary>
      <ol>
        {trace.map((event) => (
          <li key={event.event_id}>
            <span className="rfp-trace-node">{event.node}</span>
            <span className="rfp-trace-agent">{event.agent}</span>
            {event.department_id ? (
              <span className="rfp-trace-department">
                {departmentLabel(event.department_id)}
              </span>
            ) : null}
            <time dateTime={event.timestamp}>{event.timestamp}</time>
          </li>
        ))}
      </ol>
    </details>
  );
}

function FinalDocumentPanel({
  ticket,
  document,
}: {
  ticket: RfpTicketDetail;
  document: RfpFinalDocument;
}) {
  const download = () => {
    if (typeof window === "undefined") {
      return;
    }
    const blob = new Blob([document.content_markdown], {
      type: "text/markdown;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const link = window.document.createElement("a");
    link.href = url;
    link.download = `${ticket.rfp_id}-final-proposal.md`;
    link.click();
    URL.revokeObjectURL(url);
  };
  return (
    <section className="rfp-final-document" aria-labelledby="rfp-final-title">
      <header className="rfp-block-header">
        <div>
          <h3 id="rfp-final-title">Final proposal</h3>
          <span>
            Currency: {document.currency ?? "to be confirmed"} · generated{" "}
            {document.generated_at}
          </span>
        </div>
        <button type="button" className="rfp-refresh" onClick={download}>
          Download .md
        </button>
      </header>
      <pre className="rfp-final-content">{document.content_markdown}</pre>
    </section>
  );
}

export function RfpApprovalPanel({
  ticket,
  actionPending,
  actionError,
  onStartApproval,
  onDecision,
}: RfpApprovalPanelProps) {
  const approval = ticket.approval;
  if (!ticket.handoff_payload) {
    return null;
  }
  const tasks = approval?.tasks ?? [];
  const startable = canStartApproval(ticket);
  const hasApproval = Boolean(approval?.run_id);

  return (
    <section className="rfp-block rfp-approval-panel" aria-labelledby="rfp-approval-title">
      <header className="rfp-block-header">
        <div>
          <h3 id="rfp-approval-title">Department approvals</h3>
          <span>
            {hasApproval
              ? `${RFP_APPROVAL_STATE_LABELS[approval.state]} · ${tasks.length} active section(s)`
              : "Each active department signs off independently."}
          </span>
        </div>
        {startable ? (
          <button
            type="button"
            className="rfp-generate"
            disabled={actionPending}
            onClick={() => onStartApproval(ticket.ticket_id)}
          >
            {actionPending ? "Starting…" : "Start approvals"}
          </button>
        ) : null}
      </header>

      {actionError ? (
        <div className="rfp-action-error" role="alert">
          {actionError}
        </div>
      ) : null}

      {approval?.error_message ? (
        <p className="rfp-approval-error" role="alert">
          {approval.error_message}
        </p>
      ) : null}

      {tasks.length > 0 ? (
        <div className="rfp-approval-grid">
          {tasks.map((task) => (
            <ApprovalCard
              key={task.task_id}
              ticket={ticket}
              task={task}
              actionPending={actionPending}
              onDecision={onDecision}
            />
          ))}
        </div>
      ) : (
        <p className="rfp-list-state">
          {hasApproval
            ? "The approval run is starting; this page refreshes automatically."
            : "Approvals have not started yet."}
        </p>
      )}

      <TraceTimeline ticket={ticket} />

      {approval?.final_document ? (
        <FinalDocumentPanel
          ticket={ticket}
          document={approval.final_document}
        />
      ) : null}
    </section>
  );
}
