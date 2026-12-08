"use client";

import { useEffect, useRef, useState } from "react";
import { authorizedFetch } from "@/lib/auth/client";
import {
  connectWithReconnect,
  type RealtimeStatus,
  type SseFrame,
} from "@/lib/realtime";

interface UseRealtimeEventsOptions {
  url: string;
  onFrame: (frame: SseFrame) => void;
  onStatusChange?: (status: RealtimeStatus) => void;
  enabled?: boolean;
}

/**
 * Owns one authenticated SSE connection for the lifetime of the component.
 * Callbacks are held in refs so a changing handler does not reconnect.
 */
export function useRealtimeEvents({
  url,
  onFrame,
  onStatusChange,
  enabled = true,
}: UseRealtimeEventsOptions): RealtimeStatus {
  const [status, setStatus] = useState<RealtimeStatus>("connecting");
  const onFrameRef = useRef(onFrame);
  const onStatusChangeRef = useRef(onStatusChange);

  useEffect(() => {
    onFrameRef.current = onFrame;
    onStatusChangeRef.current = onStatusChange;
  }, [onFrame, onStatusChange]);

  useEffect(() => {
    if (!enabled) {
      return;
    }

    const controller = new AbortController();
    void connectWithReconnect({
      url,
      fetcher: authorizedFetch,
      signal: controller.signal,
      onFrame: (frame) => onFrameRef.current(frame),
      onStatus: (next) => {
        setStatus(next);
        onStatusChangeRef.current?.(next);
      },
    });

    return () => controller.abort();
  }, [url, enabled]);

  return enabled ? status : "stopped";
}
