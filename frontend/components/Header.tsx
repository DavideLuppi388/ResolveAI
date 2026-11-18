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
      className={`rounded-md px-3 py-1.5 text-sm font-medium ${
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
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3">
        <div className="flex items-center gap-4">
          <span className="text-lg font-semibold text-indigo-700">ResolveAI</span>
          <nav className="flex items-center gap-1">
            <NavLink href="/chat">Chat</NavLink>
            {/* La pagina azienda serve a chi ne gestisce una (o vuole registrarne una). */}
            <NavLink href="/company">{myCompanies.length > 0 ? "My company" : "Register a company"}</NavLink>
            {user.is_superadmin && <NavLink href="/admin">Admin</NavLink>}
          </nav>
        </div>
        <div className="flex items-center gap-3">
          <span className="hidden text-sm text-slate-600 sm:inline">{user.name}</span>
          <button onClick={logout} className={secondaryButton}>
            Log out
          </button>
        </div>
      </div>
    </header>
  );
}
