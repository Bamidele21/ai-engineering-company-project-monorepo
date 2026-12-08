"use client";

import { FormEvent, useState } from "react";

import {
  APPROVE_MESSAGE,
  REJECT_MESSAGE,
  type MemoryDecision,
  type MemoryProposal,
} from "@/lib/assistant";
import {
  useAssistantChat,
  type ChatConnectionStatus,
} from "@/hooks/useAssistantChat";
import type { ChatMessageState } from "@/lib/chat";

const EXAMPLES = [
  "Actually payroll tickets for retail clients now resolve in 24 hours, not 48.",
  "The finance client always wants email confirmation before we close a ticket.",
  "How long does payroll resolution take for retail clients now?",
];

const CONNECTION_LABELS: Record<ChatConnectionStatus, string> = {
  connecting: "Connecting…",
  live: "Live",
  reconnecting: "Reconnecting…",
  offline: "Offline",
  unauthorized: "Sign in required",
};

function messageClasses(message: ChatMessageState): string {
  const classes = [
    "assistant-message",
    message.role === "user"
      ? "assistant-message-user"
      : "assistant-message-agent",
  ];
  if (message.status === "streaming") {
    classes.push("assistant-message-streaming");
  }
  if (message.status === "interrupted") {
    classes.push("assistant-message-interrupted");
  }
  if (message.status === "failed") {
    classes.push("assistant-message-failed");
  }
  return classes.join(" ");
}

function MemoryProposalCard({
  proposal,
  decision,
  disabled,
  onReply,
}: {
  proposal: MemoryProposal | null | undefined;
  decision: MemoryDecision | null | undefined;
  disabled: boolean;
  onReply: (text: string) => void;
}) {
  return (
    <>
      {proposal ? (
        <div className="assistant-proposal">
          <p>
            <strong>Remember this for next time?</strong> {proposal.text}
          </p>
          <div className="assistant-actions">
            <button
              type="button"
              onClick={() => onReply(APPROVE_MESSAGE)}
              disabled={disabled}
            >
              Yes, remember
            </button>
            <button
              type="button"
              className="assistant-reject"
              onClick={() => onReply(REJECT_MESSAGE)}
              disabled={disabled}
            >
              No, discard
            </button>
          </div>
        </div>
      ) : null}

      {decision ? (
        <p className="assistant-decision">
          Memory {decision.decision}
          {decision.applied ? " and saved" : ""}.
        </p>
      ) : null}
    </>
  );
}

export function AssistantChat() {
  const { messages, status, ready, isStreaming, error, sessionId, sendMessage } =
    useAssistantChat();
  const [input, setInput] = useState("");

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = input;
    setInput("");
    sendMessage(text);
  };

  return (
    <>
      <section className="inventory-card inventory-form-card">
        <header>
          <h2>Talk to the support assistant</h2>
          <small>Live streaming · Interrupt anytime · Approved memory</small>
        </header>
        <form onSubmit={handleSubmit}>
          <label htmlFor="assistant-message" className="knowledge-question-label">
            Message
            <textarea
              id="assistant-message"
              className="knowledge-question"
              value={input}
              onChange={(event) => setInput(event.target.value)}
              placeholder="Ask about a ticket, stock, or policy — or correct an answer mid-stream."
              rows={3}
              maxLength={2000}
              disabled={!ready}
            />
          </label>
          <div className="inventory-form-actions">
            <button type="submit" disabled={!ready || !input.trim()}>
              {isStreaming ? "Send & interrupt" : "Send"}
            </button>
            <span className="knowledge-counter">{input.length} / 2000</span>
          </div>
          {isStreaming ? (
            <p className="assistant-stream-hint">
              Sending a new message interrupts the current answer.
            </p>
          ) : null}
        </form>
        <div className="knowledge-examples" aria-label="Example messages">
          {EXAMPLES.map((example) => (
            <button
              key={example}
              type="button"
              onClick={() => sendMessage(example)}
              disabled={!ready}
            >
              {example}
            </button>
          ))}
        </div>
      </section>

      {error ? (
        <p className="inventory-error" role="alert">
          {error}
        </p>
      ) : null}

      <section className="inventory-card assistant-card" aria-busy={isStreaming}>
        <header>
          <h2>Conversation</h2>
          <small>
            {sessionId ? `Session ${sessionId.slice(0, 8)}` : "New session"}
          </small>
        </header>
        <p className="assistant-connection" role="status" aria-live="polite">
          {CONNECTION_LABELS[status]}
          {isStreaming ? " · responding…" : ""}
        </p>

        {messages.length === 0 ? (
          <p className="knowledge-answer knowledge-answer-muted">
            Start a conversation. If the assistant learns something worth
            remembering, it will ask before saving it.
          </p>
        ) : (
          <ol className="assistant-transcript" aria-live="off">
            {messages.map((message) => (
              <li key={message.id} className={messageClasses(message)}>
                <span className="assistant-role">
                  {message.role === "user" ? "You" : "Assistant"}
                </span>
                <p>
                  {message.text}
                  {message.status === "streaming" ? (
                    <span
                      className="assistant-stream-cursor"
                      aria-hidden="true"
                    />
                  ) : null}
                </p>

                {message.status === "interrupted" ? (
                  <span className="assistant-status">Interrupted</span>
                ) : null}
                {message.status === "failed" ? (
                  <span className="assistant-status assistant-status-failed">
                    Failed
                  </span>
                ) : null}
                {message.replaced ? (
                  <p className="assistant-reconciled">
                    Final answer updated after verification.
                  </p>
                ) : null}

                <MemoryProposalCard
                  proposal={message.proposal}
                  decision={message.decision}
                  disabled={!ready}
                  onReply={sendMessage}
                />
              </li>
            ))}
          </ol>
        )}
      </section>
    </>
  );
}
