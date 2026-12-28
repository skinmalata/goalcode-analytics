"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Info } from "lucide-react";
import { apiFetch } from "@/lib/api";
import type { PredictionList } from "@/types/api";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { Label } from "@/components/ui/input";
import { formatKickoff, formatOdds, formatPercent } from "@/lib/utils";

const FAMILIES = [
  { value: "", label: "All proven outcomes" },
  { value: "team_to_score", label: "Team to score" },
  { value: "combo", label: "Combo" },
  { value: "match_goals", label: "Match goals" },
  { value: "winner", label: "Winner (1X2)" },
  { value: "double_chance", label: "Double chance" },
  { value: "dnb", label: "Draw no bet" },
];

function EvidenceRow({ label, sample }: { label: string; sample: PredictionList["items"][number]["evidence_detail"]["h2h"] }) {
  if (!sample) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-ink-300">
      <span className={sample.significant ? "text-pitch-400" : "text-ink-500"}>
        {sample.significant ? <CheckCircle2 className="mr-1 inline h-3.5 w-3.5" /> : null}
        {label}: {sample.hits}/{sample.sample_size} ({formatPercent(sample.hit_rate, 0)})
      </span>
      <span className="text-ink-500">Wilson lower {formatPercent(sample.wilson_lower, 0)} · p={sample.p_value.toFixed(3)}</span>
    </div>
  );
}

export default function PicksPage() {
  const [family, setFamily] = useState("");
  const [minOdds, setMinOdds] = useState(3);
  const [maxOdds, setMaxOdds] = useState(5);
  const params = new URLSearchParams({
    published_only: "true",
    evidence_only: "true",
    target_odds_min: String(minOdds),
    target_odds_max: String(maxOdds),
    limit: "100",
  });
  if (family) params.set("selection_family", family);
  const query = useQuery({
    queryKey: ["picks", family, minOdds, maxOdds],
    queryFn: () => apiFetch<PredictionList>(`/api/v1/predictions?${params.toString()}`),
  });
  const items = query.data?.items ?? [];
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold">Evidence-backed picks</h1>
        <p className="mt-1 max-w-3xl text-sm text-ink-300">
          Only selections with a model fair price between {minOdds} and {maxOdds} and statistically significant head-to-head or recent-form support (one-sided binomial p &lt; 0.05). Probabilities are estimates, not certainties.
        </p>
        <p className="mt-2 text-sm text-ink-400">For the combined football + basketball rolling 48-hour pool and guardrails, see <Link href="/strategy" className="text-pitch-400 hover:underline">Fail-safe 48-hour strategy</Link>.</p>
      </div>
      <Card>
        <CardContent className="flex flex-wrap items-end gap-4 pt-5">
          <div className="space-y-1">
            <Label htmlFor="family">Outcome type</Label>
            <select id="family" value={family} onChange={(e) => setFamily(e.target.value)}
              className="h-10 rounded-md border border-navy-700 bg-navy-900 px-3 text-sm text-ink-100">
              {FAMILIES.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
            </select>
          </div>
          <div className="w-28 space-y-1"><Label htmlFor="min-odds">Min odds</Label>
            <input id="min-odds" type="number" min={1.5} max={maxOdds} step={0.5} value={minOdds}
              onChange={(e) => setMinOdds(Number(e.target.value) || 3)} className="h-10 w-full rounded-md border border-navy-700 bg-navy-900 px-3 text-sm text-ink-100" />
          </div>
          <div className="w-28 space-y-1"><Label htmlFor="max-odds">Max odds</Label>
            <input id="max-odds" type="number" min={minOdds} max={12} step={0.5} value={maxOdds}
              onChange={(e) => setMaxOdds(Number(e.target.value) || 5)} className="h-10 w-full rounded-md border border-navy-700 bg-navy-900 px-3 text-sm text-ink-100" />
          </div>
          <p className="flex items-center gap-1.5 text-xs text-ink-500"><Info className="h-4 w-4" /> Unproven and out-of-band markets are withheld.</p>
        </CardContent>
      </Card>
      {query.isLoading ? <p className="text-ink-300">Loading evidence-backed picks…</p> :
        query.isError ? <p className="text-red-400">Could not load picks from the API.</p> :
        <div className="grid gap-4 md:grid-cols-2">
          {items.map((p) => {
            const fixture = p.fixture;
            return (
              <Card key={p.id}>
                <CardContent className="space-y-3 pt-5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Badge variant="accent">{p.selection_family?.replace(/_/g, " ")}</Badge>
                    <Badge variant="muted">{p.market}</Badge>
                  </div>
                  <div>
                    <p className="font-semibold text-ink-100">
                      {fixture?.home_team ?? "Home"} vs {fixture?.away_team ?? "Away"} — {p.selection.replace(/_/g, " ")}
                    </p>
                    <p className="text-xs text-ink-500">{fixture?.competition} · {formatKickoff(fixture?.kickoff_at ?? "")}</p>
                  </div>
                  <div className="flex items-baseline gap-4">
                    <span className="text-3xl font-bold text-pitch-400">{formatOdds(p.fair_odds)}</span>
                    <span className="text-sm text-ink-300">Model {formatPercent(p.calibrated_probability)}</span>
                  </div>
                  <div className="space-y-1 rounded-lg border border-navy-700 bg-navy-900/60 p-3">
                    <EvidenceRow label="Head-to-head" sample={p.evidence_detail.h2h} />
                    <EvidenceRow label="Recent form" sample={p.evidence_detail.recent_form} />
                    <p className="text-xs text-ink-500">{p.evidence_detail.reason}</p>
                  </div>
                </CardContent>
              </Card>
            );
          })}
          {!items.length && (
            <Card className="md:col-span-2"><CardContent className="pt-5 text-sm text-ink-300">
              No picks currently pass the evidence gate. This is intentional: unproven matches are excluded until statistically supported signals exist.
            </CardContent></Card>
          )}
        </div>}
    </div>
  );
}
