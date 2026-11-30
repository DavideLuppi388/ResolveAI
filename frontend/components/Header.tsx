"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { useAuth } from "@/lib/auth";

import { secondaryButton } from "./ui";

function NavLink({ href, children }: { href: string; children: string }) {
  const active = usePathname().startsWith(href);
  return (
    <Link
      href={href}
      className={`whitespace-nowrap rounded-md px-3 py-1.5 text-sm font-medium ${
        active ? "bg-indigo-50 text-indigo-700" : "text-slate-600 hover:bg-slate-100"
      }`}
    >
      {children}
    </Link>
  );
}

export default function Header() {
  const { user, myCompanies, logout } = useAuth();
  if (!user) return null;

  return (
    <header className="border-b border-slate-200 bg-white">
      {/* Su schermi stretti la navigazione va su una seconda riga. */}
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <span className="text-lg font-semibold text-indigo-700">ResolveAI</span>
        <nav className="order-last flex w-full flex-wrap items-center gap-1 sm:order-none sm:w-auto">
          <NavLink href="/chat">Chat</NavLink>
          {/* La pagina azienda serve a chi ne gestisce una (o vuole registrarne una). */}
          <NavLink href="/company">{myCompanies.length > 0 ? "My company" : "Register a company"}</NavLink>
          {user.is_superadmin && <NavLink href="/admin">Admin</NavLink>}
        </nav>
        <div className="ml-auto flex items-center gap-3">
          <span className="hidden text-sm text-slate-600 sm:inline">{user.name}</span>
          <button onClick={logout} className={`${secondaryButton} whitespace-nowrap`}>
            Log out
          </button>
        </div>
      </div>
    </header>
  );
}
