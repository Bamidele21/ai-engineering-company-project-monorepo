/* eslint-disable react-hooks/immutability */
import type { ReactNode } from "react";

type MockContext = {
  isAtBottom: boolean;
  scrollToBottom: (...args: unknown[]) => Promise<boolean>;
  stopScroll: () => void;
  contentRef: { current: null };
  scrollRef: { current: null };
  escapedFromLock: boolean;
  state: Record<string, unknown>;
  targetScrollTop: null;
};

const context: MockContext = {
  get isAtBottom() {
    return stickToBottomMock.isAtBottom;
  },
  scrollToBottom: (...args: unknown[]) => {
    stickToBottomMock.scrollCalls.push(args);
    return Promise.resolve(true);
  },
  stopScroll: () => {},
  contentRef: { current: null },
  scrollRef: { current: null },
  escapedFromLock: false,
  state: {},
  targetScrollTop: null,
};

export const stickToBottomMock: {
  isAtBottom: boolean;
  scrollCalls: unknown[][];
} = {
  isAtBottom: true,
  scrollCalls: [],
};

type Children = ReactNode | ((value: MockContext) => ReactNode);

type StickProps = {
  children?: Children;
  contextRef?: { current: unknown } | ((value: unknown) => void);
  className?: string;
  scrollClassName?: string;
  [key: string]: unknown;
};

function StickToBottomRoot({
  children,
  contextRef,
  initial: _initial,
  resize: _resize,
  ...props
}: StickProps) {
  void _initial;
  void _resize;
  if (typeof contextRef === "function") {
    contextRef(context);
  } else if (contextRef) {
    contextRef.current = context;
  }
  return (
    <div {...props}>
      {typeof children === "function" ? children(context) : children}
    </div>
  );
}

function Content({
  children,
  className,
  scrollClassName,
  ...props
}: StickProps) {
  return (
    <div className={scrollClassName} {...props}>
      <div className={className}>
        {typeof children === "function" ? children(context) : children}
      </div>
    </div>
  );
}

export const StickToBottom = Object.assign(StickToBottomRoot, { Content });

export function useStickToBottomContext(): MockContext {
  return context;
}
