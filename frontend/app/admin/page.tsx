"use client";

import { useCallback, useEffect, useState } from "react";

import RequireAuth from "@/components/RequireAuth";
import { Alert, Card, dangerButton, primaryButton, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import type { PendingCompany } from "@/lib/types";

function PendingCompanies() {
  const [companies, setCompanies] = useState<PendingCompany[] | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setCompanies(await api.pendingCompanies());
    } catch (e) {
      setCompanies([]);
      setError(e instanceof Error ? e.message : "Could not load the companies.");
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function act(company: PendingCompany, action: () => Promise<unknown>) {
    setBusyId(company.id);
    setError(null);
    try {
      await action();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusyId(null);
    }
  }

  const approve = (c: PendingCompany) => act(c, () => api.approveCompany(c.id));
  const reject = (c: PendingCompany) => {
    if (!window.confirm(`Reject and delete "${c.name}"? This cannot be undone.`)) return;
    act(c, () => api.rejectCompany(c.id));
  };

  if (companies === null) return <Spinner />;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Companies waiting for approval</h1>
        <p className="text-sm text-slate-600">
          Approved companies appear in the chat and can upload documents. Rejecting deletes the registration.
        </p>
      </div>
      {error && <Alert>{error}</Alert>}
      {companies.length === 0 ? (
        <Card>
          <p className="text-center text-sm text-slate-500">Nothing to review.</p>
        </Card>
      ) : (
        <ul className="space-y-3">
          {companies.map((c) => (
            <li key={c.id}>
              <Card className="flex flex-wrap items-center justify-between gap-4">
                <div>
                  <p className="font-medium">{c.name}</p>
                  <p className="text-xs text-slate-500">
                    ID: {c.slug} · language: {c.language} · requested {new Date(c.created_at).toLocaleString()}
                  </p>
                  <p className="text-xs text-slate-500">By: {c.admins.join(", ") || "unknown"}</p>
                </div>
                <div className="flex gap-2">
                  <button type="button" disabled={busyId === c.id} onClick={() => approve(c)} className={primaryButton}>
                    Approve
                  </button>
                  <button type="button" disabled={busyId === c.id} onClick={() => reject(c)} className={dangerButton}>
                    Reject
                  </button>
                </div>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function AdminPage() {
  return (
    <RequireAuth superadmin>
      <PendingCompanies />
    </RequireAuth>
  );
}
