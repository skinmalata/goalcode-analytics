"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "@/lib/api";
import type { MarketSpec } from "@/types/api";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";

export default function MarketsPage() {
  const [search, setSearch] = useState("");
  const query = useQuery({ queryKey: ["markets"], queryFn: () => apiFetch<MarketSpec[]>("/api/v1/markets") });
  const items = (query.data ?? []).filter((m) =>
    `${m.code} ${m.label} ${m.category}`.toLowerCase().includes(search.toLowerCase())
  );
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold">Market catalogue</h1>
        <p className="mt-1 text-sm text-ink-300">Standardised market definitions and required data. Unsupported markets are never inferred or fabricated.</p>
      </div>
      <div className="w-full max-w-sm space-y-1">
        <Label htmlFor="market-search">Search markets</Label>
        <Input id="market-search" placeholder="Corners, BTTS, 1X2…" value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>
      <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
        {items.map((m) => (
          <Card key={m.code}>
            <CardContent className="space-y-2 pt-5">
              <div className="flex items-center justify-between gap-2">
                <Badge variant="accent">{m.category}</Badge>
                <Badge variant={m.status === "supported" ? "muted" : "warning"}>{m.status}</Badge>
              </div>
              <h2 className="font-medium text-ink-100">{m.label}</h2>
              <p className="text-xs text-ink-500">{m.code}</p>
              <p className="text-xs text-ink-300">Requires: {m.requires.join(", ") || "match result only"}</p>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
