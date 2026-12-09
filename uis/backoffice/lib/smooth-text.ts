// Pacing for the streamed answer. Tokens arrive in bursts; releasing them
// through this buffer makes the text flow at a steady, adaptive rate.
export const SMOOTH_TEXT_LAG_SECONDS = 0.6;
export const SMOOTH_TEXT_MIN_CHARS_PER_SECOND = 30;
export const SMOOTH_TEXT_FINISH_SECONDS = 0.4;
export const SMOOTH_TEXT_MAX_FRAME_SECONDS = 0.1;
export const SMOOTH_TEXT_SETTLE_MS = 600;

export interface RevealStep {
  shown: number;
  carry: number;
}

/**
 * Advance the revealed length by one animation frame. The rate is what is
 * waiting divided by the target lag, so a burst flows out fast and eases as
 * the buffer drains; a finished stream flushes within the finish window.
 * `seconds` is clamped so a background tab cannot dump the whole answer in
 * one frame.
 */
export function advanceReveal({
  shown,
  target,
  streaming,
  seconds,
  carry,
  reducedMotion = false,
}: {
  shown: number;
  target: number;
  streaming: boolean;
  seconds: number;
  carry: number;
  reducedMotion?: boolean;
}): RevealStep {
  const safeTarget = Math.max(0, target);
  const safeShown = Math.min(Math.max(0, shown), safeTarget);
  if (reducedMotion || safeShown >= safeTarget) {
    return { shown: safeTarget, carry: 0 };
  }

  const waiting = safeTarget - safeShown;
  const frameSeconds = Math.min(
    Math.max(seconds, 0),
    SMOOTH_TEXT_MAX_FRAME_SECONDS,
  );
  const rate = Math.max(
    SMOOTH_TEXT_MIN_CHARS_PER_SECOND,
    waiting /
      (streaming ? SMOOTH_TEXT_LAG_SECONDS : SMOOTH_TEXT_FINISH_SECONDS),
  );
  const nextCarry = Math.max(0, carry) + rate * frameSeconds;
  const step = Math.floor(nextCarry);
  return {
    shown: Math.min(safeTarget, safeShown + step),
    carry: nextCarry - step,
  };
}

/**
 * Never cut a surrogate pair in half: if the next character starts at the
 * second unit of a code point above U+FFFF, move the end one unit forward.
 */
export function smoothTextEnd(text: string, end: number): number {
  const bounded = Math.min(Math.max(0, end), text.length);
  if (bounded > 0 && bounded < text.length) {
    const code = text.codePointAt(bounded - 1);
    if (code !== undefined && code > 0xffff) {
      return bounded + 1;
    }
  }
  return bounded;
}

