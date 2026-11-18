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

export interface PendingCompany extends Company {
  admins: string[];
  created_at: string;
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
