import { Bricolage_Grotesque, Geist, Geist_Mono } from "next/font/google";
import { AppBootstrap } from "@/components/app-bootstrap";
import { DesktopUpdateNotice } from "@/features/desktop-updates/desktop-update-notice";
import { ServiceWorkerManager } from "@/features/pwa/service-worker-manager";
import { THEME_SCRIPT } from "@/lib/theme";

import "./globals.css";

// next/font downloads the fonts at build time and serves them from the bundle,
// so the app needs no font CDN at runtime (offline-first).
const geistSans = Geist({ variable: "--font-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });
const display = Bricolage_Grotesque({ variable: "--font-display", subsets: ["latin"] });

export const metadata = {
  title: "Alfa Calix POS",
  description: "Point of sale and business management",
};

export const viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#12302e" },
    { media: "(prefers-color-scheme: dark)", color: "#0d1a1a" },
  ],
};

export default function RootLayout({ children }) {
  return (
    <html lang="en" suppressHydrationWarning className={`${geistSans.variable} ${geistMono.variable} ${display.variable} h-full antialiased`}>
      <head>
        {/* Applies the saved light/dark choice before the first paint (no flash). */}
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className="min-h-full flex flex-col bg-background text-foreground">
        <AppBootstrap>{children}</AppBootstrap>
        <ServiceWorkerManager />
        <DesktopUpdateNotice />
      </body>
    </html>
  );
}
