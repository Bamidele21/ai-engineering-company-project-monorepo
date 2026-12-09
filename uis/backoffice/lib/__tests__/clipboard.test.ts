import { describe, expect, it, jest } from "@jest/globals";

import { copyText } from "../clipboard";

describe("copyText", () => {
  it("writes the text and resolves true", async () => {
    const writeText = jest.fn(async () => {});
    await expect(copyText("hello", { writeText })).resolves.toBe(true);
    expect(writeText).toHaveBeenCalledWith("hello");
  });

  it("returns false when the clipboard is missing", async () => {
    await expect(copyText("hello", null)).resolves.toBe(false);
  });

  it("returns false instead of throwing when the write is refused", async () => {
    const writeText = jest.fn(async () => {
      throw new Error("denied");
    });
    await expect(copyText("hello", { writeText })).resolves.toBe(false);
  });
});
