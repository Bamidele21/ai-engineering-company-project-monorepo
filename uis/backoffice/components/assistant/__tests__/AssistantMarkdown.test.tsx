import { beforeEach, describe, expect, it, jest } from "@jest/globals";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { streamdownMock } from "@/test/mocks/streamdown";

import { AssistantMarkdown, LinkConfirm } from "../AssistantMarkdown";

beforeEach(() => {
  streamdownMock.lastProps = null;
});

describe("AssistantMarkdown", () => {
  it("renders finished answers statically with hardened props", () => {
    render(
      <AssistantMarkdown
        text="**Payroll** resolves in 24 hours."
        streaming={false}
      />,
    );

    expect(screen.getByTestId("streamdown")).toHaveTextContent(
      "**Payroll** resolves in 24 hours.",
    );
    const props = streamdownMock.lastProps;
    expect(props?.mode).toBe("static");
    expect(props?.isAnimating).toBe(false);
    expect(props?.className).toBe("assistant-markdown");

    const plugins = props?.rehypePlugins as unknown[];
    const harden = plugins[2] as [unknown, Record<string, unknown>];
    expect(harden[1]).toMatchObject({
      allowDataImages: false,
      allowedImagePrefixes: [],
      linkBlockPolicy: "text-only",
      imageBlockPolicy: "text-only",
    });
    expect(props?.linkSafety).toMatchObject({ enabled: true });
    // Streamdown's own link component owns the confirmation; overriding it
    // would bypass linkSafety.
    expect(props?.components).toBeUndefined();
  });

  it("asks Streamdown to animate while an answer streams", () => {
    render(<AssistantMarkdown text="Payroll" streaming />);

    expect(streamdownMock.lastProps?.mode).toBe("streaming");
    expect(streamdownMock.lastProps?.isAnimating).toBe(true);
  });
});

describe("LinkConfirm", () => {
  it("shows the full address before opening", async () => {
    const user = userEvent.setup();
    const onClose = jest.fn();
    const onConfirm = jest.fn();
    render(
      <LinkConfirm
        isOpen
        onClose={onClose}
        onConfirm={onConfirm}
        url="https://nexova.example/policy?section=payroll"
      />,
    );

    expect(screen.getByRole("dialog")).toHaveTextContent(
      "https://nexova.example/policy?section=payroll",
    );
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onClose).toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Open link" }));
    expect(onConfirm).toHaveBeenCalled();
  });

  it("closes on Escape", () => {
    const onClose = jest.fn();
    render(
      <LinkConfirm
        isOpen
        onClose={onClose}
        onConfirm={jest.fn()}
        url="https://nexova.example"
      />,
    );

    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(onClose).toHaveBeenCalled();
  });

  it("renders nothing while closed", () => {
    render(
      <LinkConfirm
        isOpen={false}
        onClose={jest.fn()}
        onConfirm={jest.fn()}
        url="https://nexova.example"
      />,
    );

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("blocks an unsafe scheme instead of offering to open it", () => {
    render(
      <LinkConfirm
        isOpen
        onClose={jest.fn()}
        onConfirm={jest.fn()}
        url="javascript:alert(1)"
      />,
    );

    expect(
      screen.queryByRole("button", { name: "Open link" }),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/blocked for safety/i)).toBeInTheDocument();
  });
});
