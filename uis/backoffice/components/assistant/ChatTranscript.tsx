"use client";

import { useEffect, useRef } from "react";
import {
  StickToBottom,
  useStickToBottomContext,
  type StickToBottomContext,
} from "use-stick-to-bottom";

import { usePrefersReducedMotion } from "@/hooks/usePrefersReducedMotion";
import { findRetryText, type ChatMessageState } from "@/lib/chat";
import {
  deriveChatActivity,
  type ChatConnectionStatus,
} from "@/lib/chat-status";

import { ChatEmptyState } from "./ChatEmptyState";
import { ChatMessage } from "./ChatMessage";
import { ChatStatus } from "./ChatStatus";
import { ArrowDownIcon } from "./icons";

function latestUserMessageId(
  messages: readonly ChatMessageState[],
): string | undefined {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    if (messages[index].role === "user") {
      return messages[index].id;
    }
  }
  return undefined;
}

function useFollowLatestMessage(messages: readonly ChatMessageState[]) {
  const reducedMotion = usePrefersReducedMotion();
  const stickToBottomRef = useRef<StickToBottomContext>(null);
  const followedRef = useRef<string | null | undefined>(null);
  const latest = latestUserMessageId(messages);

  useEffect(() => {
    if (followedRef.current === latest) {
      return;
    }
    const opening = followedRef.current === null;
    followedRef.current = latest;
    void stickToBottomRef.current?.scrollToBottom({
      animation: opening || reducedMotion ? "instant" : "smooth",
    });
  }, [latest, reducedMotion]);

  return stickToBottomRef;
}

function ChatScrollButton() {
  const { isAtBottom, scrollToBottom } = useStickToBottomContext();
  const reducedMotion = usePrefersReducedMotion();

  return (
    <button
      type="button"
      className="assistant-latest"
      data-hidden={isAtBottom || undefined}
      inert={isAtBottom}
      aria-label="Latest message"
      title="Latest message"
      onClick={() => {
        void scrollToBottom({
          animation: reducedMotion ? "instant" : "smooth",
        });
      }}
    >
      <ArrowDownIcon />
    </button>
  );
}

function ChatErrorNotice({
  message,
  onDismiss,
}: {
  message: string;
  onDismiss: () => void;
}) {
  return (
    <div className="assistant-error-notice" role="alert">
      <span>{message}</span>
      <button type="button" onClick={onDismiss}>
        Dismiss
      </button>
    </div>
  );
}

export function ChatTranscript({
  messages,
  status,
  isStreaming,
  error,
  onProposalReply,
  onRetry,
  onDismissError,
  onPickSuggestion,
}: {
  messages: ChatMessageState[];
  status: ChatConnectionStatus;
  isStreaming: boolean;
  error: string;
  onProposalReply: (text: string) => void;
  onRetry: (text: string) => void;
  onDismissError: () => void;
  onPickSuggestion: (prompt: string) => void;
}) {
  const reducedMotion = usePrefersReducedMotion();
  const stickToBottomRef = useFollowLatestMessage(messages);
  const last = messages[messages.length - 1];
  const answerHasText =
    last?.role === "assistant" &&
    last.status === "streaming" &&
    last.text.trim().length > 0;
  const activity = deriveChatActivity({
    status,
    isStreaming,
    answerHasText,
  });

  // Until the answer has a word, leave its empty article out; only the
  // status line shows, so there is no blank frame above it.
  const visibleMessages =
    last?.role === "assistant" &&
    last.status === "streaming" &&
    !last.text.trim()
      ? messages.slice(0, -1)
      : messages;

  return (
    <>
      <StickToBottom
        contextRef={stickToBottomRef}
        className="assistant-transcript"
        initial={reducedMotion ? "instant" : "smooth"}
        resize={reducedMotion ? "instant" : "smooth"}
        role="log"
        aria-label="Conversation"
        aria-live="off"
      >
        <StickToBottom.Content
          className="assistant-column"
          scrollClassName="assistant-transcript-scroll"
        >
          {messages.length === 0 ? (
            <ChatEmptyState onPick={onPickSuggestion} />
          ) : (
            visibleMessages.map((message) => (
              <ChatMessage
                key={message.id}
                message={message}
                ready={status === "live"}
                retryText={
                  message.status === "failed"
                    ? findRetryText(messages, message.id)
                    : null
                }
                onProposalReply={onProposalReply}
                onRetry={onRetry}
              />
            ))
          )}
          <ChatStatus activity={activity} />
        </StickToBottom.Content>
        <ChatScrollButton />
      </StickToBottom>
      {error ? (
        <ChatErrorNotice message={error} onDismiss={onDismissError} />
      ) : null}
    </>
  );
}
