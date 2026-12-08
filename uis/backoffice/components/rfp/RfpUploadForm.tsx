"use client";

import { DragEvent, FormEvent, useId, useRef, useState } from "react";
import { uploadRfp, type RfpAccepted } from "@/lib/rfp";

interface RfpUploadFormProps {
  onUploaded: (ticket: RfpAccepted) => void;
}

function formatSize(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  return `${Math.round(bytes / 1024)} KB`;
}

export function RfpUploadForm({ onUploaded }: RfpUploadFormProps) {
  const inputId = useId();
  const hintId = useId();
  const errorId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  const chooseFile = (next: File | null) => {
    setError("");
    setSuccess("");
    if (!next) {
      setFile(null);
      return;
    }
    if (!next.name.toLowerCase().endsWith(".pdf")) {
      setFile(null);
      setError("Choose a PDF file. Other file types are not accepted.");
      return;
    }
    setFile(next);
  };

  const handleDrop = (event: DragEvent<HTMLLabelElement>) => {
    event.preventDefault();
    setIsDragging(false);
    const dropped = event.dataTransfer.files?.[0] ?? null;
    chooseFile(dropped);
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!file) {
      setError("Choose a PDF file before starting the intake.");
      return;
    }
    setError("");
    setSuccess("");
    setIsSubmitting(true);
    try {
      const accepted = await uploadRfp(file);
      setSuccess(`${accepted.rfp_id} was queued for analysis.`);
      setFile(null);
      if (inputRef.current) {
        inputRef.current.value = "";
      }
      onUploaded(accepted);
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "The RFP could not be uploaded. Please try again."
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <section className="rfp-panel rfp-upload" id="upload">
      <header className="rfp-panel-header">
        <div>
          <p>01 / Upload</p>
          <h2>Start an RFP intake</h2>
          <span>
            Upload the client&apos;s PDF. The document is converted to Markdown
            before any agent reads it, then classified and routed to the
            departments it actually needs.
          </span>
        </div>
        <small>One ticket per upload</small>
      </header>

      <form onSubmit={handleSubmit} noValidate>
        <label
          htmlFor={inputId}
          className={`rfp-dropzone${isDragging ? " rfp-dropzone-dragging" : ""}`}
          onDragOver={(event) => {
            event.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={handleDrop}
          aria-describedby={`${hintId}${error ? ` ${errorId}` : ""}`}
        >
          <input
            ref={inputRef}
            id={inputId}
            type="file"
            accept="application/pdf,.pdf"
            disabled={isSubmitting}
            onChange={(event) => chooseFile(event.target.files?.[0] ?? null)}
          />
          <b aria-hidden="true">+</b>
          <strong>{file ? file.name : "Choose a PDF or drop it here"}</strong>
          <span id={hintId}>
            {file
              ? `${formatSize(file.size)} ready to upload`
              : "PDF only. The file is stored under data/raw as an intake artifact."}
          </span>
        </label>

        <div className="rfp-upload-actions">
          <span>
            {file ? "The pipeline starts as soon as the ticket is accepted." : "No file selected."}
          </span>
          <button type="submit" disabled={isSubmitting || !file}>
            {isSubmitting ? "Starting intake..." : "Start intake"}
          </button>
        </div>

        {error ? (
          <p className="rfp-error" id={errorId} role="alert">
            {error}
          </p>
        ) : null}
        {success ? (
          <p className="rfp-success" role="status" aria-live="polite">
            {success}
          </p>
        ) : null}
      </form>
    </section>
  );
}
