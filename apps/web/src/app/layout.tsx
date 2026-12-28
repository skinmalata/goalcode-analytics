import type { Metadata, Viewport } from "next";
import "./globals.css";
import { Providers } from "@/components/providers";
import { SiteHeader } from "@/components/site-header";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000"),
  title: { default: "GoalCode Analytics | Statistical Football Predictions", template: "%s | GoalCode Analytics" },
  description: "Independent, evidence-based football predictions, market probabilities and transparent model performance. Statistical estimates, not guarantees.",
  keywords: ["football predictions", "xG", "Dixon-Coles", "Poisson", "expected goals", "match analytics"],
  openGraph: {
    title: "GoalCode Analytics",
    description: "Transparent statistical football predictions and performance tracking.",
    type: "website",
  },
  robots: { index: true, follow: true },
};

export const viewport: Viewport = { themeColor: "#07131b" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className="dark">
      <body>
        <Providers>
          <SiteHeader />
          <main className="mx-auto max-w-7xl px-4 py-8">{children}</main>
          <footer className="mx-auto max-w-7xl px-4 py-10 text-xs text-ink-500">
            GoalCode Analytics — independent statistical modelling. Predictions are probabilities, not certainties. No guaranteed outcomes or automated betting.
          </footer>
        </Providers>
      </body>
    </html>
  );
}
