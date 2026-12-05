"use client";

import { useState } from "react";
import {
  BRANCH_OPTIONS,
  CATEGORY_OPTIONS,
  INCIDENTS_PAGE_SIZE,
  ORIGIN_OPTIONS,
  STATUS_LABELS,
  nextStatuses,
  paginate,
  type Incident,
  type IncidentFilters,
  type IncidentStatus,
} from "@/lib/incident-manager";

interface IncidentListProps {
  incidents: Incident[];
  isLoading: boolean;
  error: string;
  filters: IncidentFilters;
  onFilterChange: (filters: IncidentFilters) => void;
  onRetry: () => void;
  onStatusChange: (id: string, status: IncidentStatus) => Promise<void>;
}

const categoryLabel = (value: string) =>
  CATEGORY_OPTIONS.find((option) => option.value === value)?.label ?? value;
const branchLabel = (value: string) =>
  BRANCH_OPTIONS.find((option) => option.value === value)?.label ?? value;
const originLabel = (value: string) =>
  ORIGIN_OPTIONS.find((option) => option.value === value)?.label ?? value;

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleDateString("en-GB", {
    timeZone: "UTC",
    year: "numeric",
    month: "short",
    day: "2-digit",
  });
}

export function IncidentList({
  incidents,
  isLoading,
  error,
  filters,
  onFilterChange,
  onRetry,
  onStatusChange,
}: IncidentListProps) {
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [rowError, setRowError] = useState("");
  const [page, setPage] = useState(1);

  const pageData = paginate(incidents, page);
  const firstRow = pageData.total === 0 ? 0 : (pageData.page - 1) * INCIDENTS_PAGE_SIZE + 1;
  const lastRow = Math.min(pageData.page * INCIDENTS_PAGE_SIZE, pageData.total);

  const changeStatus = async (incident: Incident, status: IncidentStatus) => {
    setPendingId(incident.id);
    setRowError("");
    try {
      await onStatusChange(incident.id, status);
    } catch (requestError) {
      setRowError(
        requestError instanceof Error
          ? requestError.message
          : "The status could not be updated."
      );
    } finally {
      setPendingId(null);
    }
  };

  return (
    <section className="incident-manager-panel" id="incidents">
      <header className="incident-manager-header">
        <div>
          <p>02 / Track</p>
          <h2>Open incidents</h2>
          <span>Filter the queue and advance each incident through its lifecycle.</span>
        </div>
      </header>

      <div className="incident-list-filters">
        <label className="incident-field">
          <span>Status</span>
          <select
            value={filters.status ?? ""}
            onChange={(event) => {
              setPage(1);
              onFilterChange({
                ...filters,
                status: event.target.value as IncidentFilters["status"],
              });
            }}
          >
            <option value="">All statuses</option>
            {Object.entries(STATUS_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>

        <label className="incident-field">
          <span>Origin</span>
          <select
            value={filters.origin ?? ""}
            onChange={(event) => {
              setPage(1);
              onFilterChange({
                ...filters,
                origin: event.target.value as IncidentFilters["origin"],
              });
            }}
          >
            <option value="">All origins</option>
            {ORIGIN_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>

        <label className="incident-field">
          <span>Branch</span>
          <select
            value={filters.branch ?? ""}
            onChange={(event) => {
              setPage(1);
              onFilterChange({
                ...filters,
                branch: event.target.value as IncidentFilters["branch"],
              });
            }}
          >
            <option value="">All branches</option>
            {BRANCH_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      {rowError ? (
        <p className="incident-error" role="alert">
          {rowError}
        </p>
      ) : null}

      {isLoading ? (
        <p className="incident-list-state" role="status">
          Loading incidents...
        </p>
      ) : error ? (
        <div className="incident-list-state" role="alert">
          <span>{error}</span>
          <button type="button" onClick={onRetry}>
            Try again
          </button>
        </div>
      ) : incidents.length === 0 ? (
        <p className="incident-list-state">
          No incidents match these filters yet. Log one above or clear a filter.
        </p>
      ) : (
        <>
          <div className="incident-table-wrap">
            <table className="incident-table">
            <thead>
              <tr>
                <th scope="col">Incident</th>
                <th scope="col">Branch</th>
                <th scope="col">Origin</th>
                <th scope="col">Created</th>
                <th scope="col">Status</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {pageData.items.map((incident) => {
                const options = nextStatuses(incident.status);
                return (
                  <tr key={incident.id}>
                    <td>
                      <strong>{incident.title}</strong>
                      <small>{categoryLabel(incident.category)}</small>
                    </td>
                    <td>{branchLabel(incident.branch)}</td>
                    <td>{originLabel(incident.origin)}</td>
                    <td>{formatDate(incident.created_at)}</td>
                    <td>
                      <span
                        className={`incident-badge incident-badge-${incident.status}`}
                      >
                        {STATUS_LABELS[incident.status]}
                      </span>
                    </td>
                    <td>
                      {options.length === 0 ? (
                        <span className="incident-final">Final state</span>
                      ) : (
                        <select
                          aria-label={`Update status for ${incident.title}`}
                          value=""
                          disabled={pendingId === incident.id}
                          onChange={(event) => {
                            const next = event.target.value as IncidentStatus;
                            if (next) {
                              void changeStatus(incident, next);
                            }
                          }}
                        >
                          <option value="">
                            {pendingId === incident.id ? "Updating..." : "Update..."}
                          </option>
                          {options.map((option) => (
                            <option key={option} value={option}>
                              {STATUS_LABELS[option]}
                            </option>
                          ))}
                        </select>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          </div>

          <nav className="incident-pagination" aria-label="Incident pagination">
            <span>
              Showing {firstRow}–{lastRow} of {pageData.total}
            </span>
            {pageData.totalPages > 1 ? (
              <div className="incident-pagination-controls">
                <button
                  type="button"
                  onClick={() => setPage(pageData.page - 1)}
                  disabled={pageData.page <= 1}
                >
                  ← Previous
                </button>
                <span>
                  Page {pageData.page} of {pageData.totalPages}
                </span>
                <button
                  type="button"
                  onClick={() => setPage(pageData.page + 1)}
                  disabled={pageData.page >= pageData.totalPages}
                >
                  Next →
                </button>
              </div>
            ) : null}
          </nav>
        </>
      )}
    </section>
  );
}
