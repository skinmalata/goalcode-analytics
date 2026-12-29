"use client";

import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Copy, Plus } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { accumulatorSchema, type AccumulatorForm } from "@/lib/validation";
import type { AccumulatorList, AccumulatorOut, PredictionList } from "@/types/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { formatOdds, formatPercent } from "@/lib/utils";
import { useAuth } from "@/components/providers";

export default function AccumulatorsPage() {
  const { user, configured } = useAuth();
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<string[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const form = useForm<AccumulatorForm>({
    resolver: zodResolver(accumulatorSchema),
    defaultValues: { name: "", prediction_ids: [] },
  });

  const predictions = useQuery({
    queryKey: ["predictions", "accumulator-pool"],
    queryFn: () => apiFetch<PredictionList>("/api/v1/predictions?published_only=true&evidence_only=true&within_pool=true&target_odds_min=3&target_odds_max=5&limit=100"),
  });
  const accs = useQuery({
    queryKey: ["accumulators"],
    queryFn: () => apiFetch<AccumulatorList>("/api/v1/accumulators", { auth: true }),
    enabled: Boolean(user),
  });

  const create = useMutation({
    mutationFn: (values: AccumulatorForm) => apiFetch<AccumulatorOut>("/api/v1/accumulators", { method: "POST", body: values, auth: true }),
    onSuccess: () => { void queryClient.invalidateQueries({ queryKey: ["accumulators"] }); setNotice("Accumulator saved."); },
    onError: (err: Error) => setNotice(err.message),
  });

  const toggle = (id: string) => {
    setSelected((prev) => {
      const next = prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id].slice(0, 20);
      form.setValue("prediction_ids", next);
      return next;
    });
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold">Accumulators</h1>
        <p className="mt-1 text-sm text-ink-300">Build a multi-leg slip from published predictions. Combined odds assume independence; correlated selections are flagged.</p>
      </div>
      {!configured || !user ? (
        <Card><CardContent className="pt-5 text-sm text-ink-300">Sign in with Supabase to save accumulators and create manual booking slips.</CardContent></Card>
      ) : (
        <div className="grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader><CardTitle>Select published predictions ({selected.length})</CardTitle></CardHeader>
            <CardContent className="space-y-3">
              {predictions.data?.items.map((p) => (
                <label key={p.id} className="flex cursor-pointer items-center justify-between gap-3 rounded-lg border border-navy-700 p-3 hover:bg-navy-900">
                  <span className="flex items-center gap-3 text-sm">
                    <input type="checkbox" checked={selected.includes(p.id)} onChange={() => toggle(p.id)} className="accent-pitch-400" />
                    <span>{p.match_label ?? p.fixture_id.slice(0, 8)} · {p.market}/{p.selection.replace(/_/g, " ")}</span>
                  </span>
                  <span className="text-pitch-400">{formatPercent(p.calibrated_probability)}</span>
                </label>
              ))}
              {!predictions.data?.items.length && <p className="text-sm text-ink-300">No published predictions available.</p>}
              <form className="space-y-3 pt-2" onSubmit={form.handleSubmit((v) => create.mutate(v))}>
                <div className="space-y-1">
                  <Label htmlFor="acc-name">Slip name</Label>
                  <Input id="acc-name" {...form.register("name")} placeholder="Weekend selections" />
                  {form.formState.errors.name && <p className="text-xs text-red-400">{form.formState.errors.name.message}</p>}
                </div>
                {form.formState.errors.prediction_ids && <p className="text-xs text-red-400">{form.formState.errors.prediction_ids.message}</p>}
                <Button type="submit" disabled={create.isPending || selected.length === 0}><Plus className="h-4 w-4" /> Save accumulator</Button>
                {notice && <p className="text-xs text-ink-300">{notice}</p>}
              </form>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Saved accumulators</CardTitle></CardHeader>
            <CardContent className="space-y-4">
              {accs.data?.items.map((a) => (
                <div key={a.id} className="space-y-2 rounded-lg border border-navy-700 p-4">
                  <div className="flex items-center justify-between">
                    <span className="font-medium">{a.name}</span>
                    <Badge variant={a.independence_warning ? "warning" : "accent"}>{a.legs_count} legs</Badge>
                  </div>
                  {a.independence_warning && (
                    <p className="flex items-center gap-1.5 text-xs text-amber-300"><AlertTriangle className="h-4 w-4" /> Correlation warning: legs are not statistically independent.</p>
                  )}
                  <p className="text-sm text-ink-300">Combined probability {a.combined_probability != null ? formatPercent(a.combined_probability) : "—"}</p>
                  <BookingCodeButton accumulatorId={a.id} />
                </div>
              ))}
              {!accs.data?.items.length && <p className="text-sm text-ink-300">No saved accumulators yet.</p>}
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}

type BookingCodeResult = {
  code: string;
  resolved_count: number;
  notice: string;
};

function BookingCodeButton({ accumulatorId }: { accumulatorId: string }) {
  const [notice, setNotice] = useState<string | null>(null);
  const [code, setCode] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const mutation = useMutation({
    mutationFn: () => apiFetch<BookingCodeResult>(`/api/v1/accumulators/${accumulatorId}/booking-code`, { method: "POST", auth: true }),
    onSuccess: (data) => { setCode(data.code); setCopied(false); setNotice(data.notice); },
    onError: (err: Error) => { setCode(null); setCopied(false); setNotice(err.message); },
  });
  const copyCode = async () => {
    if (!code) return;
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
    } catch {
      setNotice("Could not copy automatically. Select and copy the code above.");
    }
  };
  return (
    <div className="space-y-1">
      <Button variant="outline" size="sm" disabled={mutation.isPending} onClick={() => mutation.mutate()}>
        {mutation.isPending ? "Creating SportyBet code…" : "Generate SportyBet code"}
      </Button>
      {code && <div className="flex items-center gap-2">
        <code className="rounded border border-pitch-500/40 bg-navy-900 p-2 font-mono text-lg text-pitch-300">{code}</code>
        <Button type="button" variant="ghost" size="sm" onClick={copyCode} aria-label="Copy SportyBet code">
          <Copy className="h-4 w-4" /> {copied ? "Copied" : "Copy"}
        </Button>
      </div>}
      {notice && <p role="status" className="text-xs text-ink-300">{notice}</p>}
    </div>
  );
}
