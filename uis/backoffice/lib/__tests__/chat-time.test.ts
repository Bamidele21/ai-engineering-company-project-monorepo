import { describe, expect, it } from "@jest/globals";

import { formatChatTime } from "../chat-time";

const NOW = new Date(2026, 11, 8, 16, 30).getTime();

describe("formatChatTime", () => {
  it("shows the time for today", () => {
    const createdAt = new Date(2026, 11, 8, 14, 2).getTime();
    const result = formatChatTime(createdAt, NOW);

    expect(result?.label).toBe("14:02");
    expect(result?.iso).toBe(new Date(createdAt).toISOString());
    expect(result?.full).toContain("2026");
  });

  it("shows the date for an older message", () => {
    const createdAt = new Date(2026, 11, 7, 23, 59).getTime();

    expect(formatChatTime(createdAt, NOW)?.label).toBe("Dec 7");
  });

  it("returns null for a missing or invalid timestamp", () => {
    expect(formatChatTime(null, NOW)).toBeNull();
    expect(formatChatTime(Number.NaN, NOW)).toBeNull();
  });
});
