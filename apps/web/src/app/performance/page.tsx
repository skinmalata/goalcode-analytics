"use client";

import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "@/lib/api";
import type { PerformanceSummary } from "@/types/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatPercent } from "@/lib/utils";

export default function PerformancePage() {
  const query = useQuery({ queryKey: ["performance"], queryFn: () => apiFetch<PerformanceSummary>("/api/v1/predictions/performance") });
  const data = query.data;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-bold">Model performance</h1>
        <p className="mt-1 text-sm text-ink-300">Transparent grading of settled predictions, calibration and hypothetical ROI.</p>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[
          { label: "Graded", value: data?.total_graded ?? "—" },
          { label: "Accuracy", value: data ? formatPercent(data.accuracy) : "—" },
          { label: "Brier score", value: data?.brier_score?.toFixed(4) ?? "—" },
          { label: "Hypothetical ROI", value: data?.roi != null ? formatPercent(data.roi) : "—" },
        ].map((stat) => (
          <Card key={stat.label}><CardContent className="pt-5">
            <p className="text-xs uppercase tracking-wide text-ink-500">{stat.label}</p>
            <p className="mt-2 text-3xl font-bold text-pitch-400">{stat.value}</p>
          </CardContent></Card>
        ))}
      </div>
      <Card>
        <CardHeader><CardTitle>Calibration</CardTitle></CardHeader>
        <CardContent className="space-y-3">
          {data?.calibration_bins?.length ? (
            <table className="w-full text-left text-sm">
              <thead className="border-b border-navy-700 text-xs uppercase text-ink-500">
                <tr><th className="py-2">Bucket</th><th className="py-2">Count</th><th className="py-2">Predicted</th><th className="py-2">Observed</th></tr>
              </thead>
              <tbody>{data.calibration_bins.map((b) => (
                <tr key={b.bucket} className="border-b border-navy-700/60">
                  <td className="py-2">{b.bucket}</td><td className="py-2">{b.count}</td>
                  <td className="py-2">{formatPercent(b.predicted)}</td><td className="py-2">{formatPercent(b.actual)}</td>
                </tr>
              ))}</tbody>
            </table>
          ) : <p className="text-sm text-ink-300">Calibration data appears once enough predictions have been graded.</p>}
        </CardContent>
      </Card>
    </div>
  );
}
