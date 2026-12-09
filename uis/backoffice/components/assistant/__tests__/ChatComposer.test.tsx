import { describe, expect, it, jest } from "@jest/globals";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef, useState } from "react";

import { ChatComposer } from "../ChatComposer";

function Harness({
  onSend,
  ready = true,
  isStreaming = false,
}: {
  onSend: (text: string) => boolean;
  ready?: boolean;
  isStreaming?: boolean;
}) {
  const [value, setValue] = useState("");
  const [error, setError] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const handleSend = (text: string) => {
    const ok = onSend(text);
    if (ok) {
      setValue("");
      setError("");
    } else {
      setError("Your draft is kept.");
    }
    return ok;
  };

  return (
    <ChatComposer
      value={value}
      onChange={setValue}
      onSend={handleSend}
      ready={ready}
      isStreaming={isStreaming}
      textareaRef={textareaRef}
      inputId="assistant-message"
      error={error}
    />
  );
}

describe("ChatComposer", () => {
  it("sends on Enter and clears the accepted draft", async () => {
    const user = userEvent.setup();
    const onSend = jest.fn(() => true);
    render(<Harness onSend={onSend} />);
    const input = screen.getByLabelText("Message");

    await user.type(input, "hello{Enter}");

    expect(onSend).toHaveBeenCalledWith("hello");
    expect(input).toHaveValue("");
  });

  it("adds a line for Shift+Enter without sending", async () => {
    const user = userEvent.setup();
    const onSend = jest.fn(() => true);
    render(<Harness onSend={onSend} />);
    const input = screen.getByLabelText("Message");

    await user.type(input, "hello{Shift>}{Enter}{/Shift}");

    expect(onSend).not.toHaveBeenCalled();
    expect(input).toHaveValue("hello\n");
  });

  it("ignores an input-method Enter", () => {
    const onSend = jest.fn(() => true);
    render(<Harness onSend={onSend} />);
    const input = screen.getByLabelText("Message");

    fireEvent.change(input, { target: { value: "hello" } });
    fireEvent.keyDown(input, { key: "Enter", keyCode: 229 });

    expect(onSend).not.toHaveBeenCalled();
  });

  it("keeps the draft and shows an alert when the send is refused", async () => {
    const user = userEvent.setup();
    const onSend = jest.fn(() => false);
    render(<Harness onSend={onSend} />);
    const input = screen.getByLabelText("Message");

    await user.type(input, "hello{Enter}");

    expect(input).toHaveValue("hello");
    expect(screen.getByRole("alert")).toHaveTextContent("Your draft is kept.");
  });

  it("stays editable while reconnecting but blocks the send", async () => {
    const user = userEvent.setup();
    render(<Harness onSend={() => true} ready={false} />);
    const input = screen.getByLabelText("Message");

    expect(screen.getByRole("button", { name: /send/i })).toBeDisabled();
    await user.type(input, "draft");
    expect(input).toHaveValue("draft");
    expect(
      screen.getByText(/waiting for the session to reconnect/i),
    ).toBeInTheDocument();
  });

  it("labels the send action as an interrupt while streaming", () => {
    render(<Harness onSend={() => true} isStreaming />);

    expect(
      screen.getByRole("button", { name: /send & interrupt/i }),
    ).toBeInTheDocument();
  });

  it("disables an empty or whitespace-only send", () => {
    render(<Harness onSend={() => true} />);
    const button = screen.getByRole("button", { name: /send/i });

    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Message"), {
      target: { value: "   " },
    });
    expect(button).toBeDisabled();
  });
});
