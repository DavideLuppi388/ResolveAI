"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";

import CompanyFields, { emptyCompanyDraft, type CompanyDraft } from "@/components/CompanyFields";
import DocumentTable from "@/components/DocumentTable";
import RequireAuth from "@/components/RequireAuth";
import UploadForm from "@/components/UploadForm";
import { Alert, Card, inputClass, primaryButton, secondaryButton } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { DocumentItem } from "@/lib/types";

const POLL_DOCUMENTS_MS = 2000;
const POLL_APPROVAL_MS = 10000;

function RegisterCompany() {
  const { refreshCompanies } = useAuth();
  const [draft, setDraft] = useState<CompanyDraft>(emptyCompanyDraft);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await api.createCompany(draft.slug, draft.name, draft.language);
      await refreshCompanies();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not register the company.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Card className="mx-auto max-w-lg">
      <h1 className="mb-1 text-xl font-semibold">Register your company</h1>
      <p className="mb-5 text-sm text-slate-600">
        Once approved by an administrator, your documents can be queried by users.
      </p>
      <form onSubmit={onSubmit} className="space-y-4">
        <CompanyFields value={draft} onChange={setDraft} />
        {error && <Alert>{error}</Alert>}
        <button type="submit" disabled={submitting} className={primaryButton}>
          {submitting ? "Registering..." : "Register company"}
        </button>
      </form>
    </Card>
  );
}

function ManageCompany() {
  const { myCompanies, refreshCompanies } = useAuth();
  const [selectedId, setSelectedId] = useState("");
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const company = myCompanies.find((c) => c.id === selectedId) ?? myCompanies[0];
  const companyId = company?.id;
  const approved = company?.is_active ?? false;

  const loadDocuments = useCallback(async (id: string) => {
    try {
      setDocuments(await api.documents(id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load the documents.");
    }
  }, []);

  useEffect(() => {
    if (!companyId) return;
    setDocuments([]);
    setError(null);
    loadDocuments(companyId);
  }, [companyId, loadDocuments]);

  // Finche' c'e' un documento in lavorazione, si ricarica l'elenco ogni 2 secondi.
  const inProgress = documents.some((d) => d.status === "processing" || d.status === "pending");
  useEffect(() => {
    if (!companyId || !inProgress) return;
    const timer = setInterval(() => loadDocuments(companyId), POLL_DOCUMENTS_MS);
    return () => clearInterval(timer);
  }, [companyId, inProgress, loadDocuments]);

  // Azienda in attesa: si controlla ogni tanto se e' stata approvata.
  useEffect(() => {
    if (!company || approved) return;
    const timer = setInterval(refreshCompanies, POLL_APPROVAL_MS);
    return () => clearInterval(timer);
  }, [company, approved, refreshCompanies]);

  async function runOnDocument(doc: DocumentItem, action: () => Promise<unknown>) {
    if (!companyId) return;
    setBusyId(doc.id);
    setError(null);
    try {
      await action();
      await loadDocuments(companyId);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusyId(null);
    }
  }

  const onReindex = (doc: DocumentItem) =>
    companyId && runOnDocument(doc, () => api.reindexDocument(companyId, doc.id));

  const onDelete = (doc: DocumentItem) => {
    if (!companyId) return;
    if (!window.confirm(`Delete "${doc.name}"? It will no longer be used to answer questions.`)) return;
    runOnDocument(doc, () => api.deleteDocument(companyId, doc.id));
  };

  if (!company || !companyId) return null;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">{company.name}</h1>
          <p className="text-sm text-slate-500">
            ID: {company.slug} · your role: {company.my_role}
          </p>
        </div>
        {myCompanies.length > 1 && (
          <select
            aria-label="Company"
            className={`${inputClass} !w-auto min-w-56`}
            value={company.id}
            onChange={(e) => setSelectedId(e.target.value)}
          >
            {myCompanies.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
                {c.is_active ? "" : " (waiting for approval)"}
              </option>
            ))}
          </select>
        )}
      </div>

      {!approved && (
        <Alert kind="info">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>
              <strong>Waiting for approval.</strong> An administrator has to approve your company before users can chat
              with it and before you can upload documents. This page checks automatically.
            </span>
            <button type="button" onClick={refreshCompanies} className={secondaryButton}>
              Check now
            </button>
          </div>
        </Alert>
      )}

      <Card>
        <h2 className="mb-4 text-base font-semibold">Upload a document</h2>
        <UploadForm
          companyId={companyId}
          disabled={!approved}
          onUploaded={() => loadDocuments(companyId)}
        />
      </Card>

      <Card>
        <h2 className="mb-2 text-base font-semibold">Documents</h2>
        {error && <Alert>{error}</Alert>}
        <DocumentTable documents={documents} busyId={busyId} onReindex={onReindex} onDelete={onDelete} />
      </Card>
    </div>
  );
}

function CompanyView() {
  const { myCompanies } = useAuth();
  return myCompanies.length === 0 ? <RegisterCompany /> : <ManageCompany />;
}

export default function CompanyPage() {
  return (
    <RequireAuth>
      <CompanyView />
    </RequireAuth>
  );
}
