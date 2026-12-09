"use client";

import {
  CONNECTION_LABELS,
  type ChatConnectionStatus,
} from "@/lib/chat-status";

export function AssistantWorkspaceBar({
  sessionId,
  status,
}: {
  sessionId: string | null;
  status: ChatConnectionStatus;
}) {
  return (
    <header className="assistant-bar">
      <div className="assistant-bar-title">
        <span className="assistant-bar-mark" aria-hidden="true">
          SA
        </span>
        <div>
          <strong>Support desk</strong>
          <span>
            {sessionId
              ? `Session ${sessionId.slice(0, 8)}`
              : "Starting a new session"}
          </span>
        </div>
      </div>
      <span className="assistant-connection-pill" data-status={status}>
        <span className="assistant-connection-dot" aria-hidden="true" />
        {CONNECTION_LABELS[status]}
      </span>
    </header>
  );
}
