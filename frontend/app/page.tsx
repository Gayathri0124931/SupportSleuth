"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";
import { api } from "@/lib/api";
import type { User } from "@/lib/types";

// Simulated accounts that exist only in the demo data.
const DEMO_PASSWORD = "demo-pass-123";
const DEMO = [
  { email: "asha@example.com", label: "Try it as Asha, a customer" },
  { email: "agent@example.com", label: "Try it as Meera, support staff" },
];

export default function SignIn() {
  const router = useRouter();
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function enter(path: string, body: object) {
    setBusy(true);
    setError("");
    try {
      const user = await api<User>(path, body);
      router.push(user.role === "agent" ? "/support" : "/chat");
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    enter(creating ? "/register" : "/session", fields);
  }

  return (
    <main className="signin">
      <section className="signin-intro">
        <p className="brand">SupportSleuth</p>
        <h1>Support that checks the records before it answers.</h1>
        <p>
          Ask about a payment, an order or a refund. The agent looks it up, does what the rules allow, and
          shows you what it found. Refunds always wait for a person.
        </p>
        <div className="demo">
          {DEMO.map(({ email, label }) => (
            <button key={email} disabled={busy} onClick={() => enter("/session", { email, password: DEMO_PASSWORD })}>
              {label}
            </button>
          ))}
          <p>
            The shop, its customers and their payments are simulated. Made by{" "}
            <a href="https://github.com/Gayathri0124931">Atmakuri Sai Gayathri</a>.
          </p>
        </div>
      </section>
      <form onSubmit={submit}>
        <h2>{creating ? "Create an account" : "Sign in"}</h2>
        {creating && (
          <label>
            Name
            <input name="name" autoComplete="name" required maxLength={100} />
          </label>
        )}
        <label>
          Email
          <input name="email" type="email" autoComplete="email" required />
        </label>
        <label>
          Password
          <input
            name="password"
            type="password"
            autoComplete={creating ? "new-password" : "current-password"}
            minLength={creating ? 8 : undefined}
            required
          />
          {creating && <small>At least 8 characters</small>}
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button className="primary" disabled={busy}>
          {creating ? "Create account" : "Sign in"}
        </button>
        <button type="button" className="quiet" onClick={() => setCreating(!creating)}>
          {creating ? "I already have an account" : "Create an account"}
        </button>
      </form>
    </main>
  );
}
