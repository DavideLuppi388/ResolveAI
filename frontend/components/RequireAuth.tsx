"use client";

import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { useAuth } from "@/lib/auth";

import Header from "./Header";
import { Alert, secondaryButton, Spinner } from "./ui";

/**
 * Racchiude le pagine riservate: senza sessione manda al login, aggiunge l'header.
 * E' solo comodita' di navigazione: i permessi veri li controlla sempre l'API.
 */
export default function RequireAuth({
  children,
  superadmin = false,
}: {
  children: ReactNode;
  superadmin?: boolean;
}) {
  const { user, loading, offline, retry, logout } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (loading || (offline && !user)) return;
    if (!user) router.replace("/login");
    else if (superadmin && !user.is_superadmin) router.replace("/chat");
  }, [loading, offline, user, superadmin, router]);

  if (offline && !user) {
    return (
      <div className="mx-auto max-w-md space-y-4 px-4 pt-20 text-center">
        <Alert>Cannot reach the server. You are still signed in: we will keep trying.</Alert>
        <div className="flex justify-center gap-2">
          <button type="button" onClick={retry} className={secondaryButton}>
            Try again
          </button>
          <button type="button" onClick={logout} className={secondaryButton}>
            Log out
          </button>
        </div>
      </div>
    );
  }
  if (loading || !user || (superadmin && !user.is_superadmin)) return <Spinner />;

  return (
    <>
      <Header />
      <main className="mx-auto max-w-6xl px-4 py-6">{children}</main>
    </>
  );
}
