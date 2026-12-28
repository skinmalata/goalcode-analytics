import * as React from "react";
import { cn } from "@/lib/utils";

export function Badge({ className, variant = "default", ...props }: React.HTMLAttributes<HTMLSpanElement> & { variant?: "default" | "accent" | "warning" | "muted" }) {
  const variants = {
    default: "bg-navy-700 text-ink-100",
    accent: "bg-pitch-400/15 text-pitch-400 border border-pitch-400/30",
    warning: "bg-amber-500/15 text-amber-300 border border-amber-500/30",
    muted: "bg-navy-900 text-ink-500 border border-navy-700",
  };
  return <span className={cn("inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium", variants[variant], className)} {...props} />;
}
