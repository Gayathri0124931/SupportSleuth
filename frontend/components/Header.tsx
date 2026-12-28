"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { api } from "@/lib/api";
import type { User } from "@/lib/types";

export function Header({ user }: { user: User }) {
  const path = usePathname();
  const router = useRouter();
  const links =
    user.role === "agent"
      ? [
          { href: "/support", label: "Requests" },
          { href: "/results", label: "Test results" },
        ]
      : [];

  async function signOut() {
    await api("/session", undefined, "DELETE");
    router.replace("/");
  }

  return (
    <header className="bar">
      <span className="brand">SupportSleuth</span>
      <nav aria-label="Main">
        {links.map(({ href, label }) => (
          <Link key={href} href={href} aria-current={path === href ? "page" : undefined}>
            {label}
          </Link>
        ))}
      </nav>
      <span className="who">{user.name}</span>
      <button className="quiet" onClick={signOut}>
        Sign out
      </button>
    </header>
  );
}
