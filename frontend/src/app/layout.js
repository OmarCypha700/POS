import { Geist, Geist_Mono } from "next/font/google";
import { AppBootstrap } from "@/components/app-bootstrap";
import { ServiceWorkerManager } from "@/features/pwa/service-worker-manager";

import "./globals.css";

// next/font downloads the fonts at build time and serves them from the bundle,
// so the app needs no font CDN at runtime (offline-first).
const geistSans = Geist({ variable: "--font-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata = {
  title: "Alfa Calix POS",
  description: "Point of sale and business management",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col bg-background text-foreground">
        <AppBootstrap>{children}</AppBootstrap>
        <ServiceWorkerManager />
      </body>
    </html>
  );
}
