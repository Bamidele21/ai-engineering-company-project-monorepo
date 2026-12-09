import { describe, expect, it } from "@jest/globals";

import { advanceReveal, smoothTextEnd } from "../smooth-text";

describe("advanceReveal", () => {
  it("releases a burst fast and eases as the buffer drains", () => {
    const first = advanceReveal({
      shown: 0,
      target: 60,
      streaming: true,
      seconds: 0.1,
      carry: 0,
    });
    expect(first.shown).toBe(10);

    const later = advanceReveal({
      shown: 40,
      target: 60,
      streaming: true,
      seconds: 0.1,
      carry: 0,
    });
    expect(later.shown).toBe(43);
  });

  it("never drops below the minimum rate", () => {
    const step = advanceReveal({
      shown: 0,
      target: 10,
      streaming: true,
      seconds: 0.1,
      carry: 0,
    });
    expect(step.shown).toBe(3);
  });

  it("caps a long frame and carries the fraction", () => {
    const capped = advanceReveal({
      shown: 0,
      target: 100,
      streaming: true,
      seconds: 10,
      carry: 0,
    });
    expect(capped.shown).toBe(16);

    const fraction = advanceReveal({
      shown: 0,
      target: 1,
      streaming: true,
      seconds: 0.01,
      carry: 0,
    });
    expect(fraction.shown).toBe(0);
    expect(fraction.carry).toBeGreaterThan(0);
  });

  it("flushes a finished stream within the finish window", () => {
    const step = advanceReveal({
      shown: 40,
      target: 80,
      streaming: false,
      seconds: 0.1,
      carry: 0,
    });
    expect(step.shown).toBe(50);
  });

  it("shows everything at once under reduced motion", () => {
    expect(
      advanceReveal({
        shown: 0,
        target: 500,
        streaming: true,
        seconds: 0.016,
        carry: 0,
        reducedMotion: true,
      }),
    ).toEqual({ shown: 500, carry: 0 });
  });
});

describe("smoothTextEnd", () => {
  it("never splits a surrogate pair", () => {
    const text = "😀x";
    expect(smoothTextEnd(text, 0)).toBe(0);
    expect(smoothTextEnd(text, 1)).toBe(2);
    expect(smoothTextEnd(text, 2)).toBe(2);
    expect(smoothTextEnd(text, 3)).toBe(3);
  });

  it("bounds the end to the text", () => {
    expect(smoothTextEnd("abc", -1)).toBe(0);
    expect(smoothTextEnd("abc", 99)).toBe(3);
  });
});
