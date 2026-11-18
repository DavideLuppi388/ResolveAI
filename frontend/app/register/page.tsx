"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import CompanyFields, { emptyCompanyDraft, type CompanyDraft } from "@/components/CompanyFields";
import { Alert, Card, Field, inputClass, primaryButton } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";

type Kind = "user" | "company";

export default function RegisterPage() {
  const { user, loading, login, refreshCompanies } = useAuth();
  const router = useRouter();
  const [kind, setKind] = useState<Kind>("user");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [company, setCompany] = useState<CompanyDraft>(emptyCompanyDraft);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  // Account creato ma azienda non registrata: si resta qui per mostrare l'errore e proseguire.
  const [accountCreated, setAccountCreated] = useState(false);

  useEffect(() => {
    if (!loading && user && !accountCreated) router.replace("/chat");
  }, [loading, user, accountCreated, router]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await api.register(email, password, name);
      setAccountCreated(true);
      await login(email, password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed.");
      setSubmitting(false);
      return;
    }

    if (kind === "user") {
      router.replace("/chat");
      return;
    }
    try {
      await api.createCompany(company.slug, company.name, company.language);
      await refreshCompanies();
      router.replace("/company");
    } catch (err) {
      // L'account esiste e la sessione e' aperta: si puo' ritentare dalla pagina azienda.
      await refreshCompanies();
      setError(
        `Your account was created, but the company could not be registered: ${
          err instanceof Error ? err.message : "unknown error"
        }`,
      );
      setSubmitting(false);
    }
  }

  const tab = (value: Kind, label: string) => (
    <button
      type="button"
      onClick={() => setKind(value)}
      aria-pressed={kind === value}
      className={`flex-1 rounded-md px-3 py-2 text-sm font-medium ${
        kind === value ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-700 hover:bg-slate-200"
      }`}
    >
      {label}
    </button>
  );

  return (
    <div className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-4 py-8">
      <h1 className="mb-1 text-center text-2xl font-semibold text-indigo-700">Create your account</h1>
      <p className="mb-6 text-center text-sm text-slate-600">Ask questions, or manage the documents of your company.</p>
      <Card>
        <div className="mb-5 flex gap-2">
          {tab("user", "Personal account")}
          {tab("company", "Company")}
        </div>
        <form onSubmit={onSubmit} className="space-y-4">
          <Field label={kind === "company" ? "Your name" : "Name"}>
            <input
              required
              maxLength={255}
              autoComplete="name"
              className={inputClass}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          <Field label="Email">
            <input
              type="email"
              required
              autoComplete="email"
              className={inputClass}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </Field>
          <Field label="Password" hint="At least 8 characters.">
            <input
              type="password"
              required
              minLength={8}
              maxLength={128}
              autoComplete="new-password"
              className={inputClass}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>

          {kind === "company" && (
            <>
              <hr className="border-slate-200" />
              <CompanyFields value={company} onChange={setCompany} />
              <Alert kind="info">
                A new company must be approved by an administrator before users can chat with it
                and you can upload documents.
              </Alert>
            </>
          )}

          {error && <Alert>{error}</Alert>}
          {accountCreated && error ? (
            <Link href="/company" className={`${primaryButton} w-full`}>
              Go to my company
            </Link>
          ) : (
            <button type="submit" disabled={submitting} className={`${primaryButton} w-full`}>
              {submitting ? "Creating..." : kind === "company" ? "Create account and register company" : "Create account"}
            </button>
          )}
        </form>
      </Card>
      <p className="mt-4 text-center text-sm text-slate-600">
        Already have an account?{" "}
        <Link href="/login" className="font-medium text-indigo-700 hover:underline">
          Sign in
        </Link>
      </p>
    </div>
  );
}
