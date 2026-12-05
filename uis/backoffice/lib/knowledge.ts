import { parseApiError } from "./api/errors";
import { authorizedFetch } from "./auth/client";
import { INVENTORY_API_URL } from "./inventory";

export interface KnowledgeQueryResponse {
  answer: string;
}

export function knowledgeQueryUrl(): string {
  return `${INVENTORY_API_URL}/knowledge/query`;
}

/**
 * Ask the Nexova knowledge base a question and return the generated answer.
 *
 * The backend returns only `{ answer }`; this client validates that shape and
 * never surfaces retrieval chunks or similarity scores.
 */
export async function askKnowledgeBase(question: string): Promise<string> {
  const trimmed = question.trim();
  if (!trimmed) {
    throw new Error("Please enter a question.");
  }

  const response = await authorizedFetch(knowledgeQueryUrl(), {
    method: "POST",
    body: JSON.stringify({ question: trimmed }),
  });
  const payload = await response.json().catch(() => null);

  if (!response.ok) {
    throw new Error(
      parseApiError(payload, "Unable to reach the knowledge base.")
    );
  }

  const data = payload as Partial<KnowledgeQueryResponse> | null;
  if (!data || typeof data.answer !== "string" || !data.answer.trim()) {
    throw new Error("The knowledge base returned an empty answer.");
  }

  return data.answer.trim();
}
