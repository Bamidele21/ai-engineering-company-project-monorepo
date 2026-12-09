export type ChatConnectionStatus =
  | "connecting"
  | "live"
  | "reconnecting"
  | "offline"
  | "unauthorized";

export type ChatActivity =
  | "connecting"
  | "reconnecting"
  | "offline"
  | "unauthorized"
  | "thinking"
  | "responding";

export const CONNECTION_LABELS: Record<ChatConnectionStatus, string> = {
  connecting: "Connecting",
  live: "Live",
  reconnecting: "Reconnecting",
  offline: "Offline",
  unauthorized: "Sign in required",
};

export const ACTIVITY_LABELS: Record<ChatActivity, string> = {
  connecting: "Connecting to the support desk…",
  reconnecting: "Reconnecting — your draft is kept.",
  offline: "Offline — retrying…",
  unauthorized: "Sign in required.",
  thinking: "Thinking…",
  responding: "Writing the answer…",
};

/**
 * One calm activity for the status line. Connection trouble always wins over
 * generation state; once text is on screen the answer itself shows the work,
 * so `responding` is rendered as nothing (the caller keeps the bar pill).
 */
export function deriveChatActivity({
  status,
  isStreaming,
  answerHasText,
}: {
  status: ChatConnectionStatus;
  isStreaming: boolean;
  answerHasText: boolean;
}): ChatActivity | null {
  if (status === "reconnecting") {
    return "reconnecting";
  }
  if (status === "connecting") {
    return "connecting";
  }
  if (status === "offline") {
    return "offline";
  }
  if (status === "unauthorized") {
    return "unauthorized";
  }
  if (isStreaming) {
    return answerHasText ? "responding" : "thinking";
  }
  return null;
}

export function connectionLabel(status: ChatConnectionStatus): string {
  return CONNECTION_LABELS[status];
}
