"use client";
/* eslint-disable react-hooks/set-state-in-effect */

import { useCallback, useEffect, useRef, useState } from "react";
import { BackofficeShell } from "@/components/backoffice/BackofficeShell";
import { RfpTicketDetail } from "@/components/rfp/RfpTicketDetail";
import { RfpTicketList } from "@/components/rfp/RfpTicketList";
import { RfpUploadForm } from "@/components/rfp/RfpUploadForm";
import {
  isTicketSettled,
  listRfpTickets,
  pollRfpTicket,
  startRfpApproval,
  submitRfpApproval,
  triggerRfpResponse,
  type RfpAccepted,
  type RfpApprovalAction,
  type RfpTicketDetail as RfpTicketDetailData,
  type RfpTicketSummary,
} from "@/lib/rfp";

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
  const pollGeneration = useRef(0);

  const loadTickets = useCallback(async () => {
    setListLoading(true);
    setListError("");
    try {
      setTickets(await listRfpTickets());
    } catch (requestError) {
      setListError(
        requestError instanceof Error
          ? requestError.message
          : "The RFP tickets could not be loaded."
      );
    } finally {
      setListLoading(false);
    }
  }, []);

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
    setRefreshToken((current) => current + 1);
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
      connectedLabel="Inventory API connected locally"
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

      <RfpUploadForm onUploaded={handleUploaded} />

      <div className="rfp-workspace">
        <RfpTicketList
          tickets={tickets}
          selectedId={selectedId}
          isLoading={listLoading}
          error={listError}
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
