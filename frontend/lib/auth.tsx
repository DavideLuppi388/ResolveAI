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

import { api, setUnauthorizedHandler, tokenStore } from "./api";
import type { Company, User } from "./types";

interface AuthContextValue {
  user: User | null;
  loading: boolean; // true finche' non sappiamo se c'e' una sessione valida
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

  const refreshCompanies = useCallback(async () => {
    try {
      const companies = await api.myCompanies();
      setMyCompanies(companies);
      return companies;
    } catch {
      setMyCompanies([]);
      return [];
    }
  }, []);

  const logout = useCallback(() => {
    tokenStore.clear();
    setUser(null);
    setMyCompanies([]);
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
        await refreshCompanies();
      } catch {
        tokenStore.clear();
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    restore();
    return () => {
      cancelled = true;
    };
  }, [refreshCompanies]);

  const login = useCallback(
    async (email: string, password: string) => {
      const { access_token } = await api.login(email, password);
      tokenStore.set(access_token);
      setUser(await api.me());
      await refreshCompanies();
    },
    [refreshCompanies],
  );

  const value = useMemo(
    () => ({ user, loading, myCompanies, login, logout, refreshCompanies }),
    [user, loading, myCompanies, login, logout, refreshCompanies],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
