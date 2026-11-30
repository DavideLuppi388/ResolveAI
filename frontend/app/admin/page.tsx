"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import RequireAuth from "@/components/RequireAuth";
import { Alert, Card, dangerButton, inputClass, primaryButton, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import type { AdminCompany } from "@/lib/types";

function Stat({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div>
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="text-base font-semibold text-slate-900">{value}</dd>
      {hint && <p className="text-xs text-slate-500">{hint}</p>}
    </div>
  );
}

function Summary({ companies }: { companies: AdminCompany[] }) {
  const sum = (pick: (c: AdminCompany) => number) => companies.reduce((total, c) => total + pick(c), 0);
  const active = companies.filter((c) => c.is_active).length;
  return (
    <dl className="grid grid-cols-2 gap-4 sm:grid-cols-5">
      <Card className="!p-4">
        <Stat label="Companies" value={companies.length} hint={`${active} active`} />
      </Card>
      <Card className="!p-4">
        <Stat label="Documents" value={sum((c) => c.documents)} hint={`${sum((c) => c.chunks)} chunks`} />
      </Card>
      <Card className="!p-4">
        <Stat label="Conversations" value={sum((c) => c.conversations)} />
      </Card>
      <Card className="!p-4">
        <Stat label="Messages" value={sum((c) => c.messages)} />
      </Card>
      <Card className="!p-4">
        <Stat label="Feedback" value={`👍 ${sum((c) => c.thumbs_up)}  👎 ${sum((c) => c.thumbs_down)}`} />
      </Card>
    </dl>
  );
}

function CompanyCard({
  company,
  busy,
  onApprove,
  onDelete,
}: {
  company: AdminCompany;
  busy: boolean;
  onApprove: (c: AdminCompany) => void;
  onDelete: (c: AdminCompany) => void;
}) {
  const c = company;
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-semibold">{c.name}</h3>
            <span
              className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                c.is_active ? "bg-green-100 text-green-800" : "bg-amber-100 text-amber-800"
              }`}
            >
              {c.is_active ? "active" : "waiting for approval"}
            </span>
          </div>
          <p className="text-xs text-slate-500">
            ID: {c.slug} · language: {c.language} · created {new Date(c.created_at).toLocaleDateString()}
          </p>
          <p className="text-xs text-slate-500">Managed by: {c.admins.join(", ") || "nobody"}</p>
        </div>
        <div className="flex gap-2">
          {!c.is_active && (
            <button type="button" disabled={busy} onClick={() => onApprove(c)} className={primaryButton}>
              Approve
            </button>
          )}
          <button type="button" disabled={busy} onClick={() => onDelete(c)} className={dangerButton}>
            {c.is_active ? "Delete" : "Reject"}
          </button>
        </div>
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-4 border-t border-slate-100 pt-4 sm:grid-cols-4 lg:grid-cols-8">
        <Stat
          label="Documents"
          value={c.documents}
          hint={c.documents_failed > 0 ? `${c.documents_failed} failed` : `${c.documents_ready} ready`}
        />
        <Stat label="Chunks" value={c.chunks} />
        <Stat label="Staff" value={c.staff} />
        <Stat label="Users who chatted" value={c.users} />
        <Stat label="Conversations" value={c.conversations} />
        <Stat label="Messages" value={c.messages} />
        <Stat label="Feedback" value={`👍 ${c.thumbs_up}  👎 ${c.thumbs_down}`} />
        <Stat
          label="Last activity"
          value={c.last_activity ? new Date(c.last_activity).toLocaleDateString() : "never"}
        />
      </dl>
    </Card>
  );
}

function CompaniesAdmin() {
  const [companies, setCompanies] = useState<AdminCompany[] | null>(null);
  const [query, setQuery] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setCompanies(await api.adminCompanies());
    } catch (e) {
      setCompanies([]);
      setError(e instanceof Error ? e.message : "Could not load the companies.");
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function act(company: AdminCompany, action: () => Promise<unknown>) {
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

  const approve = (c: AdminCompany) => act(c, () => api.approveCompany(c.id));
  const remove = (c: AdminCompany) => {
    const details = c.is_active
      ? `\n\nThis permanently deletes ${c.documents} document(s), ${c.chunks} indexed chunk(s), ` +
        `${c.conversations} conversation(s) with ${c.messages} message(s), and its staff assignments.`
      : "";
    if (!window.confirm(`${c.is_active ? "Delete" : "Reject"} "${c.name}"?${details}\n\nThis cannot be undone.`)) return;
    act(c, () => api.deleteCompany(c.id));
  };

  const { pending, visible } = useMemo(() => {
    const all = companies ?? [];
    const q = query.trim().toLowerCase();
    const matches = (c: AdminCompany) =>
      !q || c.name.toLowerCase().includes(q) || c.slug.toLowerCase().includes(q) || c.admins.some((a) => a.toLowerCase().includes(q));
    return {
      pending: all.filter((c) => !c.is_active && matches(c)),
      visible: all.filter((c) => c.is_active && matches(c)),
    };
  }, [companies, query]);

  if (companies === null) return <Spinner />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold">Companies</h1>
        <p className="text-sm text-slate-600">
          Approve new registrations and see how each company is used. Deleting a company removes everything it owns.
        </p>
      </div>

      <Summary companies={companies} />

      <input
        type="search"
        aria-label="Search companies"
        placeholder="Search by name, ID or admin email..."
        className={`${inputClass} max-w-md`}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />

      {error && <Alert>{error}</Alert>}

      {pending.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-base font-semibold">Waiting for approval ({pending.length})</h2>
          {pending.map((c) => (
            <CompanyCard key={c.id} company={c} busy={busyId === c.id} onApprove={approve} onDelete={remove} />
          ))}
        </section>
      )}

      <section className="space-y-3">
        <h2 className="text-base font-semibold">Active companies ({visible.length})</h2>
        {visible.length === 0 ? (
          <Card>
            <p className="text-center text-sm text-slate-500">
              {query ? "No company matches your search." : "No active companies yet."}
            </p>
          </Card>
        ) : (
          visible.map((c) => (
            <CompanyCard key={c.id} company={c} busy={busyId === c.id} onApprove={approve} onDelete={remove} />
          ))
        )}
      </section>
    </div>
  );
}

export default function AdminPage() {
  return (
    <RequireAuth superadmin>
      <CompaniesAdmin />
    </RequireAuth>
  );
}
