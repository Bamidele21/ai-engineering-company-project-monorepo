import { parseApiError } from "./api/errors";
import { authorizedFetch } from "./auth/client";
import { INVENTORY_API_URL } from "./inventory";

export interface MemoryProposal {
  proposal_id?: string;
  kind: string;
  business_line: string;
  text: string;
}

export interface MemoryDecision {
  proposal_id: string;
  decision: string;
  applied?: boolean;
  reason?: string;
}

export interface AssistantReply {
  answer: string;
  run_id: string;
  conversation_id: string;
  memory_proposal: MemoryProposal | null;
  memory_decision: MemoryDecision | null;
}

export const ASSISTANT_CONVERSATION_KEY = "nexova.assistant.conversation_id";
export const APPROVE_MESSAGE = "Yes, remember that.";
export const REJECT_MESSAGE = "No, don't remember that.";

export function assistantQueryUrl(): string {
  return `${INVENTORY_API_URL}/agent/query`;
}

function isMemoryProposal(value: unknown): value is MemoryProposal {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate.kind === "string" &&
    typeof candidate.business_line === "string" &&
    typeof candidate.text === "string"
  );
}

function isMemoryDecision(value: unknown): value is MemoryDecision {
  if (!value || typeof value !== "object") {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate.proposal_id === "string" &&
    typeof candidate.decision === "string"
  );
}

/**
 * Validate the support-assistant reply. The conversation id is required so the
 * caller can keep a multi-turn memory proposal flow in the same conversation.
 */
export function parseAssistantReply(payload: unknown): AssistantReply {
  if (!payload || typeof payload !== "object") {
    throw new Error("The support assistant returned an empty response.");
  }

  const data = payload as Record<string, unknown>;
  const answer = typeof data.answer === "string" ? data.answer.trim() : "";
  if (!answer) {
    throw new Error("The support assistant returned an empty answer.");
  }

  const conversationId =
    typeof data.conversation_id === "string" ? data.conversation_id.trim() : "";
  if (!conversationId) {
    throw new Error("The support assistant did not return a conversation id.");
  }

  return {
    answer,
    run_id: typeof data.run_id === "string" ? data.run_id : "",
    conversation_id: conversationId,
    memory_proposal: isMemoryProposal(data.memory_proposal)
      ? data.memory_proposal
      : null,
    memory_decision: isMemoryDecision(data.memory_decision)
      ? data.memory_decision
      : null,
  };
}

export async function sendAssistantMessage(
  question: string,
  conversationId?: string | null,
): Promise<AssistantReply> {
  const trimmed = question.trim();
  if (!trimmed) {
    throw new Error("Please enter a message for the support assistant.");
  }

  const body: { question: string; conversation_id?: string } = {
    question: trimmed,
  };
  const conversation = (conversationId ?? "").trim();
  if (conversation) {
    body.conversation_id = conversation;
  }

  const response = await authorizedFetch(assistantQueryUrl(), {
    method: "POST",
    body: JSON.stringify(body),
  });
  const payload = await response.json().catch(() => null);

  if (!response.ok) {
    throw new Error(
      parseApiError(payload, "Unable to reach the support assistant."),
    );
  }

  return parseAssistantReply(payload);
}
