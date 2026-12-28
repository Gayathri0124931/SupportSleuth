import type { Metadata } from "next";
import type { ReactNode } from "react";
import "@fontsource-variable/anek-latin/wdth.css";
import "./globals.css";

export const metadata: Metadata = {
  title: "SupportSleuth",
  description: "A support agent that looks into the problem before it answers.",
  authors: [{ name: "Atmakuri Sai Gayathri", url: "https://github.com/Gayathri0124931" }],
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
