import "./globals.css";
import React from "react";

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
    <html lang="en">
      <body className="min-h-screen flex flex-col bg-cream-white text-text-primary antialiased">
        {children}
      </body>
    </html>
  );
}
