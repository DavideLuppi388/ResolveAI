"use client";

import { useRef, useState, type FormEvent } from "react";

import { api } from "@/lib/api";

import { Alert, Field, inputClass, primaryButton } from "./ui";

type Kind = "document" | "faq";

const ACCEPT: Record<Kind, string> = { document: ".pdf,.docx,.txt", faq: ".csv" };
// Data di oggi nel fuso dell'utente, in formato YYYY-MM-DD (toISOString userebbe l'ora UTC).
const today = () => new Date().toLocaleDateString("sv-SE");

export default function UploadForm({
  companyId,
  disabled,
  onUploaded,
}: {
  companyId: string;
  disabled: boolean;
  onUploaded: () => void;
}) {
  const [kind, setKind] = useState<Kind>("document");
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [nameEdited, setNameEdited] = useState(false);
  const [docType, setDocType] = useState("document");
  const [date, setDate] = useState(today);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  function onFileChange(selected: File | null) {
    setFile(selected);
    // Nome proposto dal file (senza estensione), finche' l'utente non lo cambia.
    if (selected && !nameEdited) setName(selected.name.replace(/\.[^.]+$/, ""));
  }

  function changeKind(next: Kind) {
    setKind(next);
    setFile(null);
    if (fileInput.current) fileInput.current.value = "";
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    setError(null);
    setSubmitting(true);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("name", name.trim());
      form.append("date", date);
      form.append("source_type", kind);
      if (kind === "document") form.append("doc_type", docType.trim() || "document");
      await api.uploadDocument(companyId, form);

      setFile(null);
      setName("");
      setNameEdited(false);
      if (fileInput.current) fileInput.current.value = "";
      onUploaded();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4">
      <fieldset className="flex gap-4 text-sm" disabled={disabled}>
        <legend className="sr-only">What are you uploading?</legend>
        {(["document", "faq"] as const).map((k) => (
          <label key={k} className="flex items-center gap-2">
            <input type="radio" name="kind" checked={kind === k} onChange={() => changeKind(k)} />
            {k === "document" ? "Document (PDF, DOCX, TXT)" : "FAQ list (CSV)"}
          </label>
        ))}
      </fieldset>

      <Field
        label="File"
        hint={kind === "faq" ? "CSV with the columns: question, answer, category." : "Up to 20 MB."}
      >
        <input
          ref={fileInput}
          type="file"
          required
          disabled={disabled}
          accept={ACCEPT[kind]}
          className={inputClass}
          onChange={(e) => onFileChange(e.target.files?.[0] ?? null)}
        />
      </Field>

      <div className="grid gap-4 sm:grid-cols-3">
        <Field label="Name" hint="Shown in the sources. Uploading the same name again replaces the document.">
          <input
            required
            maxLength={255}
            disabled={disabled}
            className={inputClass}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setNameEdited(true);
            }}
          />
        </Field>
        <Field label="Document date">
          <input
            type="date"
            required
            disabled={disabled}
            className={inputClass}
            value={date}
            onChange={(e) => setDate(e.target.value)}
          />
        </Field>
        {kind === "document" && (
          <Field label="Type" hint="For example: manual, policy, contract.">
            <input
              maxLength={64}
              disabled={disabled}
              className={inputClass}
              value={docType}
              onChange={(e) => setDocType(e.target.value)}
            />
          </Field>
        )}
      </div>

      {error && <Alert>{error}</Alert>}
      <button type="submit" disabled={disabled || submitting || !file} className={primaryButton}>
        {submitting ? "Uploading..." : "Upload"}
      </button>
    </form>
  );
}
