"use client";

import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { useAuth } from "@/lib/auth";

import Header from "./Header";
import { Spinner } from "./ui";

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
  const { user, loading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (loading) return;
    if (!user) router.replace("/login");
    else if (superadmin && !user.is_superadmin) router.replace("/chat");
  }, [loading, user, superadmin, router]);

  if (loading || !user || (superadmin && !user.is_superadmin)) return <Spinner />;

  return (
    <>
      <Header />
      <main className="mx-auto max-w-6xl px-4 py-6">{children}</main>
    </>
  );
}
