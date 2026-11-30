"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { Spinner } from "@/components/ui";
import { useAuth } from "@/lib/auth";

// Nessun contenuto: smista in base alla sessione.
export default function Home() {
  const { user, loading, offline } = useAuth();
  const router = useRouter();

  useEffect(() => {
    // con il server irraggiungibile si va comunque in chat: li' compare l'avviso
    if (!loading) router.replace(user || offline ? "/chat" : "/login");
  }, [loading, offline, user, router]);

  return <Spinner />;
}
