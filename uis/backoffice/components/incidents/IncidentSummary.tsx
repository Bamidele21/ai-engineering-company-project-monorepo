"use client";

import {
  BRANCH_OPTIONS,
  CATEGORY_OPTIONS,
  ORIGIN_OPTIONS,
  STATUS_LABELS,
  type IncidentSummary as IncidentSummaryData,
} from "@/lib/incident-manager";

interface IncidentSummaryProps {
  summary: IncidentSummaryData | null;
  isLoading: boolean;
  error: string;
  onRetry: () => void;
}

interface GroupProps {
  title: string;
  total: number;
  counts: Record<string, number>;
  labels: Record<string, string>;
}

function Group({ title, total, counts, labels }: GroupProps) {
  const entries = Object.entries(counts);
  const max = Math.max(1, ...entries.map(([, count]) => count));
  return (
    <article className="incident-summary-card">
      <header>
        <h3>{title}</h3>
        <b>{total}</b>
      </header>
      <div className="incident-meters">
        {entries.map(([key, count]) => (
          <div key={key}>
            <span>
              {labels[key] ?? key}
              <strong>{count}</strong>
            </span>
            <i>
              <em style={{ width: `${(count / max) * 100}%` }} />
            </i>
          </div>
        ))}
      </div>
    </article>
  );
}

export function IncidentSummary({
  summary,
  isLoading,
  error,
  onRetry,
}: IncidentSummaryProps) {
  return (
    <section className="incident-manager-panel" id="summary">
      <header className="incident-manager-header">
        <div>
          <p>03 / Overview</p>
          <h2>Incident summary</h2>
          <span>Totals across status, category, origin, and branch.</span>
        </div>
      </header>

      {isLoading ? (
        <p className="incident-list-state" role="status">
          Loading summary...
        </p>
      ) : error ? (
        <div className="incident-list-state" role="alert">
          <span>{error}</span>
          <button type="button" onClick={onRetry}>
            Try again
          </button>
        </div>
      ) : summary ? (
        <div className="incident-summary-cards">
          <Group
            title="By status"
            total={summary.total}
            counts={summary.by_status}
            labels={STATUS_LABELS}
          />
          <Group
            title="By category"
            total={summary.total}
            counts={summary.by_category}
            labels={Object.fromEntries(
              CATEGORY_OPTIONS.map((option) => [option.value, option.label])
            )}
          />
          <Group
            title="By origin"
            total={summary.total}
            counts={summary.by_origin}
            labels={Object.fromEntries(
              ORIGIN_OPTIONS.map((option) => [option.value, option.label])
            )}
          />
          <Group
            title="By branch"
            total={summary.total}
            counts={summary.by_branch}
            labels={Object.fromEntries(
              BRANCH_OPTIONS.map((option) => [option.value, option.label])
            )}
          />
        </div>
      ) : null}
    </section>
  );
}
