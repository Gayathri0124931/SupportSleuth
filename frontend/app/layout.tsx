import type { Metadata } from "next";
import type { ReactNode } from "react";
import "@fontsource-variable/anek-latin/wdth.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "AgentOps AI",
  description: "A support agent that looks into the problem before it answers.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
