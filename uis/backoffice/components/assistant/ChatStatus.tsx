"use client";

import {
  ACTIVITY_LABELS,
  type ChatActivity,
} from "@/lib/chat-status";

const TONES: Partial<Record<ChatActivity, "busy" | "warn" | "danger">> = {
  connecting: "busy",
  thinking: "busy",
  reconnecting: "warn",
  offline: "warn",
  unauthorized: "danger",
};

/**
 * The one polite live region for the chat. It names what the assistant is
 * doing while there is no text yet; once text is visible the answer itself
 * shows the work, so "responding" renders nothing.
 */
export function ChatStatus({ activity }: { activity: ChatActivity | null }) {
  if (!activity || activity === "responding") {
    return null;
  }

  return (
    <output
      className="assistant-live-status"
      data-tone={TONES[activity] ?? "busy"}
      aria-live="polite"
    >
      <span className="assistant-live-dot" aria-hidden="true" />
      <span className="assistant-live-label">{ACTIVITY_LABELS[activity]}</span>
    </output>
  );
}
