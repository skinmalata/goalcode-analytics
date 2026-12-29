"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiFetch } from "@/lib/api";
import type { AdminDashboard } from "@/types/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/components/providers";

export default function AdminPage() {
  const { user, configured } = useAuth();
  const queryClient = useQueryClient();
  const [message, setMessage] = useState<string | null>(null);
  const dashboard = useQuery({
    queryKey: ["admin", "dashboard"],
    queryFn: () => apiFetch<AdminDashboard>("/api/v1/admin/dashboard", { auth: true }),
    enabled: Boolean(user),
    retry: false,
  });
  const action = useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) =>
      apiFetch<Record<string, unknown>>(path, { method: "POST", auth: true, body }),
    onSuccess: (data) => { setMessage(JSON.stringify(data)); void queryClient.invalidateQueries({ queryKey: ["admin"] }); },
    onError: (err: Error) => setMessage(err.message),
  });
  const pause = useMutation({
    mutationFn: (paused: boolean) => apiFetch(`/api/v1/admin/system/pause?paused=${paused}`, { method: "POST", auth: true }),
    onSuccess: () => { void queryClient.invalidateQueries({ queryKey: ["admin"] }); },
    onError: (err: Error) => setMessage(err.message),
  });

  if (!configured || !user) {
    return <Card><CardContent className="pt-5 text-sm text-ink-300">Sign in with an administrator account to access the control panel.</CardContent></Card>;
  }
  if (dashboard.isLoading) return <p className="text-ink-300">Loading admin dashboard…</p>;
  if (dashboard.isError) return <Card><CardContent className="pt-5 text-sm text-red-400">Administrator access required.</CardContent></Card>;

  const data = dashboard.data;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-3xl font-bold">Admin console</h1>
        <Button variant={data?.emergency_pause ? "default" : "destructive"}
          onClick={() => pause.mutate(!data?.emergency_pause)}>
          {data?.emergency_pause ? "Resume automation" : "Emergency pause"}
        </Button>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[
          { label: "Fixtures", value: data?.fixtures_total },
          { label: "Upcoming", value: data?.upcoming_fixtures },
          { label: "Published predictions", value: data?.published_predictions },
          { label: "Graded", value: data?.graded_predictions },
        ].map((s) => (
          <Card key={s.label}><CardContent className="pt-5">
            <p className="text-xs uppercase text-ink-500">{s.label}</p>
            <p className="mt-1 text-3xl font-bold text-pitch-400">{s.value ?? "—"}</p>
          </CardContent></Card>
        ))}
      </div>
      <div className="flex flex-wrap gap-3">
        <Button onClick={() => action.mutate({ path: "/api/v1/admin/ingestion/run?provider_slug=football-data-csv" })}>Backfill history (CSV)</Button>
        <Button variant="outline" onClick={() => action.mutate({ path: "/api/v1/admin/ingestion/run" })}>Run ingestion</Button>
        <Button variant="outline" onClick={() => action.mutate({ path: "/api/v1/admin/predictions/generate" })}>Generate predictions</Button>
        <Button variant="outline" onClick={() => action.mutate({ path: "/api/v1/strategy/run", body: { refresh: true } })}>Run strategy</Button>
        <Button variant="outline" onClick={() => action.mutate({ path: "/api/v1/admin/results/grade" })}>Grade results</Button>
        <Button variant="outline" onClick={() => action.mutate({ path: "/api/v1/booking-codes/create", body: {} })}>Create SportyBet code</Button>
      </div>
      {message && <p className="text-sm text-ink-300">{message}</p>}
      <Card>
        <CardHeader><CardTitle>Automation jobs</CardTitle></CardHeader>
        <CardContent className="space-y-2">
          {data?.jobs.map((j) => (
            <div key={j.id} className="flex items-center justify-between border-b border-navy-700/60 py-2 text-sm">
              <span>{j.name} ({j.job_type})</span>
              <Badge variant={j.enabled ? "accent" : "muted"}>{j.enabled ? "Enabled" : "Disabled"}</Badge>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  );
}
