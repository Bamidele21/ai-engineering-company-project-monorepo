"use client";

import { FormEvent, useState } from "react";
import {
  BRANCH_OPTIONS,
  CATEGORY_OPTIONS,
  INITIAL_INCIDENT_FORM,
  IncidentRequestError,
  ORIGIN_OPTIONS,
  createIncident,
  validateIncidentForm,
  type IncidentForm as IncidentFormValues,
} from "@/lib/incident-manager";

interface IncidentFormProps {
  onCreated: () => void;
}

export function IncidentForm({ onCreated }: IncidentFormProps) {
  const [form, setForm] = useState<IncidentFormValues>({ ...INITIAL_INCIDENT_FORM });
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  const update = <K extends keyof IncidentFormValues>(
    key: K,
    value: IncidentFormValues[K]
  ) => {
    setForm((current) => ({ ...current, [key]: value }));
    setFieldErrors((current) => {
      if (!current[key]) {
        return current;
      }
      const next = { ...current };
      delete next[key];
      return next;
    });
  };

  const highlightBranch = form.origin === "branch";

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError("");
    setSuccess("");

    const localErrors = validateIncidentForm(form);
    if (Object.keys(localErrors).length > 0) {
      setFieldErrors(localErrors);
      return;
    }

    setFieldErrors({});
    setIsSubmitting(true);
    try {
      const incident = await createIncident({
        title: form.title.trim(),
        description: form.description.trim(),
        category: form.category,
        origin: form.origin,
        branch: form.branch,
      });
      setForm({ ...INITIAL_INCIDENT_FORM });
      setSuccess(`Incident "${incident.title}" was logged as ${incident.status}.`);
      onCreated();
    } catch (requestError) {
      if (requestError instanceof IncidentRequestError) {
        setFieldErrors(requestError.fields);
        setError(requestError.message);
      } else {
        setError(
          requestError instanceof Error
            ? requestError.message
            : "The incident could not be created. Please try again."
        );
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <section className="incident-manager-panel" id="register">
      <header className="incident-manager-header">
        <div>
          <p>01 / Register</p>
          <h2>Log an incident</h2>
          <span>
            Capture who reported what, from where, and which category it belongs
            to. New incidents start as open.
          </span>
        </div>
      </header>

      <form className="incident-form" onSubmit={handleSubmit} noValidate>
        <label className="incident-field incident-field-wide">
          <span>Title</span>
          <input
            type="text"
            value={form.title}
            onChange={(event) => update("title", event.target.value)}
            placeholder="Short summary of the incident"
            disabled={isSubmitting}
            aria-invalid={Boolean(fieldErrors.title)}
          />
          {fieldErrors.title ? (
            <small className="incident-field-error" role="alert">
              {fieldErrors.title}
            </small>
          ) : null}
        </label>

        <label className="incident-field incident-field-wide">
          <span>Description</span>
          <textarea
            rows={4}
            value={form.description}
            onChange={(event) => update("description", event.target.value)}
            placeholder="What happened, who is affected, and what has been tried?"
            disabled={isSubmitting}
            aria-invalid={Boolean(fieldErrors.description)}
          />
          {fieldErrors.description ? (
            <small className="incident-field-error" role="alert">
              {fieldErrors.description}
            </small>
          ) : null}
        </label>

        <label className="incident-field">
          <span>Category</span>
          <select
            value={form.category}
            onChange={(event) =>
              update("category", event.target.value as IncidentFormValues["category"])
            }
            disabled={isSubmitting}
            aria-invalid={Boolean(fieldErrors.category)}
          >
            {CATEGORY_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          {fieldErrors.category ? (
            <small className="incident-field-error" role="alert">
              {fieldErrors.category}
            </small>
          ) : null}
        </label>

        <label className="incident-field">
          <span>Origin</span>
          <select
            value={form.origin}
            onChange={(event) =>
              update("origin", event.target.value as IncidentFormValues["origin"])
            }
            disabled={isSubmitting}
            aria-invalid={Boolean(fieldErrors.origin)}
          >
            {ORIGIN_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          {fieldErrors.origin ? (
            <small className="incident-field-error" role="alert">
              {fieldErrors.origin}
            </small>
          ) : null}
        </label>

        <label
          className={`incident-field incident-field-branch${
            highlightBranch ? " incident-field-highlight" : ""
          }`}
        >
          <span>Branch</span>
          <select
            value={form.branch}
            onChange={(event) =>
              update("branch", event.target.value as IncidentFormValues["branch"])
            }
            disabled={isSubmitting}
            aria-invalid={Boolean(fieldErrors.branch)}
          >
            {BRANCH_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          {highlightBranch ? (
            <small className="incident-field-hint">
              Reporting from a branch — confirm the location is correct.
            </small>
          ) : null}
          {fieldErrors.branch ? (
            <small className="incident-field-error" role="alert">
              {fieldErrors.branch}
            </small>
          ) : null}
        </label>

        <div className="incident-form-actions">
          <span>Status: Open</span>
          <button type="submit" disabled={isSubmitting}>
            {isSubmitting ? "Logging incident..." : "Log incident →"}
          </button>
        </div>

        {error ? (
          <p className="incident-error" role="alert">
            {error}
          </p>
        ) : null}
        {success ? (
          <p className="incident-success" role="status">
            {success}
          </p>
        ) : null}
      </form>
    </section>
  );
}
