export interface ComposerKeyEvent {
  key: string;
  shiftKey?: boolean;
  ctrlKey?: boolean;
  metaKey?: boolean;
  altKey?: boolean;
  isComposing?: boolean;
  keyCode?: number;
  nativeEvent?: { isComposing?: boolean };
}

/**
 * Enter sends; Shift+Enter starts a new line. An input method's composition
 * Enter (`isComposing` or keyCode 229) must never send, and Ctrl/Meta/Alt+Enter
 * keep their browser meaning.
 */
export function isComposerSendKey(event: ComposerKeyEvent): boolean {
  if (event.key !== "Enter") {
    return false;
  }
  if (event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) {
    return false;
  }
  if (
    event.isComposing ||
    event.nativeEvent?.isComposing ||
    event.keyCode === 229
  ) {
    return false;
  }
  return true;
}

export function canSubmitChat(
  value: string,
  ready: boolean,
  maxLength = 2000,
): boolean {
  const length = value.trim().length;
  return ready && length > 0 && length <= maxLength;
}

export function isCounterVisible(
  value: string,
  focused: boolean,
  threshold = 1600,
): boolean {
  return focused || value.length >= threshold;
}
