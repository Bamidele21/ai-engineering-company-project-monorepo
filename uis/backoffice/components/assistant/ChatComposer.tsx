"use client";

import {
  useState,
  type FormEvent,
  type KeyboardEvent,
  type RefObject,
} from "react";

import {
  canSubmitChat,
  isComposerSendKey,
  isCounterVisible,
} from "@/lib/chat-composer";
import { CHAT_MESSAGE_MAX_LENGTH } from "@/lib/chat";

import { SendIcon } from "./icons";

export function ChatComposer({
  value,
  onChange,
  onSend,
  ready,
  isStreaming,
  textareaRef,
  inputId,
  error,
}: {
  value: string;
  onChange: (value: string) => void;
  onSend: (text: string) => boolean;
  ready: boolean;
  isStreaming: boolean;
  textareaRef: RefObject<HTMLTextAreaElement | null>;
  inputId: string;
  error: string;
}) {
  const [focused, setFocused] = useState(false);
  const canSubmit = canSubmitChat(value, ready, CHAT_MESSAGE_MAX_LENGTH);
  const hintId = `${inputId}-hint`;
  const counterId = `${inputId}-counter`;
  const errorId = `${inputId}-error`;

  const submit = () => {
    if (!canSubmit) {
      return;
    }
    onSend(value);
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    submit();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (
      isComposerSendKey({
        key: event.key,
        shiftKey: event.shiftKey,
        ctrlKey: event.ctrlKey,
        metaKey: event.metaKey,
        altKey: event.altKey,
        isComposing: event.nativeEvent.isComposing,
        keyCode: event.keyCode,
      })
    ) {
      event.preventDefault();
      submit();
    }
  };

  let note = "Enter to send · Shift+Enter for a new line.";
  if (!ready) {
    note = "Waiting for the session to reconnect. Your draft is kept.";
  } else if (isStreaming) {
    note =
      "Sending a new message stops the current answer and starts a new one.";
  }

  return (
    <form
      className="assistant-composer"
      onSubmit={handleSubmit}
      aria-busy={isStreaming}
    >
      <label htmlFor={inputId} className="assistant-visually-hidden">
        Message
      </label>
      <textarea
        id={inputId}
        ref={textareaRef}
        className="assistant-composer-input"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={handleKeyDown}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        placeholder="Ask about a ticket, stock, or policy — or correct an answer mid-stream."
        rows={1}
        maxLength={CHAT_MESSAGE_MAX_LENGTH}
        enterKeyHint="send"
        autoComplete="off"
        spellCheck
        aria-describedby={error ? `${hintId} ${counterId} ${errorId}` : `${hintId} ${counterId}`}
      />
      <div className="assistant-composer-footer">
        <span id={hintId} className="assistant-composer-note">
          {note}
        </span>
        <div className="assistant-composer-tools">
          {isCounterVisible(value, focused) ? (
            <span
              id={counterId}
              className="assistant-composer-counter"
              aria-live="off"
            >
              {value.length.toLocaleString("en-US")} /{" "}
              {CHAT_MESSAGE_MAX_LENGTH.toLocaleString("en-US")}
            </span>
          ) : (
            <span id={counterId} className="assistant-visually-hidden">
              {value.length} of {CHAT_MESSAGE_MAX_LENGTH} characters
            </span>
          )}
          <button
            type="submit"
            className="assistant-send"
            disabled={!canSubmit}
            onMouseDown={(event) => event.preventDefault()}
            title={isStreaming ? "Send and interrupt" : "Send message"}
          >
            <SendIcon />
            {isStreaming ? "Send & interrupt" : "Send"}
          </button>
        </div>
      </div>
      {error ? (
        <p id={errorId} className="assistant-composer-error" role="alert">
          {error}
        </p>
      ) : null}
    </form>
  );
}
