import "./globals.css";
import React from "react";

export const metadata = {
  title: "FoodGuard — Food Delivery & AI Complaint Verification",
  description: "Next-generation food delivery with multimodal AI complaint verification and fraud protection.",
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
