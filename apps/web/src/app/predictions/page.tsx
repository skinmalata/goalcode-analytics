"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "@/lib/api";
import type { PredictionList } from "@/types/api";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { formatConfidence, formatKickoff, formatOdds, formatPercent } from "@/lib/utils";

export default function PredictionsPage() {
  const [minProbability, setMinProbability] = useState(0.62);
  const [market, setMarket] = useState("");
  const [publishedOnly, setPublishedOnly] = useState(true);
  const query = useQuery({
    queryKey: ["predictions", minProbability, market, publishedOnly],
    queryFn: () => apiFetch<PredictionList>(
      `/api/v1/predictions?min_probability=${minProbability}&market=${encodeURIComponent(market)}&published_only=${publishedOnly}&limit=100`
    ),
  });
  const items = query.data?.items ?? [];
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold">Predictions</h1>
        <p className="mt-1 text-sm text-ink-300">Published model probabilities with fair odds and calibrated confidence. Statistical estimates only.</p>
      </div>
      <Card>
        <CardContent className="flex flex-wrap items-end gap-4 pt-5">
          <div className="w-48 space-y-1">
            <Label htmlFor="min-prob">Minimum probability: {formatPercent(minProbability, 0)}</Label>
            <Input id="min-prob" type="number" min={0.5} max={0.99} step={0.01} value={minProbability}
              onChange={(e) => setMinProbability(Number(e.target.value) || 0.5)} />
          </div>
          <div className="w-56 space-y-1">
            <Label htmlFor="market-filter">Market code</Label>
            <Input id="market-filter" placeholder="e.g. 1X2_HOME" value={market} onChange={(e) => setMarket(e.target.value)} />
          </div>
          <label className="flex items-center gap-2 text-sm text-ink-300">
            <input type="checkbox" checked={publishedOnly} onChange={(e) => setPublishedOnly(e.target.checked)} className="accent-pitch-400" />
            Published only
          </label>
        </CardContent>
      </Card>

      {query.isLoading ? <p className="text-ink-300">Loading…</p> :
        query.isError ? <p className="text-red-400">Could not load predictions from the API.</p> :
        <Card>
          <CardContent className="overflow-x-auto pt-5">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-navy-700 text-xs uppercase text-ink-500">
                <tr><th className="py-2 pr-4">Fixture</th><th className="py-2 pr-4">Market</th><th className="py-2 pr-4">Selection</th>
                  <th className="py-2 pr-4">Probability</th><th className="py-2 pr-4">Fair odds</th><th className="py-2 pr-4">Confidence</th><th className="py-2">Kickoff</th></tr>
              </thead>
              <tbody>
                {items.map((p) => (
                  <tr key={p.id} className="border-b border-navy-700/60 last:border-0">
                    <td className="py-3 pr-4 text-ink-100">{p.match_label ?? p.fixture_id.slice(0, 8)}</td>
                    <td className="py-3 pr-4"><Badge variant="muted">{p.market}</Badge></td>
                    <td className="py-3 pr-4">{p.selection.replace(/_/g, " ")}</td>
                    <td className="py-3 pr-4 font-semibold text-pitch-400">{formatPercent(p.calibrated_probability)}</td>
                    <td className="py-3 pr-4">{formatOdds(p.fair_odds)}</td>
                    <td className="py-3 pr-4">{formatConfidence(p.confidence_label)}</td>
                    <td className="py-3 text-ink-300">{formatKickoff(p.kickoff_at ?? "")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {items.length === 0 && <p className="py-6 text-center text-ink-300">No predictions match these filters.</p>}
          </CardContent>
        </Card>}
    </div>
  );
}
