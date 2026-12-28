"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BarChart3, LayoutGrid, LogIn, LogOut, Shield, Sparkles, Trophy, Layers, ShieldCheck } from "lucide-react";
import { cn } from "@/lib/utils";
import { useAuth } from "./providers";
import { Button } from "./ui/button";

const links = [
  { href: "/", label: "Overview", icon: LayoutGrid },
  { href: "/picks", label: "Proven picks", icon: Sparkles },
  { href: "/strategy", label: "48h strategy", icon: ShieldCheck },
  { href: "/predictions", label: "Predictions", icon: Trophy },
  { href: "/markets", label: "Markets", icon: Layers },
  { href: "/performance", label: "Performance", icon: BarChart3 },
  { href: "/accumulators", label: "Accumulators", icon: Layers },
  { href: "/admin", label: "Admin", icon: Shield },
];

export function SiteHeader() {
  const pathname = usePathname();
  const { user, configured, signOut } = useAuth();
  return (
    <header className="sticky top-0 z-40 border-b border-navy-700 bg-navy-950/95 backdrop-blur">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-3">
        <Link href="/" className="flex items-center gap-2 text-lg font-bold tracking-tight text-ink-100">
          <span className="h-3 w-3 rounded-full bg-pitch-400 shadow-[0_0_16px_#19c37d]" />
          GoalCode<span className="text-pitch-400">Analytics</span>
        </Link>
        <nav className="flex flex-wrap items-center gap-1" aria-label="Main navigation">
          {links.map(({ href, label, icon: Icon }) => (
            <Link
              key={href}
              href={href}
              className={cn("flex items-center gap-1.5 rounded-md px-3 py-2 text-sm transition-colors",
                pathname === href ? "bg-navy-800 text-pitch-400" : "text-ink-300 hover:text-ink-100")}
            >
              <Icon className="h-4 w-4" aria-hidden="true" />
              {label}
            </Link>
          ))}
        </nav>
        <div className="flex items-center gap-2">
          {configured && user ? (
            <Button variant="outline" size="sm" onClick={() => void signOut()}>
              <LogOut className="h-4 w-4" /> Sign out
            </Button>
          ) : (
            <Button asChild variant="outline" size="sm">
              <Link href="/login"><LogIn className="h-4 w-4" /> Sign in</Link>
            </Button>
          )}
        </div>
      </div>
    </header>
  );
}
