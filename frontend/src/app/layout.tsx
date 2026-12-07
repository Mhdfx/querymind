import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import { Providers } from "@/components/Providers";
import { themeInitScript } from "@/lib/theme";
import "./globals.css";

// Fonts are vendored (latin subsets, SIL OFL) so the build works fully offline — no Google Fonts fetch.
const geistSans = localFont({ src: "../fonts/Geist-Variable-latin.woff2", variable: "--font-geist-sans", weight: "100 900", display: "swap" });
const geistMono = localFont({ src: "../fonts/GeistMono-Variable-latin.woff2", variable: "--font-geist-mono", weight: "100 900", display: "swap" });
const instrumentSerif = localFont({ src: "../fonts/InstrumentSerif-Regular-latin.woff2", variable: "--font-instrument-serif", weight: "400", display: "swap" });

export const metadata: Metadata = {
  title: "QueryMind — assistant BI conversationnel",
  description: "Posez vos questions métier en français, anglais ou darija : QueryMind génère le SQL, l'exécute en lecture seule et explique le résultat.",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#fbfaf7" },
    { media: "(prefers-color-scheme: dark)", color: "#14181d" },
  ],
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="fr" suppressHydrationWarning className={`${geistSans.variable} ${geistMono.variable} ${instrumentSerif.variable} h-full antialiased`}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeInitScript }} />
      </head>
      <body className="min-h-full">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
