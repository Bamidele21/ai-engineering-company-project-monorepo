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
    >
      <section className="inventory-hero">
        <div>
          <p>08 / Support assistant</p>
          <h2>Remember what matters, forget what doesn&apos;t.</h2>
          <span>
            Ask about tickets, stock, or Nexova policy. When a correction or a
            recurring client preference is worth keeping, the assistant proposes
            it and waits for your explicit approval before saving it.
          </span>
        </div>
        <b>
          NEX
          <br />
          AIDE
        </b>
      </section>

      <AssistantChat />
    </BackofficeShell>
  );
}
