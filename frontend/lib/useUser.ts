"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { User } from "@/lib/types";

/** The signed-in user. Sends everybody else to the page they are allowed to see.
 *  This is for convenience only: FastAPI checks every request itself. */
export function useUser(role: User["role"]): User | null {
  const [user, setUser] = useState<User | null>(null);
  const router = useRouter();
  useEffect(() => {
    api<User>("/auth/me")
      .then((me) => {
        if (me.role === role) setUser(me);
        else router.replace(me.role === "agent" ? "/support" : "/chat");
      })
      .catch(() => router.replace("/"));
  }, [role, router]);
  return user;
}
