/**
 * True only for an absolute http(s) address. Relative links, anchors,
 * `mailto:`/`tel:` links, and blocked schemes (`javascript:`, `data:`,
 * `file:`, `vbscript:`) return false so the markdown renderer never treats
 * them as an outside site requiring confirmation.
 */
export function isExternalHttpUrl(href: string | null | undefined): boolean {
  if (!href) {
    return false;
  }
  const trimmed = href.trim();
  if (!/^https?:\/\//i.test(trimmed)) {
    return false;
  }
  try {
    const url = new URL(trimmed);
    return url.protocol === "http:" || url.protocol === "https:";
  } catch {
    return false;
  }
}

/**
 * A link that may open without leaving the safety dialog: a same-site path,
 * an anchor, a query, or a mail/phone address. Anything else — including an
 * external http(s) link — needs the confirmation, and an unknown scheme is
 * blocked rather than opened.
 */
export function isSafeDirectLink(href: string | null | undefined): boolean {
  if (!href) {
    return false;
  }
  const trimmed = href.trim();
  if (/^(?:mailto|tel):/i.test(trimmed)) {
    return true;
  }
  return /^(?:\/(?!\/)|#|\?)/.test(trimmed);
}

export function isSafeLinkUrl(href: string | null | undefined): boolean {
  return isExternalHttpUrl(href) || isSafeDirectLink(href);
}
