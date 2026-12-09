"use client";

import { memo, useEffect, useRef, useState } from "react";

import {
  APPROVE_MESSAGE,
  REJECT_MESSAGE,
  type MemoryDecision,
  type MemoryProposal,
} from "@/lib/assistant";
import { copyText } from "@/lib/clipboard";
import type { ChatMessageState } from "@/lib/chat";
import { formatChatTime } from "@/lib/chat-time";

import { AssistantMarkdown } from "./AssistantMarkdown";
import { CheckIcon, CopyIcon, RetryIcon } from "./icons";

function CopyButton({ text }: { text: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  const handleCopy = async () => {
    const copied = await copyText(text);
    setState(copied ? "copied" : "failed");
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
    }
    timerRef.current = window.setTimeout(() => {
      setState("idle");
    }, 1500);
  };

  const label =
    state === "copied"
      ? "Copied"
      : state === "failed"
        ? "Copy failed"
        : "Copy message";

  return (
    <button
      type="button"
      className="assistant-action"
      onClick={handleCopy}
      aria-label={label}
      title={label}
    >
      {state === "copied" ? <CheckIcon /> : <CopyIcon />}
      <span className="assistant-action-label">{label}</span>
    </button>
  );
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
  if (!proposal) {
    return null;
  }

  if (decision) {
    return (
      <output className="assistant-decision" aria-live="polite">
        Memory {decision.decision}
        {decision.applied ? " and saved" : ""}.
      </output>
    );
  }

  return (
    <section className="assistant-proposal" aria-label="Memory proposal">
      <p className="assistant-proposal-eyebrow">
        Memory proposal · awaiting your decision
      </p>
      <p className="assistant-proposal-text">
        <strong>Remember this for next time?</strong> {proposal.text}
      </p>
      <div className="assistant-proposal-actions">
        <button
          type="button"
          className="assistant-proposal-approve"
          onClick={() => onReply(APPROVE_MESSAGE)}
          disabled={disabled}
        >
          Remember
        </button>
        <button
          type="button"
          className="assistant-proposal-reject"
          onClick={() => onReply(REJECT_MESSAGE)}
          disabled={disabled}
        >
          Discard
        </button>
      </div>
    </section>
  );
}

function ChatMessageImpl({
  message,
  ready,
  retryText,
  onProposalReply,
  onRetry,
}: {
  message: ChatMessageState;
  ready: boolean;
  retryText: string | null;
  onProposalReply: (text: string) => void;
  onRetry: (text: string) => void;
}) {
  const isUser = message.role === "user";
  const time = formatChatTime(message.createdAt);
  const streaming = message.status === "streaming";

  let stateLabel: string | null = null;
  if (streaming) {
    stateLabel = message.text ? "Writing…" : "Thinking…";
  } else if (message.status === "interrupted") {
    stateLabel = "Stopped";
  } else if (message.status === "failed") {
    stateLabel = "Couldn't finish";
  }

  const copy = message.text ? <CopyButton text={message.text} /> : null;
  const timestamp = time ? (
    <time
      className="assistant-entry-time"
      dateTime={time.iso}
      title={time.full}
    >
      {time.label}
    </time>
  ) : null;

  return (
    <article
      className="assistant-entry"
      data-role={message.role}
      data-live={streaming || undefined}
      aria-label={isUser ? "Your message" : "Assistant answer"}
    >
      <div className="assistant-entry-meta">
        {isUser ? null : (
          <span className="assistant-avatar" aria-hidden="true">
            SA
          </span>
        )}
        <span className="assistant-role">{isUser ? "You" : "Assistant"}</span>
        {stateLabel ? (
          <span className="assistant-entry-state" data-state={message.status}>
            {stateLabel}
          </span>
        ) : null}
      </div>

      {isUser ? (
        <div className="assistant-user-bubble" dir="auto">
          {message.text}
        </div>
      ) : (
        <div className="assistant-answer" dir="auto">
          <AssistantMarkdown text={message.text} streaming={streaming} />
        </div>
      )}

      {message.replaced ? (
        <p className="assistant-reconciled">
          Final answer updated after verification.
        </p>
      ) : null}

      {message.status === "failed" ? (
        <div className="assistant-message-error" role="alert">
          <p>{message.error || "This answer couldn't be completed."}</p>
          {retryText ? (
            <button
              type="button"
              className="assistant-resend"
              onClick={() => onRetry(retryText)}
            >
              <RetryIcon />
              Resend
            </button>
          ) : null}
        </div>
      ) : null}

      <MemoryProposalCard
        proposal={message.proposal}
        decision={message.decision}
        disabled={!ready}
        onReply={onProposalReply}
      />

      {copy || timestamp ? (
        <div className="assistant-entry-actions">
          {isUser ? (
            <>
              {timestamp}
              {copy}
            </>
          ) : (
            <>
              {copy}
              {timestamp}
            </>
          )}
        </div>
      ) : null}
    </article>
  );
}

export const ChatMessage = memo(ChatMessageImpl);
