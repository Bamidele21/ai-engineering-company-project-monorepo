"use client";

import { useEffect, useRef, useState } from "react";

import {
  SMOOTH_TEXT_SETTLE_MS,
  advanceReveal,
  smoothTextEnd,
} from "@/lib/smooth-text";

import { usePrefersReducedMotion } from "./usePrefersReducedMotion";

export interface SmoothText {
  /** The portion to render (a prefix of the answer so far). */
  text: string;
  /** Still streaming, still catching up, or the last characters are fading. */
  revealing: boolean;
  reducedMotion: boolean;
}

/**
 * Reveal a streaming answer at a steady, adaptive pace. A finished answer
 * mounts at once; a replaced answer continues from its new end.
 */
export function useSmoothText(text: string, streaming: boolean): SmoothText {
  const reducedMotion = usePrefersReducedMotion();
  const [shownLength, setShownLength] = useState(() =>
    streaming ? 0 : text.length,
  );
  const [settledLength, setSettledLength] = useState(() =>
    streaming ? -1 : text.length,
  );

  const shownRef = useRef(shownLength);
  const carryRef = useRef(0);
  const target = text.length;
  const shown = reducedMotion ? target : Math.min(shownLength, target);

  useEffect(() => {
    shownRef.current = Math.min(shownRef.current, target);

    if (reducedMotion) {
      shownRef.current = target;
      carryRef.current = 0;
      return;
    }
    if (shownRef.current >= target) {
      return;
    }

    let frame = 0;
    let last = performance.now();

    const tick = (now: number) => {
      const seconds = (now - last) / 1000;
      last = now;
      const step = advanceReveal({
        shown: shownRef.current,
        target,
        streaming,
        seconds,
        carry: carryRef.current,
      });
      carryRef.current = step.carry;
      if (step.shown !== shownRef.current) {
        shownRef.current = step.shown;
        setShownLength(step.shown);
      }
      if (shownRef.current < target) {
        frame = requestAnimationFrame(tick);
      }
    };

    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [reducedMotion, streaming, target]);

  const end = smoothTextEnd(text, shown);
  const caughtUp = end >= target;

  useEffect(() => {
    if (reducedMotion || streaming || !caughtUp || settledLength === target) {
      return;
    }
    const timer = setTimeout(() => {
      setSettledLength(target);
    }, SMOOTH_TEXT_SETTLE_MS);
    return () => clearTimeout(timer);
  }, [caughtUp, reducedMotion, settledLength, streaming, target]);

  const effectiveSettled = reducedMotion ? target : settledLength;
  const revealing =
    !reducedMotion &&
    (streaming || !caughtUp || effectiveSettled !== target);

  return {
    text: text.slice(0, end),
    revealing,
    reducedMotion,
  };
}
