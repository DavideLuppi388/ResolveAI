"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import ChatMessage from "@/components/ChatMessage";
import RequireAuth from "@/components/RequireAuth";
import { Alert, inputClass, primaryButton, secondaryButton, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import type { Company, Conversation, Message } from "@/lib/types";

const COMPANY_KEY = "resolveai_company";

function rememberedCompany(): string | null {
  try {
    return window.localStorage.getItem(COMPANY_KEY);
  } catch {
    return null;
  }
}

function ChatView() {
  const [companies, setCompanies] = useState<Company[] | null>(null);
  const [companyId, setCompanyId] = useState<string>("");
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null); // null = nuova conversazione
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  // 1. Aziende tra cui scegliere (solo quelle approvate)
  useEffect(() => {
    api
      .companies()
      .then((list) => {
        setCompanies(list);
        const stored = rememberedCompany();
        setCompanyId(list.find((c) => c.id === stored)?.id ?? list[0]?.id ?? "");
      })
      .catch((e: Error) => {
        setCompanies([]);
        setError(e.message);
      });
  }, []);

  const loadConversations = useCallback(async (id: string) => {
    try {
      setConversations(await api.conversations(id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load the conversations.");
    }
  }, []);

  // 2. Cambio azienda: storico di quell'azienda e conversazione nuova
  useEffect(() => {
    if (!companyId) return;
    try {
      window.localStorage.setItem(COMPANY_KEY, companyId);
    } catch {
      /* non essenziale */
    }
    setActiveId(null);
    setMessages([]);
    setError(null);
    setConversations([]);
    loadConversations(companyId);
  }, [companyId, loadConversations]);

  // 3. Scorre in fondo quando arrivano messaggi
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  async function openConversation(conversation: Conversation) {
    setError(null);
    setActiveId(conversation.id);
    try {
      setMessages(await api.messages(conversation.id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load the conversation.");
    }
  }

  function newConversation() {
    setActiveId(null);
    setMessages([]);
    setError(null);
  }

  async function send() {
    const text = input.trim();
    if (!text || !companyId || sending) return;

    setError(null);
    setSending(true);
    setInput("");
    const now = new Date().toISOString();
    // Mostra subito la domanda; la risposta arriva dopo qualche secondo.
    setMessages((prev) => [
      ...prev,
      { id: `tmp-${now}`, role: "user", content: text, citations: null, blocked_by: null, feedback: null, created_at: now },
    ]);

    try {
      const res = await api.chat(companyId, text, activeId);
      setMessages((prev) => [
        ...prev,
        {
          id: res.message_id,
          role: "assistant",
          content: res.answer,
          citations: res.sources,
          blocked_by: res.blocked_by,
          feedback: null,
          created_at: new Date().toISOString(),
        },
      ]);
      if (!activeId) setActiveId(res.conversation_id);
      loadConversations(companyId);
    } catch (e) {
      // La domanda non e' stata salvata: la si toglie e si restituisce il testo al campo.
      setMessages((prev) => prev.filter((m) => !m.id.startsWith("tmp-")));
      setInput(text);
      setError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setSending(false);
    }
  }

  async function onFeedback(message: Message, value: 1 | -1) {
    const next = message.feedback === value ? null : value; // ricliccare toglie il voto
    setMessages((prev) => prev.map((m) => (m.id === message.id ? { ...m, feedback: next } : m)));
    try {
      await api.feedback(message.id, next);
    } catch (e) {
      setMessages((prev) => prev.map((m) => (m.id === message.id ? { ...m, feedback: message.feedback } : m)));
      setError(e instanceof Error ? e.message : "Could not save your feedback.");
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    send();
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  }

  if (companies === null) return <Spinner />;

  if (companies.length === 0) {
    return (
      <div className="mx-auto max-w-lg space-y-3 pt-10 text-center">
        <h1 className="text-xl font-semibold">No company available yet</h1>
        <p className="text-sm text-slate-600">
          Companies appear here once they are approved. You can register yours from the &quot;Register a company&quot;
          page.
        </p>
        {error && <Alert>{error}</Alert>}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Tendina azienda, in alto */}
      <div className="flex flex-wrap items-center gap-3">
        <label htmlFor="company" className="text-sm font-medium text-slate-700">
          Ask questions to
        </label>
        <select
          id="company"
          className={`${inputClass} !w-auto min-w-64`}
          value={companyId}
          onChange={(e) => setCompanyId(e.target.value)}
        >
          {companies.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
      </div>

      <div className="grid gap-4 md:grid-cols-[16rem_1fr]">
        {/* Storico */}
        <aside className="space-y-2">
          <button type="button" onClick={newConversation} className={`${secondaryButton} w-full`}>
            + New conversation
          </button>
          <ul className="max-h-[28rem] space-y-1 overflow-y-auto" aria-label="Conversations">
            {conversations.length === 0 && <li className="px-2 py-1 text-xs text-slate-500">No conversations yet.</li>}
            {conversations.map((c) => (
              <li key={c.id}>
                <button
                  type="button"
                  onClick={() => openConversation(c)}
                  className={`w-full truncate rounded-md px-3 py-2 text-left text-sm ${
                    c.id === activeId ? "bg-indigo-50 font-medium text-indigo-700" : "text-slate-700 hover:bg-slate-100"
                  }`}
                  title={c.title ?? "Conversation"}
                >
                  {c.title ?? "Conversation"}
                </button>
              </li>
            ))}
          </ul>
        </aside>

        {/* Conversazione */}
        <section className="flex h-[32rem] flex-col rounded-lg border border-slate-200 bg-slate-50">
          <div className="flex-1 space-y-3 overflow-y-auto p-4" aria-live="polite">
            {messages.length === 0 && !sending && (
              <p className="pt-16 text-center text-sm text-slate-500">
                Ask a question about {companies.find((c) => c.id === companyId)?.name}.
              </p>
            )}
            {messages.map((m) => (
              <ChatMessage key={m.id} message={m} onFeedback={onFeedback} />
            ))}
            {sending && <p className="text-sm text-slate-500">Thinking...</p>}
            <div ref={bottomRef} />
          </div>

          <form onSubmit={onSubmit} className="space-y-2 border-t border-slate-200 bg-white p-3">
            {error && <Alert>{error}</Alert>}
            <div className="flex gap-2">
              <textarea
                rows={2}
                maxLength={2000}
                className={`${inputClass} resize-none`}
                placeholder="Type your question (Enter to send, Shift+Enter for a new line)"
                aria-label="Your question"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={onKeyDown}
              />
              <button type="submit" disabled={sending || !input.trim()} className={primaryButton}>
                Send
              </button>
            </div>
          </form>
        </section>
      </div>
    </div>
  );
}

export default function ChatPage() {
  return (
    <RequireAuth>
      <ChatView />
    </RequireAuth>
  );
}
