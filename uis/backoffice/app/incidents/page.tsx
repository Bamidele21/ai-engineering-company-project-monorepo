"use client";
/* eslint-disable react-hooks/set-state-in-effect */

import { useCallback, useEffect, useState } from "react";
import { BackofficeShell } from "@/components/backoffice/BackofficeShell";
import { IncidentForm } from "@/components/incidents/IncidentForm";
import { IncidentList } from "@/components/incidents/IncidentList";
import { IncidentSummary } from "@/components/incidents/IncidentSummary";
import {
  fetchIncidentSummary,
  listIncidents,
  updateIncidentStatus,
  type Incident,
  type IncidentFilters,
  type IncidentStatus,
  type IncidentSummary as IncidentSummaryData,
} from "@/lib/incident-manager";

const EMPTY_FILTERS: IncidentFilters = {
  status: "",
  origin: "",
  branch: "",
  category: "",
};

export default function IncidentsPage() {
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");
  const [filters, setFilters] = useState<IncidentFilters>(EMPTY_FILTERS);

  const [summary, setSummary] = useState<IncidentSummaryData | null>(null);
  const [summaryLoading, setSummaryLoading] = useState(true);
  const [summaryError, setSummaryError] = useState("");

  const loadIncidents = useCallback(async () => {
    setIsLoading(true);
    setError("");
    try {
      setIncidents(await listIncidents(filters));
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "The incidents could not be loaded."
      );
    } finally {
      setIsLoading(false);
    }
  }, [filters]);

  const loadSummary = useCallback(async () => {
    setSummaryLoading(true);
    setSummaryError("");
    try {
      setSummary(await fetchIncidentSummary());
    } catch (requestError) {
      setSummaryError(
        requestError instanceof Error
          ? requestError.message
          : "The incident summary could not be loaded."
      );
    } finally {
      setSummaryLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadIncidents();
  }, [loadIncidents]);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  const handleCreated = () => {
    void loadIncidents();
    void loadSummary();
  };

  const handleStatusChange = async (id: string, status: IncidentStatus) => {
    const previous = incidents;
    setIncidents((current) =>
      current.map((incident) =>
        incident.id === id ? { ...incident, status } : incident
      )
    );

    try {
      const updated = await updateIncidentStatus(id, status);
      setIncidents((current) =>
        current.map((incident) => (incident.id === id ? updated : incident))
      );
      void loadSummary();
    } catch (requestError) {
      setIncidents(previous);
      throw requestError;
    }
  };

  return (
    <BackofficeShell
      eyebrow="Customer support operations / Nexova"
      title="Incident manager"
      initials="IM"
      connectedLabel="Inventory API connected locally"
      pageClassName="incident-page"
    >
      <section className="incident-hero" id="overview">
        <div>
          <p>Centralized incident manager</p>
          <h2>Log, track, and measure every incident in one place.</h2>
          <span>
            Technical failures, client complaints, process errors, and staff
            issues — reported from the browser and tracked through the Nexova
            lifecycle.
          </span>
        </div>
        <b>
          NEX
          <br />
          OPS
        </b>
      </section>

      <IncidentForm onCreated={handleCreated} />

      <IncidentList
        incidents={incidents}
        isLoading={isLoading}
        error={error}
        filters={filters}
        onFilterChange={setFilters}
        onRetry={() => void loadIncidents()}
        onStatusChange={handleStatusChange}
      />

      <IncidentSummary
        summary={summary}
        isLoading={summaryLoading}
        error={summaryError}
        onRetry={() => void loadSummary()}
      />

      <footer>
        Nexova centralized incident operations <i /> Customer-origin history
        seeded from the helpdesk export
      </footer>
    </BackofficeShell>
  );
}
