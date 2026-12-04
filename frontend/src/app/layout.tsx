import "./globals.css";
import React from "react";
import { Bricolage_Grotesque, Schibsted_Grotesk, Martian_Mono } from "next/font/google";

// Three faces, loaded through next/font so they are self-hosted and served
// from our own origin. That matters twice over: no layout shift while a
// webfont arrives, and no request to a third party carrying a visitor's IP
// address on a page that has not asked them for anything.
//
// Bricolage is the display face. It is deliberately odd at large sizes, which
// is the point: a system face or Inter in a headline is the single clearest
// tell that nobody chose the type.
const bricolage = Bricolage_Grotesque({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-bricolage",
});

const schibsted = Schibsted_Grotesk({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-schibsted",
});

// Reserved for identifiers, timestamps and measured figures, where tabular
// digits make columns line up. Never for labels or captions.
const martian = Martian_Mono({
  subsets: ["latin"],
  display: "swap",
  weight: ["400", "600"],
  variable: "--font-martian",
});

// The favicon is not declared here: Next.js App Router picks up
// `src/app/icon.svg` automatically and emits the <link rel="icon"> itself.
export const metadata = {
  title: "ClaimWard — Evidence-based delivery claim adjudication",
  description:
    "ClaimWard adjudicates delivery claims against an unbroken chain of custody, so a complaint photograph is never judged in isolation.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html
      lang="en"
      className={`${bricolage.variable} ${schibsted.variable} ${martian.variable}`}
    >
      <body className="min-h-screen flex flex-col bg-paper font-body text-ink antialiased">
        {children}
      </body>
    </html>
  );
}
