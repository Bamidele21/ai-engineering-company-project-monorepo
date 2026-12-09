import { beforeEach, describe, expect, it, jest } from "@jest/globals";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { ChatMessageState } from "@/lib/chat";
import { stickToBottomMock } from "@/test/mocks/use-stick-to-bottom";

import { ChatTranscript } from "../ChatTranscript";

function message(
  overrides: Partial<ChatMessageState> = {},
): ChatMessageState {
  return {
    id: "msg_1",
    role: "assistant",
    text: "Payroll resolves in 24 hours.",
    status: "completed",
    sequence: 0,
    createdAt: new Date(2026, 11, 8, 14, 2).getTime(),
    ...overrides,
  };
}

function renderTranscript(
  overrides: Partial<Parameters<typeof ChatTranscript>[0]> = {},
) {
  const props: Parameters<typeof ChatTranscript>[0] = {
    messages: [],
    status: "live",
    isStreaming: false,
    error: "",
    onProposalReply: jest.fn(),
    onRetry: jest.fn(),
    onDismissError: jest.fn(),
    onPickSuggestion: jest.fn(),
    ...overrides,
  };
  return { ...render(<ChatTranscript {...props} />), props };
}

beforeEach(() => {
  stickToBottomMock.isAtBottom = false;
  stickToBottomMock.scrollCalls.length = 0;
});

describe("ChatTranscript", () => {
  it("is a log with an empty-state invitation", () => {
    renderTranscript();

    const log = screen.getByRole("log", { name: "Conversation" });
    expect(log).toHaveAttribute("aria-live", "off");
    expect(
      screen.getByRole("heading", { name: "Ask the support desk." }),
    ).toBeInTheDocument();
  });

  it("fills the composer from a suggestion without sending", async () => {
    const user = userEvent.setup();
    const { props } = renderTranscript();

    await user.click(
      screen.getByRole("button", { name: /payroll timing/i }),
    );

    expect(props.onPickSuggestion).toHaveBeenCalledWith(
      "How long does payroll resolution take for retail clients now?",
    );
  });

  it("shows thinking instead of an empty answer article", () => {
    renderTranscript({
      messages: [
        message({ id: "user_1", role: "user", text: "How long?" }),
        message({ id: "msg_a", status: "streaming", text: "" }),
      ],
      isStreaming: true,
    });

    expect(screen.getByRole("status")).toHaveTextContent("Thinking…");
    expect(screen.getAllByRole("article")).toHaveLength(1);
  });

  it("shows and dismisses a transcript-level error", async () => {
    const user = userEvent.setup();
    const onDismissError = jest.fn();
    renderTranscript({ error: "Connection lost.", onDismissError });

    expect(screen.getByRole("alert")).toHaveTextContent("Connection lost.");
    await user.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(onDismissError).toHaveBeenCalled();
  });

  it("offers a way back when the reader has scrolled away", async () => {
    const user = userEvent.setup();
    const { rerender } = renderTranscript();
    const latest = screen.getByRole("button", { name: "Latest message" });

    expect(latest).not.toHaveAttribute("data-hidden");
    stickToBottomMock.scrollCalls.length = 0;
    await user.click(latest);
    expect(stickToBottomMock.scrollCalls).toHaveLength(1);

    stickToBottomMock.isAtBottom = true;
    rerender(
      <ChatTranscript
        messages={[]}
        status="live"
        isStreaming={false}
        error=""
        onProposalReply={jest.fn()}
        onRetry={jest.fn()}
        onDismissError={jest.fn()}
        onPickSuggestion={jest.fn()}
      />,
    );
    expect(latest).toHaveAttribute("data-hidden");
  });
});
