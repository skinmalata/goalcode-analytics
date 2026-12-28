"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Activity, ArrowRight, ShieldCheck, Sparkles, Target } from "lucide-react";
import { apiFetch } from "@/lib/api";
import type { PredictionList } from "@/types/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatConfidence, formatKickoff, formatOdds, formatPercent } from "@/lib/utils";

export default function HomePage() {
  const health = useQuery({ queryKey: ["health"], queryFn: () => apiFetch<{ status: string; database: string }>("/api/v1/health") });
  const predictions = useQuery({
    queryKey: ["predictions", "featured"],
    queryFn: () => apiFetch<PredictionList>("/api/v1/predictions?published_only=true&evidence_only=true&target_odds_min=3&target_odds_max=5&limit=6"),
  });
  return (
    <div className="space-y-10">
      <section className="relative overflow-hidden rounded-2xl border border-navy-700 bg-gradient-to-br from-navy-800 to-navy-950 p-8 md:p-12">
        <Badge variant="accent" className="mb-4"><Sparkles className="mr-1 h-3 w-3" /> Evidence-based football + basketball analytics</Badge>
        <h1 className="max-w-3xl text-4xl font-bold tracking-tight text-ink-100 md:text-5xl">
          Clear probabilities from transparent statistical models.
        </h1>
        <p className="mt-4 max-w-2xl text-ink-300">
          GoalCode combines expected goals, Poisson and Dixon-Coles score modelling (football) and points distributions (basketball) with head-to-head and recent-form significance tests across a rolling 48-hour pool, publishing only statistically supported selections at 3–5 fair odds.
        </p>
        <div className="mt-6 flex flex-wrap gap-3">
          <Button asChild><Link href="/strategy">48-hour strategy <ArrowRight className="h-4 w-4" /></Link></Button>
          <Button asChild variant="outline"><Link href="/picks">See proven picks</Link></Button>
          <Button asChild variant="outline"><Link href="/performance">Model performance</Link></Button>
        </div>
      </section>

      <section className="grid gap-4 md:grid-cols-3">
        <Card><CardHeader><CardTitle className="flex items-center gap-2"><Target className="h-5 w-5 text-pitch-400" /> Statistical core</CardTitle></CardHeader>
          <CardContent className="text-sm text-ink-300">xG-based attacking and defensive strength, Dixon-Coles low-score adjustment, basketball points distributions, negative-binomial corners and cards, chronological calibration holdout.</CardContent></Card>
        <Card><CardHeader><CardTitle className="flex items-center gap-2"><ShieldCheck className="h-5 w-5 text-pitch-400" /> No fabricated data</CardTitle></CardHeader>
          <CardContent className="text-sm text-ink-300">Unsupported markets are declared explicitly. Every published selection stores its model version and feature snapshot for reproducibility.</CardContent></Card>
        <Card><CardHeader><CardTitle className="flex items-center gap-2"><Activity className="h-5 w-5 text-pitch-400" /> Graded in public</CardTitle></CardHeader>
          <CardContent className="text-sm text-ink-300">Settled results feed Brier score, log loss, calibration and ROI reporting. Confidence is discounted when calibration is insufficient.</CardContent></Card>
      </section>

      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-2xl font-semibold">Latest evidence-backed picks (3–5 odds)</h2>
          <Link href="/picks" className="text-sm text-pitch-400 hover:underline">View all</Link>
          <div className="flex items-center gap-2 text-xs text-ink-300">
            <span className={`h-2 w-2 rounded-full ${health.data?.status === "ok" ? "bg-pitch-400" : "bg-amber-400"}`} />
            {health.data?.status === "ok" ? "API online" : health.isError ? "API offline" : "Checking API"}
          </div>
        </div>
        {predictions.isLoading ? <p className="text-ink-300">Loading predictions…</p> :
          predictions.data?.items.length ? (
            <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
              {predictions.data.items.map((p) => (
                <Card key={p.id}>
                  <CardContent className="space-y-2 pt-5">
                    <div className="flex items-center justify-between gap-2">
                      <Badge variant="accent">{p.market.replace(/_/g, " ")}</Badge>
                      <span className="text-xs text-ink-500">{formatKickoff(p.kickoff_at ?? "")}</span>
                    </div>
                    <p className="font-medium text-ink-100">{p.match_label ?? p.fixture_id.slice(0, 8)} — {p.selection.replace(/_/g, " ")}</p>
                    <div className="flex items-baseline justify-between">
                      <span className="text-2xl font-bold text-pitch-400">{formatPercent(p.calibrated_probability)}</span>
                      <span className="text-xs text-ink-300">Fair odds {formatOdds(p.fair_odds)} · {formatConfidence(p.confidence_label)}</span>
                    </div>
                  </CardContent>
                </Card>
              ))}
            </div>
          ) : (
            <Card><CardContent className="pt-5 text-sm text-ink-300">No published predictions yet. Run ingestion and the prediction pipeline from the admin console.</CardContent></Card>
          )}
      </section>
    </div>
  );
}
