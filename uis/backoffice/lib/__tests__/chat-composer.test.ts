import { describe, expect, it } from "@jest/globals";

import {
  canSubmitChat,
  isComposerSendKey,
  isCounterVisible,
} from "../chat-composer";

describe("isComposerSendKey", () => {
  it("sends on a plain Enter", () => {
    expect(isComposerSendKey({ key: "Enter" })).toBe(true);
  });

  it("does not send for Shift, Ctrl, Meta, Alt, or IME composition", () => {
    expect(isComposerSendKey({ key: "Enter", shiftKey: true })).toBe(false);
    expect(isComposerSendKey({ key: "Enter", ctrlKey: true })).toBe(false);
    expect(isComposerSendKey({ key: "Enter", metaKey: true })).toBe(false);
    expect(isComposerSendKey({ key: "Enter", altKey: true })).toBe(false);
    expect(isComposerSendKey({ key: "Enter", isComposing: true })).toBe(false);
    expect(
      isComposerSendKey({
        key: "Enter",
        nativeEvent: { isComposing: true },
      }),
    ).toBe(false);
    expect(isComposerSendKey({ key: "Enter", keyCode: 229 })).toBe(false);
    expect(isComposerSendKey({ key: "a" })).toBe(false);
  });
});

describe("canSubmitChat", () => {
  it("requires a ready session and non-blank text", () => {
    expect(canSubmitChat("hello", true)).toBe(true);
    expect(canSubmitChat("   ", true)).toBe(false);
    expect(canSubmitChat("", true)).toBe(false);
    expect(canSubmitChat("hello", false)).toBe(false);
  });

  it("rejects text beyond the message limit", () => {
    expect(canSubmitChat("a".repeat(2001), true)).toBe(false);
  });
});

describe("isCounterVisible", () => {
  it("shows while focused or near the limit", () => {
    expect(isCounterVisible("hello", true)).toBe(true);
    expect(isCounterVisible("a".repeat(1600), false)).toBe(true);
    expect(isCounterVisible("hello", false)).toBe(false);
  });
});
