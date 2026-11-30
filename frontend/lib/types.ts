// Tipi delle risposte dell'API (backend/app/models/*.py)

export type CompanyRole = "admin" | "editor";

export interface User {
  id: string;
  email: string;
  name: string;
  is_superadmin: boolean;
  created_at: string;
}

export interface Company {
  id: string;
  slug: string;
  name: string;
  language: string;
  is_active: boolean; // false = in attesa di approvazione
  my_role: CompanyRole | null;
}

// Una riga della pagina admin: azienda + numeri di utilizzo
export interface AdminCompany {
  id: string;
  slug: string;
  name: string;
  language: string;
  is_active: boolean;
  created_at: string;
  admins: string[];
  documents: number;
  documents_ready: number;
  documents_failed: number;
  chunks: number;
  staff: number;
  users: number; // utenti distinti che hanno fatto almeno una conversazione
  conversations: number;
  messages: number;
  thumbs_up: number;
  thumbs_down: number;
  last_activity: string | null;
}

export type DocumentStatus = "pending" | "processing" | "ready" | "failed";

export interface DocumentItem {
  id: string;
  name: string;
  source_type: "document" | "faq";
  doc_type: string;
  language: string;
  doc_date: string;
  original_filename: string;
  status: DocumentStatus;
  error: string | null;
  chunk_count: number;
  created_at: string;
  updated_at: string;
}

export interface Source {
  index: number;
  doc_name: string;
  source_type: string | null;
  doc_type: string | null;
  category: string | null;
  page: number | null;
  chunk_index: number | null;
  score: number | null;
}

export interface ChatResponse {
  conversation_id: string;
  message_id: string;
  answer: string;
  sources: Source[];
  blocked_by: string | null;
}

export interface Conversation {
  id: string;
  company_id: string;
  title: string | null;
  escalated: boolean;
  created_at: string;
  updated_at: string;
}

export interface Message {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  citations: Source[] | null;
  blocked_by: string | null;
  feedback: number | null; // 1 = su, -1 = giu'
  created_at: string;
}
