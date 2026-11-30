"use client";

import { Field, inputClass } from "./ui";

export interface CompanyDraft {
  name: string;
  language: "en" | "it";
}

export const emptyCompanyDraft: CompanyDraft = { name: "", language: "en" };

/**
 * Campi per registrare un'azienda: nome e lingua dei documenti.
 * L'identificativo (ID) non si chiede: lo genera l'API dal nome e lo rende unico.
 */
export default function CompanyFields({
  value,
  onChange,
}: {
  value: CompanyDraft;
  onChange: (next: CompanyDraft) => void;
}) {
  return (
    <div className="space-y-4">
      <Field label="Company name">
        <input
          required
          maxLength={255}
          className={inputClass}
          value={value.name}
          onChange={(e) => onChange({ ...value, name: e.target.value })}
        />
      </Field>
      <Field label="Language of your documents" hint="It improves keyword search. Choose the main language.">
        <select
          className={inputClass}
          value={value.language}
          onChange={(e) => onChange({ ...value, language: e.target.value as "en" | "it" })}
        >
          <option value="en">English</option>
          <option value="it">Italian</option>
        </select>
      </Field>
    </div>
  );
}
