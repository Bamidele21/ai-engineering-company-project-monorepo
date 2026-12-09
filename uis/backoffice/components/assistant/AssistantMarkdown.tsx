"use client";

import { useEffect, useId, useRef, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import {
  Streamdown,
  defaultRehypePlugins,
  type LinkSafetyModalProps,
  type StreamdownProps,
} from "streamdown";

import { useSmoothText } from "@/hooks/useSmoothText";
import {
  isExternalHttpUrl,
  isSafeDirectLink,
  isSafeLinkUrl,
} from "@/lib/chat-links";

type RehypePlugin = NonNullable<StreamdownProps["rehypePlugins"]>[number];

// The answers are internal policy prose, but they may quote ticket text.
// Harden links past Streamdown's defaults: http(s) links are allowed, no
// inline data images, blocked protocols render as their words. Images are
// not allowed at all, so quoted text cannot fetch a remote pixel.
const HARDEN_OPTIONS = {
  allowedLinkPrefixes: ["*"],
  allowedImagePrefixes: [],
  allowedProtocols: ["tel:"],
  allowDataImages: false,
  linkBlockPolicy: "text-only",
  imageBlockPolicy: "text-only",
} as const;

const HARDEN: RehypePlugin = Array.isArray(defaultRehypePlugins.harden)
  ? [defaultRehypePlugins.harden[0], HARDEN_OPTIONS]
  : defaultRehypePlugins.harden;

const REHYPE_PLUGINS: RehypePlugin[] = [
  defaultRehypePlugins.raw,
  defaultRehypePlugins.sanitize,
  HARDEN,
];

const TEXT_REVEAL: NonNullable<StreamdownProps["animated"]> = {
  animation: "assistantReveal",
  duration: 600,
  easing: "cubic-bezier(0.23, 1, 0.32, 1)",
  sep: "char",
  stagger: 0,
};

export function LinkConfirm({
  isOpen,
  onClose,
  onConfirm,
  url,
}: LinkSafetyModalProps) {
  const titleId = useId();
  const cancelRef = useRef<HTMLButtonElement>(null);
  const openRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (isOpen) {
      cancelRef.current?.focus();
    }
  }, [isOpen]);

  if (!isOpen || typeof document === "undefined") {
    return null;
  }

  const canOpen = isSafeLinkUrl(url);

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Escape") {
      event.preventDefault();
      onClose();
      return;
    }
    if (event.key !== "Tab") {
      return;
    }
    event.preventDefault();
    const next =
      document.activeElement === cancelRef.current
        ? openRef.current
        : cancelRef.current;
    next?.focus();
  };

  return createPortal(
    <div
      className="assistant-link-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        className="assistant-link-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={onKeyDown}
      >
        <p className="assistant-link-eyebrow">Outside link</p>
        <h3 id={titleId}>Open this link?</h3>
        <p>This answer links to another site. Check the full address first.</p>
        <bdi dir="ltr" className="assistant-link-url">
          {url}
        </bdi>
        {canOpen ? null : (
          <p className="assistant-link-blocked">
            This link is blocked for safety.
          </p>
        )}
        <div className="assistant-link-actions">
          <button
            ref={cancelRef}
            type="button"
            className="assistant-link-cancel"
            onClick={onClose}
          >
            Cancel
          </button>
          {canOpen ? (
            <button
              ref={openRef}
              type="button"
              className="assistant-link-open"
              onClick={onConfirm}
            >
              Open link
            </button>
          ) : null}
        </div>
      </div>
    </div>,
    document.body,
  );
}

function renderLinkModal(props: LinkSafetyModalProps) {
  return <LinkConfirm {...props} />;
}

// A same-site path or a mail/phone address opens directly; an outside http(s)
// link shows the full address first; any other scheme is blocked in the modal.
function bypassLinkConfirm(url: string): boolean {
  return isSafeDirectLink(url) && !isExternalHttpUrl(url);
}

export function AssistantMarkdown({
  text,
  streaming,
}: {
  text: string;
  streaming: boolean;
}) {
  const shown = useSmoothText(text, streaming);

  return (
    <Streamdown
      mode={shown.revealing ? "streaming" : "static"}
      isAnimating={shown.revealing}
      animated={TEXT_REVEAL}
      dir="auto"
      remend={{ linkMode: "text-only" }}
      rehypePlugins={REHYPE_PLUGINS}
      controls={{ code: true, table: true, mermaid: false, image: false }}
      lineNumbers={false}
      linkSafety={{
        enabled: true,
        onLinkCheck: bypassLinkConfirm,
        renderModal: renderLinkModal,
      }}
      className="assistant-markdown"
    >
      {shown.text}
    </Streamdown>
  );
}
