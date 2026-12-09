/* eslint-disable react-hooks/immutability */
import type { ReactNode } from "react";

type StreamdownMockProps = {
  children?: ReactNode;
  [key: string]: unknown;
};

export const streamdownMock: { lastProps: StreamdownMockProps | null } = {
  lastProps: null,
};

/**
 * Small stand-in for Streamdown in jsdom tests. The real package's unified
 * stack is ESM-only; the wrapper's hardened configuration is asserted through
 * the recorded props, while the real renderer is verified in the browser.
 */
export function Streamdown(props: StreamdownMockProps) {
  streamdownMock.lastProps = props;
  return <div data-testid="streamdown">{props.children}</div>;
}

export const defaultRehypePlugins = {
  raw: () => undefined,
  sanitize: () => undefined,
  harden: [() => undefined, {}],
};
