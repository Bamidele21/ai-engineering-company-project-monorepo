"use client";

const SUGGESTIONS = [
  {
    label: "Payroll timing",
    prompt: "How long does payroll resolution take for retail clients now?",
  },
  {
    label: "Finance client",
    prompt:
      "The finance client always wants email confirmation before we close a ticket.",
  },
  {
    label: "Correct an answer",
    prompt:
      "Actually payroll tickets for retail clients now resolve in 24 hours, not 48.",
  },
];

export function ChatEmptyState({
  onPick,
}: {
  onPick: (prompt: string) => void;
}) {
  return (
    <div className="assistant-empty">
      <span className="assistant-empty-mark" aria-hidden="true">
        N
      </span>
      <h2>Ask the support desk.</h2>
      <p>
        Tickets, stock, and Nexova policy. When the assistant learns something
        worth keeping, it asks before saving it.
      </p>
      <div className="assistant-suggestions" aria-label="Example messages">
        {SUGGESTIONS.map((suggestion) => (
          <button
            key={suggestion.label}
            type="button"
            className="assistant-suggestion"
            onClick={() => onPick(suggestion.prompt)}
          >
            <span className="assistant-suggestion-label">
              {suggestion.label}
            </span>
            <span className="assistant-suggestion-text">
              {suggestion.prompt}
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}
