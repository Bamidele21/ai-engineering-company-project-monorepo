"use client";

import { FormEvent, useState } from "react";
import {
  APPROVE_MESSAGE,
  ASSISTANT_CONVERSATION_KEY,
  REJECT_MESSAGE,
  sendAssistantMessage,
  type MemoryDecision,
  type MemoryProposal,
} from "@/lib/assistant";

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  proposal?: MemoryProposal | null;
  decision?: MemoryDecision | null;
}

let messageCounter = 0;

function nextMessageId(): string {
  messageCounter += 1;
  return `m-${Date.now()}-${messageCounter}`;
}

function readStoredConversation(): string | null {
  if (typeof window === "undefined") {
    return null;
  }
  try {
    return window.localStorage.getItem(ASSISTANT_CONVERSATION_KEY);
  } catch {
    return null;
  }
}

function storeConversation(conversationId: string): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    window.localStorage.setItem(ASSISTANT_CONVERSATION_KEY, conversationId);
  } catch {
    // Storage can be unavailable (private mode); the in-memory id still works.
  }
}

const EXAMPLES = [
  "Actually payroll tickets for retail clients now resolve in 24 hours, not 48.",
  "The finance client always wants email confirmation before we close a ticket.",
  "How long does payroll resolution take for retail clients now?",
];

export function AssistantChat() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState("");

  const send = async (raw: string) => {
    const trimmed = raw.trim();
    if (!trimmed) {
      setError("Please type a message for the support assistant.");
      return;
    }

    setMessages((current) => [
      ...current,
      { id: nextMessageId(), role: "user", text: trimmed },
    ]);
    setInput("");
    setError("");
    setIsLoading(true);

    try {
      const reply = await sendAssistantMessage(
        trimmed,
        conversationId ?? readStoredConversation(),
      );
      setConversationId(reply.conversation_id);
      storeConversation(reply.conversation_id);
      setMessages((current) => [
        ...current,
        {
          id: nextMessageId(),
          role: "assistant",
          text: reply.answer,
          proposal: reply.memory_proposal,
          decision: reply.memory_decision,
        },
      ]);
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "Unable to reach the support assistant.",
      );
    } finally {
      setIsLoading(false);
    }
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void send(input);
  };

  return (
    <>
      <section className="inventory-card inventory-form-card">
        <header>
          <h2>Talk to the support assistant</h2>
          <small>Approved memory · MCP tools · RAG</small>
        </header>
        <form onSubmit={handleSubmit}>
          <label htmlFor="assistant-message" className="knowledge-question-label">
            Message
            <textarea
              id="assistant-message"
              className="knowledge-question"
              value={input}
              onChange={(event) => setInput(event.target.value)}
              placeholder="Ask about a ticket, stock, policy — or correct an escalation procedure."
              rows={3}
              maxLength={2000}
              disabled={isLoading}
            />
          </label>
          <div className="inventory-form-actions">
            <button type="submit" disabled={isLoading}>
              {isLoading ? "Thinking..." : "Send"}
            </button>
            <span className="knowledge-counter">{input.length} / 2000</span>
          </div>
        </form>
        <div className="knowledge-examples" aria-label="Example messages">
          {EXAMPLES.map((example) => (
            <button
              key={example}
              type="button"
              onClick={() => void send(example)}
              disabled={isLoading}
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

      <section
        className="inventory-card assistant-card"
        aria-busy={isLoading}
        aria-live="polite"
      >
        <header>
          <h2>Conversation</h2>
          <small>
            {conversationId ? `Session ${conversationId.slice(0, 8)}` : "New session"}
          </small>
        </header>

        {messages.length === 0 ? (
          <p className="knowledge-answer knowledge-answer-muted">
            Start a conversation. If the assistant learns something worth
            remembering, it will ask before saving it.
          </p>
        ) : (
          <ol className="assistant-transcript">
            {messages.map((message) => (
              <li
                key={message.id}
                className={
                  message.role === "user"
                    ? "assistant-message assistant-message-user"
                    : "assistant-message assistant-message-agent"
                }
              >
                <span className="assistant-role">
                  {message.role === "user" ? "You" : "Assistant"}
                </span>
                <p>{message.text}</p>

                {message.proposal ? (
                  <div className="assistant-proposal">
                    <p>
                      <strong>Remember this for next time?</strong>{" "}
                      {message.proposal.text}
                    </p>
                    <div className="assistant-actions">
                      <button
                        type="button"
                        onClick={() => void send(APPROVE_MESSAGE)}
                        disabled={isLoading}
                      >
                        Yes, remember
                      </button>
                      <button
                        type="button"
                        className="assistant-reject"
                        onClick={() => void send(REJECT_MESSAGE)}
                        disabled={isLoading}
                      >
                        No, discard
                      </button>
                    </div>
                  </div>
                ) : null}

                {message.decision ? (
                  <p className="assistant-decision">
                    Memory {message.decision.decision}
                    {message.decision.applied ? " and saved" : ""}.
                  </p>
                ) : null}
              </li>
            ))}
          </ol>
        )}

        {isLoading ? (
          <p className="knowledge-answer knowledge-answer-muted">
            The assistant is working...
          </p>
        ) : null}
      </section>
    </>
  );
}
