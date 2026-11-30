import type {
  AdminCompany,
  ChatResponse,
  Company,
  Conversation,
  DocumentItem,
  Message,
  User,
} from "./types";

const BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const TOKEN_KEY = "resolveai_token";

// --------------------------------------------------------------------------- token
// Il token sta in localStorage: semplice per questa versione. In produzione conviene un
// cookie httpOnly (via proxy Next) perche' localStorage e' leggibile da uno script iniettato.
export const tokenStore = {
  get(): string | null {
    try {
      return typeof window === "undefined" ? null : window.localStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  },
  set(token: string) {
    try {
      window.localStorage.setItem(TOKEN_KEY, token);
    } catch {
      /* storage non disponibile: la sessione dura finche' la pagina e' aperta */
    }
  },
  clear() {
    try {
      window.localStorage.removeItem(TOKEN_KEY);
    } catch {
      /* niente da fare */
    }
  },
};

// Chiamato quando l'API risponde 401 con un token presente (scaduto o non valido).
let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(handler: (() => void) | null) {
  onUnauthorized = handler;
}

// --------------------------------------------------------------------------- errori
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

// FastAPI risponde {detail: "testo"} oppure {detail: [{loc, msg}, ...]} per la validazione.
function errorMessage(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => {
        const field = Array.isArray(d?.loc) ? d.loc[d.loc.length - 1] : null;
        return field ? `${field}: ${d?.msg}` : String(d?.msg ?? "Invalid value");
      })
      .join(". ");
  }
  return `Request failed (${status}).`;
}

interface RequestOptions {
  method?: string;
  json?: unknown;
  form?: Record<string, string>; // application/x-www-form-urlencoded (solo il login)
  body?: FormData; // multipart (upload)
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = {};
  const token = tokenStore.get();
  if (token) headers.Authorization = `Bearer ${token}`;

  let body: BodyInit | undefined;
  if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.json);
  } else if (options.form) {
    headers["Content-Type"] = "application/x-www-form-urlencoded";
    body = new URLSearchParams(options.form).toString();
  } else if (options.body) {
    body = options.body; // il browser imposta da solo il boundary multipart
  }

  let response: Response;
  try {
    response = await fetch(`${BASE_URL}${path}`, { method: options.method ?? "GET", headers, body });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Is the API running?");
  }

  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);

  if (!response.ok) {
    if (response.status === 401 && token && onUnauthorized) onUnauthorized();
    throw new ApiError(response.status, errorMessage(data, response.status));
  }
  return data as T;
}

// --------------------------------------------------------------------------- endpoint
export const api = {
  // auth
  register: (email: string, password: string, name: string) =>
    request<User>("/auth/register", { method: "POST", json: { email, password, name } }),
  login: (email: string, password: string) =>
    request<{ access_token: string }>("/auth/login", {
      method: "POST",
      form: { username: email, password },
    }),
  me: () => request<User>("/auth/me"),

  // aziende
  companies: () => request<Company[]>("/companies"),
  myCompanies: () => request<Company[]>("/companies/mine"),
  // L'ID (slug) lo genera l'API dal nome.
  createCompany: (name: string, language: string) =>
    request<Company>("/companies", { method: "POST", json: { name, language } }),
  adminCompanies: () => request<AdminCompany[]>("/admin/companies"),
  approveCompany: (id: string) =>
    request<Company>(`/admin/companies/${id}/approve`, { method: "POST" }),
  // Cancella l'azienda con tutti i suoi dati (serve anche a rifiutare una registrazione).
  deleteCompany: (id: string) => request<void>(`/admin/companies/${id}`, { method: "DELETE" }),

  // chat
  chat: (companyId: string, message: string, conversationId: string | null) =>
    request<ChatResponse>(`/companies/${companyId}/chat`, {
      method: "POST",
      json: { message, conversation_id: conversationId },
    }),
  conversations: (companyId: string) =>
    request<Conversation[]>(`/conversations?company_id=${companyId}`),
  messages: (conversationId: string) =>
    request<Message[]>(`/conversations/${conversationId}/messages`),
  feedback: (messageId: string, feedback: 1 | -1 | null) =>
    request<Message>(`/messages/${messageId}/feedback`, { method: "POST", json: { feedback } }),

  // documenti
  documents: (companyId: string) => request<DocumentItem[]>(`/companies/${companyId}/documents`),
  uploadDocument: (companyId: string, form: FormData) =>
    request<DocumentItem>(`/companies/${companyId}/documents`, { method: "POST", body: form }),
  reindexDocument: (companyId: string, documentId: string) =>
    request<DocumentItem>(`/companies/${companyId}/documents/${documentId}/reindex`, {
      method: "POST",
    }),
  deleteDocument: (companyId: string, documentId: string) =>
    request<void>(`/companies/${companyId}/documents/${documentId}`, { method: "DELETE" }),
};
