"use client";

import { useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { api, ApiError, setUnauthorizedHandler, tokenStore } from "./api";
import type { Company, User } from "./types";

interface AuthContextValue {
  user: User | null;
  loading: boolean; // true finche' non sappiamo se c'e' una sessione valida
  offline: boolean; // c'e' una sessione salvata ma il server non risponde
  retry: () => void; // riprova a ripristinare la sessione
  myCompanies: Company[]; // aziende gestite dall'utente (anche in attesa di approvazione)
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  refreshCompanies: () => Promise<Company[]>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [myCompanies, setMyCompanies] = useState<Company[]>([]);
  const [offline, setOffline] = useState(false);
  const [attempt, setAttempt] = useState(0); // cambiandolo si ripete il ripristino della sessione

  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  const refreshCompanies = useCallback(async () => {
    try {
      const companies = await api.myCompanies();
      setMyCompanies(companies);
      return companies;
    } catch {
      // Errore temporaneo: si tiene l'elenco che c'era (altrimenti sembrerebbe di non avere aziende).
      return [];
    }
  }, []);

  const logout = useCallback(() => {
    tokenStore.clear();
    setUser(null);
    setMyCompanies([]);
    setOffline(false);
    router.replace("/login");
  }, [router]);

  // Token scaduto o non valido mentre si usa l'app: si torna al login.
  useEffect(() => {
    setUnauthorizedHandler(logout);
    return () => setUnauthorizedHandler(null);
  }, [logout]);

  // All'avvio: se c'e' un token, lo si verifica con /auth/me.
  useEffect(() => {
    let cancelled = false;
    async function restore() {
      if (!tokenStore.get()) {
        setLoading(false);
        return;
      }
      try {
        const me = await api.me();
        if (cancelled) return;
        setUser(me);
        setOffline(false);
        await refreshCompanies();
      } catch (e) {
        if (cancelled) return;
        // Si esce solo se il token non e' piu' valido: un server spento o in errore non disconnette.
        if (e instanceof ApiError && e.status === 401) tokenStore.clear();
        else setOffline(true);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    restore();
    return () => {
      cancelled = true;
    };
  }, [refreshCompanies, attempt]);

  // Server irraggiungibile: si riprova da soli ogni 5 secondi.
  useEffect(() => {
    if (!offline) return;
    const timer = setInterval(retry, 5000);
    return () => clearInterval(timer);
  }, [offline, retry]);

  const login = useCallback(
    async (email: string, password: string) => {
      const { access_token } = await api.login(email, password);
      tokenStore.set(access_token);
      setUser(await api.me());
      setOffline(false);
      await refreshCompanies();
    },
    [refreshCompanies],
  );

  const value = useMemo(
    () => ({ user, loading, offline, retry, myCompanies, login, logout, refreshCompanies }),
    [user, loading, offline, retry, myCompanies, login, logout, refreshCompanies],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
