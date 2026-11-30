"use client";

import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from "react";

import { inputClass } from "./ui";

interface Option {
  id: string;
  name: string;
  slug: string;
}

/** Selettore con ricerca: una tendina che si apre con un campo per filtrare le aziende. */
export default function CompanyPicker({
  companies,
  value,
  onChange,
}: {
  companies: Option[];
  value: string;
  onChange: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [highlight, setHighlight] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const listId = useId();

  const selected = companies.find((c) => c.id === value);
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? companies.filter((c) => c.name.toLowerCase().includes(q) || c.slug.toLowerCase().includes(q)) : companies;
  }, [companies, query]);

  // Si chiude cliccando fuori.
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open]);

  useEffect(() => {
    if (open) {
      setQuery("");
      setHighlight(0);
      search.current?.focus();
    }
  }, [open]);

  // Chiudendo da tastiera il focus torna al pulsante che ha aperto la tendina.
  function close() {
    setOpen(false);
    trigger.current?.focus();
  }

  function choose(id: string) {
    onChange(id);
    close();
  }

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setHighlight((h) => Math.min(h + 1, Math.max(filtered.length - 1, 0)));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setHighlight((h) => Math.max(h - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (filtered[highlight]) choose(filtered[highlight].id);
    } else if (e.key === "Escape") {
      close();
    }
  }

  return (
    <div ref={root} className="relative">
      <button
        ref={trigger}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listId}
        onClick={() => setOpen((o) => !o)}
        className={`${inputClass} flex min-w-64 items-center justify-between gap-3 text-left`}
      >
        <span className="truncate">{selected?.name ?? "Select a company"}</span>
        <span aria-hidden className="text-slate-400">
          ▾
        </span>
      </button>

      {open && (
        <div className="absolute left-0 z-20 mt-1 w-full min-w-72 rounded-md border border-slate-200 bg-white p-2 shadow-lg">
          <input
            ref={search}
            type="search"
            role="combobox"
            aria-expanded
            aria-controls={listId}
            aria-label="Search companies"
            placeholder="Search companies..."
            className={inputClass}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setHighlight(0);
            }}
            onKeyDown={onKeyDown}
          />
          <ul id={listId} role="listbox" className="mt-2 max-h-64 overflow-y-auto">
            {filtered.length === 0 && <li className="px-2 py-2 text-sm text-slate-500">No company matches.</li>}
            {filtered.map((c, i) => (
              <li
                key={c.id}
                role="option"
                aria-selected={c.id === value}
                onMouseEnter={() => setHighlight(i)}
                onClick={() => choose(c.id)}
                className={`cursor-pointer rounded px-2 py-1.5 text-sm ${
                  i === highlight ? "bg-indigo-50 text-indigo-800" : "text-slate-700"
                } ${c.id === value ? "font-medium" : ""}`}
              >
                {c.name}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
