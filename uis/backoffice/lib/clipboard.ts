export interface ClipboardLike {
  writeText(text: string): Promise<void>;
}

/**
 * Copy text, returning whether it worked. A missing or refused clipboard is
 * an expected outcome (permissions, insecure context), never an exception.
 */
export async function copyText(
  text: string,
  clipboard?: ClipboardLike | null,
): Promise<boolean> {
  const target =
    clipboard ??
    (typeof navigator !== "undefined" ? navigator.clipboard : undefined);
  if (!target || typeof target.writeText !== "function") {
    return false;
  }
  try {
    await target.writeText(text);
    return true;
  } catch {
    return false;
  }
}
