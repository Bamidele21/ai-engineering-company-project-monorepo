import { beforeEach, describe, expect, it, jest } from "@jest/globals";
import {
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import {
  APPROVE_MESSAGE,
  REJECT_MESSAGE,
} from "@/lib/assistant";
import type { ChatMessageState } from "@/lib/chat";

import { ChatMessage } from "../ChatMessage";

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

const noop = () => {};

function renderMessage(
  overrides: Partial<ChatMessageState> = {},
  props: {
    ready?: boolean;
    retryText?: string | null;
    onProposalReply?: (text: string) => void;
    onRetry?: (text: string) => void;
  } = {},
) {
  return render(
    <ChatMessage
      message={message(overrides)}
      ready={props.ready ?? true}
      retryText={props.retryText ?? null}
      onProposalReply={props.onProposalReply ?? noop}
      onRetry={props.onRetry ?? noop}
    />,
  );
}

beforeEach(() => {
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: jest.fn(async () => {}) },
  });
});

describe("ChatMessage", () => {
  it("renders a user message with its time", () => {
    renderMessage({ role: "user", text: "Hello there" });

    expect(
      screen.getByRole("article", { name: "Your message" }),
    ).toHaveTextContent("Hello there");
    expect(screen.getByText("You")).toBeInTheDocument();
    expect(screen.getByText("14:02")).toBeInTheDocument();
  });

  it("renders an assistant answer through the markdown wrapper", () => {
    renderMessage();

    expect(
      screen.getByRole("article", { name: "Assistant answer" }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("streamdown")).toHaveTextContent(
      "Payroll resolves in 24 hours.",
    );
  });

  it("copies the raw text and confirms it", async () => {
    renderMessage();
    const copy = screen.getByRole("button", { name: "Copy message" });

    fireEvent.click(copy);

    expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
      "Payroll resolves in 24 hours.",
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Copied" }),
      ).toBeInTheDocument(),
    );
  });

  it("announces a failed answer and resends the preceding question", async () => {
    const user = userEvent.setup();
    const onRetry = jest.fn();
    renderMessage(
      { status: "failed", error: "The assistant is unavailable." },
      { retryText: "How long does payroll take?", onRetry },
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "The assistant is unavailable.",
    );
    await user.click(screen.getByRole("button", { name: /resend/i }));
    expect(onRetry).toHaveBeenCalledWith("How long does payroll take?");
  });

  it("labels interrupted answers as stopped", () => {
    renderMessage({ status: "interrupted" });

    expect(screen.getByText("Stopped")).toBeInTheDocument();
  });

  it("asks for a memory decision and sends the canned reply", async () => {
    const user = userEvent.setup();
    const onProposalReply = jest.fn();
    renderMessage(
      {
        proposal: {
          proposal_id: "p1",
          kind: "correction",
          business_line: "support",
          text: "Payroll resolves in 24 hours.",
        },
      },
      { onProposalReply },
    );

    expect(screen.getByText(/remember this for next time/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Remember" }));
    expect(onProposalReply).toHaveBeenCalledWith(APPROVE_MESSAGE);

    await user.click(screen.getByRole("button", { name: "Discard" }));
    expect(onProposalReply).toHaveBeenCalledWith(REJECT_MESSAGE);
  });

  it("replaces the decision buttons with the outcome", () => {
    renderMessage({
      proposal: {
        proposal_id: "p1",
        kind: "correction",
        business_line: "support",
        text: "Payroll resolves in 24 hours.",
      },
      decision: {
        proposal_id: "p1",
        decision: "approved",
        applied: true,
      },
    });

    expect(
      screen.queryByRole("button", { name: "Remember" }),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/Memory approved and saved/)).toBeInTheDocument();
  });
});
