"use client";
/* eslint-disable react-hooks/set-state-in-effect */

import { useCallback, useEffect, useRef, useState } from "react";
import { BackofficeShell } from "@/components/backoffice/BackofficeShell";
import { RfpRealtimeNotice } from "@/components/rfp/RfpRealtimeNotice";
import { RfpTicketDetail } from "@/components/rfp/RfpTicketDetail";
import { RfpTicketList } from "@/components/rfp/RfpTicketList";
import { RfpUploadForm } from "@/components/rfp/RfpUploadForm";
import { useRealtimeEvents } from "@/hooks/useRealtimeEvents";
import {
  isTicketSettled,
  listRfpTickets,
  pollRfpTicket,
  rfpEventsUrl,
  startRfpApproval,
  submitRfpApproval,
  triggerRfpResponse,
  type RfpAccepted,
  type RfpApprovalAction,
  type RfpTicketDetail as RfpTicketDetailData,
  type RfpTicketSummary,
} from "@/lib/rfp";
import {
  mergeRfpTicketEvent,
  mergeServerTickets,
  parseReplayGap,
  parseRfpTicketCreated,
  type RealtimeStatus,
  type RfpTicketCreatedEvent,
  type SseFrame,
} from "@/lib/realtime";

function realtimeStatusLabel(status: RealtimeStatus): string {
  switch (status) {
    case "live":
      return "Live updates on";
    case "reconnecting":
      return "Reconnecting…";
    case "stopped":
      return "Live updates paused";
    default:
      return "Connecting…";
  }
}

function shellConnectionLabel(status: RealtimeStatus): string {
  switch (status) {
    case "live":
      return "Live updates connected";
    case "reconnecting":
      return "Reconnecting to live updates…";
    case "stopped":
      return "Live updates paused";
    default:
      return "Connecting to live updates…";
  }
}

export default function RfpPage() {
  const [tickets, setTickets] = useState<RfpTicketSummary[]>([]);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selected, setSelected] = useState<RfpTicketDetailData | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionPending, setActionPending] = useState(false);
  const [approvalError, setApprovalError] = useState("");
  const [approvalPending, setApprovalPending] = useState(false);
  const [refreshToken, setRefreshToken] = useState(0);
  const [liveNotice, setLiveNotice] = useState<RfpTicketCreatedEvent | null>(null);
  const [recoveredNotice, setRecoveredNotice] = useState(false);
  const [liveTicketIds, setLiveTicketIds] = useState<ReadonlySet<string>>(
    () => new Set()
  );
  const pollGeneration = useRef(0);
  const listReadyRef = useRef(false);
  const pendingEventsRef = useRef<RfpTicketCreatedEvent[]>([]);
  const knownTicketIdsRef = useRef<Set<string>>(new Set());
  const lastReplayGapAtRef = useRef(0);

  const loadTickets = useCallback(async () => {
    setListLoading(true);
    setListError("");
    try {
      const fetched = await listRfpTickets();
      fetched.forEach((ticket) =>
        knownTicketIdsRef.current.add(ticket.ticket_id)
      );
      const serverStatuses = new Map(
        fetched.map((ticket) => [ticket.ticket_id, ticket.status])
      );
      setLiveTicketIds((current) => {
        if (current.size === 0) {
          return current;
        }
        const next = new Set<string>();
        for (const ticketId of current) {
          const status = serverStatuses.get(ticketId);
          if (status === undefined || status === "analyzing") {
            next.add(ticketId);
          }
        }
        return next.size === current.size ? current : next;
      });
      const pending = pendingEventsRef.current;
      pendingEventsRef.current = [];
      setTickets((current) => {
        let next = mergeServerTickets(fetched, current);
        for (const event of pending) {
          next = mergeRfpTicketEvent(next, event).tickets;
        }
        return next;
      });
    } catch (requestError) {
      setListError(
        requestError instanceof Error
          ? requestError.message
          : "The RFP tickets could not be loaded."
      );
      const pending = pendingEventsRef.current;
      pendingEventsRef.current = [];
      if (pending.length > 0) {
        setTickets((current) => {
          let next = current;
          for (const event of pending) {
            next = mergeRfpTicketEvent(next, event).tickets;
          }
          return next;
        });
      }
    } finally {
      listReadyRef.current = true;
      setListLoading(false);
    }
  }, []);

  const handleRealtimeFrame = useCallback(
    (frame: SseFrame) => {
      if (parseReplayGap(frame)) {
        const now = Date.now();
        if (now - lastReplayGapAtRef.current > 5_000) {
          lastReplayGapAtRef.current = now;
          setRecoveredNotice(true);
          void loadTickets();
        }
        return;
      }

      const event = parseRfpTicketCreated(frame);
      if (!event) {
        return;
      }

      const isNew = !knownTicketIdsRef.current.has(event.ticket_id);
      knownTicketIdsRef.current.add(event.ticket_id);
      if (isNew) {
        setLiveNotice(event);
        setLiveTicketIds((current) => {
          if (current.has(event.ticket_id)) {
            return current;
          }
          const next = new Set(current);
          next.add(event.ticket_id);
          return next;
        });
      }

      if (!listReadyRef.current) {
        pendingEventsRef.current.push(event);
        return;
      }
      setTickets((current) => mergeRfpTicketEvent(current, event).tickets);
    },
    [loadTickets]
  );

  const realtimeStatus = useRealtimeEvents({
    url: rfpEventsUrl(),
    onFrame: handleRealtimeFrame,
  });

  useEffect(() => {
    void loadTickets();
  }, [loadTickets, refreshToken]);

  useEffect(() => {
    if (!selectedId) {
      setSelected(null);
      setDetailError("");
      return;
    }

    let cancelled = false;
    const generation = ++pollGeneration.current;
    const shouldContinue = () =>
      !cancelled && pollGeneration.current === generation;

    setDetailLoading(true);
    setDetailError("");

    void pollRfpTicket(selectedId, {
      shouldContinue,
      onUpdate: (ticket) => {
        if (!shouldContinue()) {
          return;
        }
        setSelected(ticket);
        setDetailLoading(false);
      },
    })
      .then((ticket) => {
        if (!shouldContinue()) {
          return;
        }
        setSelected(ticket);
        setDetailLoading(false);
        if (isTicketSettled(ticket)) {
          void loadTickets();
        }
      })
      .catch((requestError) => {
        if (!shouldContinue()) {
          return;
        }
        setDetailError(
          requestError instanceof Error
            ? requestError.message
            : "The RFP ticket could not be loaded."
        );
        setDetailLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [selectedId, refreshToken, loadTickets]);

  const refresh = useCallback(() => {
    setLiveTicketIds(new Set());
    setRefreshToken((current) => current + 1);
  }, []);

  const dismissRealtimeNotice = useCallback(() => {
    setLiveNotice(null);
    setRecoveredNotice(false);
  }, []);

  const viewRealtimeTicket = useCallback((ticketId: string) => {
    setLiveNotice(null);
    setRecoveredNotice(false);
    setSelectedId(ticketId);
  }, []);

  const handleUploaded = (accepted: RfpAccepted) => {
    setActionError("");
    setSelectedId(accepted.ticket_id);
    refresh();
  };

  const handleSelect = (ticketId: string) => {
    setActionError("");
    if (ticketId === selectedId) {
      refresh();
      return;
    }
    setSelectedId(ticketId);
  };

  const handleGenerate = useCallback(
    async (ticketId: string) => {
      setActionPending(true);
      setActionError("");
      try {
        await triggerRfpResponse(ticketId);
        refresh();
      } catch (requestError) {
        setActionError(
          requestError instanceof Error
            ? requestError.message
            : "The proposal draft could not be started."
        );
      } finally {
        setActionPending(false);
      }
    },
    [refresh]
  );

  const handleStartApproval = useCallback(
    async (ticketId: string) => {
      setApprovalPending(true);
      setApprovalError("");
      try {
        await startRfpApproval(ticketId);
        refresh();
      } catch (requestError) {
        setApprovalError(
          requestError instanceof Error
            ? requestError.message
            : "The approval run could not be started."
        );
      } finally {
        setApprovalPending(false);
      }
    },
    [refresh]
  );

  const handleDecision = useCallback(
    async (
      ticketId: string,
      departmentId: string,
      action: RfpApprovalAction,
      feedback: string
    ) => {
      setApprovalPending(true);
      setApprovalError("");
      try {
        await submitRfpApproval(ticketId, departmentId, { action, feedback });
        refresh();
      } catch (requestError) {
        setApprovalError(
          requestError instanceof Error
            ? requestError.message
            : "The approval decision could not be recorded."
        );
      } finally {
        setApprovalPending(false);
      }
    },
    [refresh]
  );

  return (
    <BackofficeShell
      eyebrow="Sales operations / Nexova"
      title="RFP intake"
      initials="RF"
      connectedLabel={shellConnectionLabel(realtimeStatus)}
      pageClassName="rfp-page"
    >
      <section className="rfp-hero" id="overview">
        <div>
          <p>Proposal intake</p>
          <h2>Know who to ask before the proposal work starts.</h2>
          <span>
            Upload a client RFP. The agents classify it, extract metadata and
            readability, and split the analysis across only the departments the
            requested services need — with a named owner for every ask.
          </span>
        </div>
        <b>
          RFP
          <br />
          INTAKE
        </b>
      </section>

      <RfpRealtimeNotice
        notice={liveNotice}
        recovered={recoveredNotice && !liveNotice}
        onDismiss={dismissRealtimeNotice}
        onView={viewRealtimeTicket}
      />

      <RfpUploadForm onUploaded={handleUploaded} />

      <div className="rfp-workspace">
        <RfpTicketList
          tickets={tickets}
          selectedId={selectedId}
          isLoading={listLoading}
          error={listError}
          liveTicketIds={liveTicketIds}
          realtimeLabel={realtimeStatusLabel(realtimeStatus)}
          onSelect={handleSelect}
          onRefresh={refresh}
        />
        <RfpTicketDetail
          ticket={selected}
          isLoading={detailLoading}
          error={detailError}
          onRefresh={refresh}
          onGenerate={handleGenerate}
          onStartApproval={handleStartApproval}
          onDecision={handleDecision}
          actionPending={actionPending}
          actionError={actionError}
          approvalPending={approvalPending}
          approvalError={approvalError}
        />
      </div>

      <footer className="rfp-footer">
        Nexova RFP intake <i /> Classifier · orchestrator · department workers ·
        synthesizer
      </footer>
    </BackofficeShell>
  );
}
