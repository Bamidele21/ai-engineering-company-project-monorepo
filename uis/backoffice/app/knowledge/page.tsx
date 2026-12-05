"use client";

import { FormEvent, useState } from "react";
import { BackofficeShell } from "@/components/backoffice/BackofficeShell";
import { askKnowledgeBase } from "@/lib/knowledge";

const EXAMPLE_QUESTIONS = [
  "How much does an 8-week training program cost?",
  "What happens if the shortlist doesn't work for me?",
  "Can I offer a discount below 22%?",
];

export default function KnowledgeBasePage() {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [askedQuestion, setAskedQuestion] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState("");

  const ask = async (rawQuestion: string) => {
    const trimmed = rawQuestion.trim();
    if (!trimmed) {
      setError("Please type a question for the knowledge base.");
      setAnswer("");
      return;
    }

    setQuestion(trimmed);
    setIsLoading(true);
    setError("");
    setAnswer("");

    try {
      const nextAnswer = await askKnowledgeBase(trimmed);
      setAnswer(nextAnswer);
      setAskedQuestion(trimmed);
    } catch (caught) {
      setAnswer("");
      setError(
        caught instanceof Error
          ? caught.message
          : "Unable to reach the knowledge base."
      );
    } finally {
      setIsLoading(false);
    }
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    void ask(question);
  };

  return (
    <BackofficeShell
      eyebrow="Sales enablement / Nexova"
      title="Knowledge base"
      initials="KB"
      connectedLabel="Inventory API knowledge endpoint"
    >
      <section className="inventory-hero">
        <div>
          <p>07 / Sales enablement</p>
          <h2>Answers from Nexova&apos;s commercial playbook.</h2>
          <span>
            Ask about service lines, pricing, SLAs, or prospect objections.
            Answers are generated only from the indexed Nexova documents, so
            they stay traceable and never invent commercial terms.
          </span>
        </div>
        <b>
          NEX
          <br />
          SDR
        </b>
      </section>

      <section className="inventory-card inventory-form-card">
        <header>
          <h2>Ask the knowledge base</h2>
          <small>Retrieval-augmented answer</small>
        </header>
        <form onSubmit={handleSubmit}>
          <label htmlFor="knowledge-question" className="knowledge-question-label">
            Question
            <textarea
              id="knowledge-question"
              className="knowledge-question"
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              placeholder="e.g. How much does an 8-week training program cost?"
              rows={3}
              maxLength={2000}
              disabled={isLoading}
            />
          </label>
          <div className="inventory-form-actions">
            <button type="submit" disabled={isLoading}>
              {isLoading ? "Consulting..." : "Ask"}
            </button>
            <span className="knowledge-counter">{question.length} / 2000</span>
          </div>
        </form>
        <div className="knowledge-examples" aria-label="Example questions">
          {EXAMPLE_QUESTIONS.map((example) => (
            <button
              key={example}
              type="button"
              onClick={() => void ask(example)}
              disabled={isLoading}
            >
              {example}
            </button>
          ))}
        </div>
      </section>

      {error ? (
        <p className="inventory-error" role="alert">
          {error}
        </p>
      ) : null}

      <section className="inventory-card" aria-busy={isLoading}>
        <header>
          <h2>Answer</h2>
          <small>
            {askedQuestion
              ? "Generated from retrieved context"
              : "Awaiting a question"}
          </small>
        </header>
        {isLoading ? (
          <p className="knowledge-answer knowledge-answer-muted">
            Consulting the Nexova knowledge base...
          </p>
        ) : answer ? (
          <>
            {askedQuestion ? (
              <p className="knowledge-asked">You asked: {askedQuestion}</p>
            ) : null}
            <p className="knowledge-answer">{answer}</p>
          </>
        ) : (
          <p className="knowledge-answer knowledge-answer-muted">
            Answers will appear here. Try one of the example questions above if
            you&apos;re not sure where to start.
          </p>
        )}
      </section>
    </BackofficeShell>
  );
}
