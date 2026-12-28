"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, RefreshCw, ShieldCheck } from "lucide-react";
import { apiFetch } from "@/lib/api";
import type { StrategyPicksOut, StrategyStatus } from "@/types/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatOdds, formatPercent } from "@/lib/utils";

export default function StrategyPage() {
  const queryClient = useQueryClient();
  const [message, setMessage] = useState<string | null>(null);
  const status = useQuery({ queryKey: ["strategy-status"], queryFn: () => apiFetch<StrategyStatus>("/api/v1/strategy/status") });
  const picks = useQuery({ queryKey: ["strategy-picks"], queryFn: () => apiFetch<StrategyPicksOut>("/api/v1/strategy/picks") });
  const run = useMutation({
    mutationFn: (refresh: boolean) => apiFetch<StrategyPicksOut>("/api/v1/strategy/run", {
      method: "POST", body: JSON.stringify({ refresh }),
    }),
    onSuccess: (data) => {
      setMessage(data.halted_reason ?? `Strategy completed: ${data.picks.length} qualified picks selected`);
      queryClient.invalidateQueries({ queryKey: ["strategy-status"] });
      queryClient.invalidateQueries({ queryKey: ["strategy-picks"] });
    },
    onError: () => setMessage("Strategy run failed. Admin permissions are required."),
  });
  const pool = status.data?.pool;
  const guards = status.data?.guards;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold">Fail-safe 48-hour strategy</h1>
          <p className="mt-1 max-w-3xl text-sm text-ink-300">
            A rolling 48-hour football + basketball pool is refreshed to ensure qualified matches are available. Selection standards are never relaxed to fill the slate: if the pool lacks significant head-to-head or recent-form evidence at 3–5 odds, the strategy halts and reports why.
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => run.mutate(true)} disabled={run.isPending}>
            <RefreshCw className="mr-2 h-4 w-4" /> Refresh &amp; run
          </Button>
          <Button onClick={() => run.mutate(false)} disabled={run.isPending}>Run strategy</Button>
        </div>
      </div>
      {message && <div className="rounded-lg border border-navy-700 bg-navy-900 p-3 text-sm text-ink-200">{message}</div>}
      {pool && guards && (
        <div className="grid gap-4 md:grid-cols-4">
          <Card><CardContent className="pt-5">
            <p className="text-xs text-ink-500">Pool horizon</p>
            <p className="text-2xl font-bold">{pool.horizon_hours}h</p>
            <p className="text-xs text-ink-400">{pool.football_fixtures} football · {pool.basketball_fixtures} basketball</p>
          </CardContent></Card>
          <Card><CardContent className="pt-5">
            <p className="text-xs text-ink-500">Qualified matches</p>
            <p className="text-2xl font-bold text-pitch-400">{pool.qualified_fixtures}</p>
            <p className="text-xs text-ink-400">of {pool.total_fixtures} in pool · {pool.qualified_picks} picks</p>
          </CardContent></Card>
          <Card><CardContent className="pt-5">
            <p className="text-xs text-ink-500">Pool health</p>
            <Badge variant={pool.status === "healthy" ? "accent" : "warning"}>{pool.status}</Badge>
            <p className="mt-2 text-xs text-ink-400">{pool.reason}</p>
          </CardContent></Card>
          <Card><CardContent className="pt-5">
            <p className="text-xs text-ink-500">Guards</p>
            <p className="flex items-center gap-1 text-lg font-semibold">
              {guards.is_active ? <ShieldCheck className="h-5 w-5 text-pitch-400" /> : <AlertTriangle className="h-5 w-5 text-amber-400" />}
              {guards.is_active ? "Active" : "Halted"}
            </p>
            <p className="text-xs text-ink-400">p ≤ {guards.max_p_value} · Wilson ≥ {formatPercent(guards.min_wilson_lower, 0)} · {guards.target_odds_min}–{guards.target_odds_max} odds</p>
          </CardContent></Card>
        </div>
      )}
      <Card>
        <CardHeader><CardTitle>Selected qualified picks</CardTitle></CardHeader>
        <CardContent className="space-y-3">
          {picks.data?.picks.map((p) => (
            <div key={`${p.sport}-${p.fixture_id}-${p.market}`} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-navy-700 bg-navy-900/60 p-3">
              <div>
                <div className="flex items-center gap-2">
                  <Badge variant="accent">{p.sport}</Badge>
                  <Badge variant="muted">{p.selection_family?.replace(/_/g, " ") ?? p.market}</Badge>
                </div>
                {p.match_label && <p className="mt-1 text-sm font-semibold">{p.match_label}</p>}
                {p.competition && <p className="text-xs text-ink-500">{p.competition}{p.kickoff_at ? ` · ${new Date(p.kickoff_at).toLocaleString()}` : ""}</p>}
                <p className="mt-1 text-sm font-semibold">{p.market} — {p.selection.replace(/_/g, " ")}</p>
                <p className="text-xs text-ink-500">{p.evidence_detail.reason}</p>
              </div>
              <div className="text-right">
                <p className="text-2xl font-bold text-pitch-400">{formatOdds(p.fair_odds)}</p>
                <p className="text-xs text-ink-500"><CheckCircle2 className="mr-1 inline h-3 w-3" />{p.evidence_sources.join(" + ")}</p>
              </div>
            </div>
          ))}
          {picks.data?.halted_reason && (
            <p className="flex items-center gap-2 text-sm text-amber-400"><AlertTriangle className="h-4 w-4" /> {picks.data.halted_reason}</p>
          )}
          {!picks.data?.picks.length && !picks.data?.halted_reason && <p className="text-sm text-ink-400">No strategy run yet.</p>}
        </CardContent>
      </Card>
      {picks.data?.rejection_ledger.length ? (
        <Card>
          <CardHeader><CardTitle>Rejection ledger (never silently dropped)</CardTitle></CardHeader>
          <CardContent className="max-h-64 space-y-1 overflow-y-auto text-xs text-ink-400">
            {picks.data.rejection_ledger.map((entry, idx) => (
              <p key={idx}><span className="text-ink-300">{entry.sport ?? "system"}</span> {entry.market ?? ""}: {entry.reason}</p>
            ))}
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}
