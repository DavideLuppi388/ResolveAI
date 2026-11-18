"use client";

import { Field, inputClass } from "./ui";

export interface CompanyDraft {
  name: string;
  slug: string;
  language: "en" | "it";
  slugEdited: boolean; // se l'utente ha toccato lo slug, smettiamo di generarlo dal nome
}

export const emptyCompanyDraft: CompanyDraft = { name: "", slug: "", language: "en", slugEdited: false };

// "Chicago Dutch Lions!" -> "chicago-dutch-lions" (stesso formato richiesto dall'API)
export function slugify(text: string): string {
  return text
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 64);
}

/** Campi per registrare un'azienda: nome, identificativo (slug) e lingua dei documenti. */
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
          onChange={(e) =>
            onChange({
              ...value,
              name: e.target.value,
              slug: value.slugEdited ? value.slug : slugify(e.target.value),
            })
          }
        />
      </Field>
      <Field label="Company ID" hint="Lowercase letters, numbers and dashes. Used in URLs; it cannot be changed later.">
        <input
          required
          minLength={2}
          maxLength={64}
          pattern="[a-z0-9]+(-[a-z0-9]+)*"
          title="Lowercase letters, numbers and single dashes"
          className={inputClass}
          value={value.slug}
          onChange={(e) => onChange({ ...value, slug: e.target.value, slugEdited: true })}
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
