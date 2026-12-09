"use client";

import { BackofficeShell } from "@/components/backoffice/BackofficeShell";
import { AssistantChat } from "@/components/assistant/AssistantChat";

export default function SupportAssistantPage() {
  return (
    <BackofficeShell
      eyebrow="Customer support operations / Nexova"
      title="Support assistant"
      initials="SA"
      connectedLabel="Agent memory · MCP tools · RAG"
      pageClassName="assistant-page"
    >
      <AssistantChat />
    </BackofficeShell>
  );
}
