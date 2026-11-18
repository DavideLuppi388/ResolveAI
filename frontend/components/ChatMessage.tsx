"use client";

import type { Message } from "@/lib/types";

export default function ChatMessage({
  message,
  onFeedback,
}: {
  message: Message;
  onFeedback?: (message: Message, value: 1 | -1) => void;
}) {
  const isUser = message.role === "user";
  const blocked = message.blocked_by !== null;
  const sources = message.citations ?? [];

  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm shadow-sm ${
          isUser
            ? "bg-indigo-600 text-white"
            : blocked
              ? "border border-amber-200 bg-amber-50 text-amber-900"
              : "border border-slate-200 bg-white text-slate-900"
        }`}
      >
        <p className="whitespace-pre-wrap break-words">{message.content}</p>

        {!isUser && sources.length > 0 && (
          <div className="mt-2 border-t border-slate-100 pt-2 text-xs text-slate-500">
            <p className="mb-1 font-medium text-slate-600">Sources</p>
            <ul className="space-y-0.5">
              {sources.map((s) => (
                <li key={`${s.index}-${s.doc_name}-${s.chunk_index}`}>
                  [{s.index}] {s.doc_name}
                  {s.page ? `, p.${s.page}` : ""}
                </li>
              ))}
            </ul>
          </div>
        )}

        {!isUser && !blocked && onFeedback && (
          <div className="mt-2 flex gap-1">
            {([1, -1] as const).map((value) => {
              const selected = message.feedback === value;
              return (
                <button
                  key={value}
                  type="button"
                  onClick={() => onFeedback(message, value)}
                  aria-pressed={selected}
                  aria-label={value === 1 ? "Helpful answer" : "Unhelpful answer"}
                  title={value === 1 ? "Helpful" : "Not helpful"}
                  className={`rounded-md border px-2 py-0.5 text-xs ${
                    selected
                      ? "border-indigo-300 bg-indigo-50 text-indigo-700"
                      : "border-slate-200 text-slate-500 hover:bg-slate-50"
                  }`}
                >
                  {value === 1 ? "👍" : "👎"}
                </button>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
