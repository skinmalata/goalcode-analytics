import type { Metadata } from "next";
import "./styles.css";

export const metadata: Metadata = {
  title: "Sporty Builder | GoalCode",
  description: "Build a SportyBet booking code from evidence-qualified selections in the rolling 48-hour pool.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
