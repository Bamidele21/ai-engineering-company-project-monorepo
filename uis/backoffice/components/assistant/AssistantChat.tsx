"use client";

import { useCallback, useRef, useState } from "react";

import { useAssistantChat } from "@/hooks/useAssistantChat";

import { AssistantWorkspaceBar } from "./AssistantWorkspaceBar";
import { ChatComposer } from "./ChatComposer";
import { ChatTranscript } from "./ChatTranscript";

const INPUT_ID = "assistant-message";

function sendErrorMessage(
  reason: "not-ready" | "socket-closed" | "no-session",
): string {
  switch (reason) {
    case "not-ready":
      return "The assistant is still connecting. Your draft is kept.";
    case "socket-closed":
      return "The connection dropped. Your draft is kept — try again in a moment.";
    case "no-session":
      return "The session hasn't started yet. Your draft is kept.";
  }
}

export function AssistantChat() {
  const {
    messages,
    status,
    ready,
    isStreaming,
    error,
    sessionId,
    sendMessage,
    clearError,
  } = useAssistantChat();
  const [draft, setDraft] = useState("");
  const [composerError, setComposerError] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const sendRaw = useCallback(
    (text: string): boolean => {
      const result = sendMessage(text);
      if (result.ok) {
        setComposerError("");
        return true;
      }
      if (result.reason !== "empty") {
        setComposerError(sendErrorMessage(result.reason));
      }
      return false;
    },
    [sendMessage],
  );

  // Only an accepted composer send clears the draft. Proposal decisions and
  // message retries send without touching whatever the user has typed.
  const send = useCallback(
    (text: string): boolean => {
      const accepted = sendRaw(text);
      if (accepted) {
        setDraft("");
      }
      return accepted;
    },
    [sendRaw],
  );

  const handleDraftChange = useCallback((value: string) => {
    setDraft(value);
    setComposerError("");
  }, []);

  const handlePickSuggestion = useCallback((prompt: string) => {
    setDraft(prompt);
    setComposerError("");
    requestAnimationFrame(() => {
      const input = textareaRef.current;
      if (!input) {
        return;
      }
      input.focus();
      input.setSelectionRange(prompt.length, prompt.length);
    });
  }, []);

  const handleProposalReply = useCallback(
    (text: string) => {
      sendRaw(text);
    },
    [sendRaw],
  );

  const handleRetry = useCallback(
    (text: string) => {
      sendRaw(text);
    },
    [sendRaw],
  );

  return (
    <section className="assistant-workspace" aria-label="Support assistant">
      <a className="assistant-skip" href={`#${INPUT_ID}`}>
        Skip to message box
      </a>
      <AssistantWorkspaceBar sessionId={sessionId} status={status} />
      <div className="assistant-workspace-body">
        <ChatTranscript
          messages={messages}
          status={status}
          isStreaming={isStreaming}
          error={error}
          onProposalReply={handleProposalReply}
          onRetry={handleRetry}
          onDismissError={clearError}
          onPickSuggestion={handlePickSuggestion}
        />
        <div className="assistant-composer-wrap">
          <ChatComposer
            value={draft}
            onChange={handleDraftChange}
            onSend={send}
            ready={ready}
            isStreaming={isStreaming}
            textareaRef={textareaRef}
            inputId={INPUT_ID}
            error={composerError}
          />
        </div>
      </div>
    </section>
  );
}
