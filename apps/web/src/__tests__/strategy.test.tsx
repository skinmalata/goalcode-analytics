import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import StrategyPage from "@/app/strategy/page";

describe("48-hour strategy page", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn().mockImplementation((url: string) => Promise.resolve({
      ok: true, status: 200,
      json: async () => url.includes("/status") ? {
        guards: {
          is_active: true, halted_reason: null, pool_hours_max: 48,
          max_picks_per_day: 10, max_picks_per_fixture: 2, target_odds_min: 3.0,
          target_odds_max: 5.0, max_p_value: 0.05, min_wilson_lower: 0.2,
          min_freshness_minutes: 180, max_rolling_drawdown: 0.15, min_qualified_matches: 3,
        },
        pool: {
          horizon_hours: 48, starts_at: "", ends_at: "", total_fixtures: 5,
          football_fixtures: 2, basketball_fixtures: 3, fresh_fixtures: 5,
          qualified_fixtures: 3, qualified_picks: 4, status: "healthy",
          reason: "3 qualified matches in the rolling 48h pool",
        },
      } : {
        run_id: "run-1", guards_active: true, halted_reason: null,
        rejection_ledger: [{ reason: "Fixture pick cap reached" }],
        picks: [{
          sport: "basketball", fixture_id: "bk-1", market: "BK_TOTAL_OVER_215.5",
          selection: "YES", fair_odds: 3.45, selection_family: "match_points",
          evidence_sources: ["h2h", "recent_form"],
          evidence_detail: { reason: "Supported by h2h and recent_form" }, rank: 1,
        }],
      },
    })));
  });

  it("shows 48h pool health, guards and qualified basketball pick", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><StrategyPage /></QueryClientProvider>);
    expect(screen.getByText("Fail-safe 48-hour strategy")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("BK_TOTAL_OVER_215.5 — YES")).toBeInTheDocument());
    expect(screen.getByText("3.45")).toBeInTheDocument();
    expect(screen.getByText(/Fixture pick cap reached/)).toBeInTheDocument();
  });

  it("sends the strategy refresh flag as a JSON object", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><StrategyPage /></QueryClientProvider>);
    const request = vi.mocked(fetch);
    fireEvent.click(await screen.findByRole("button", { name: "Run strategy" }));
    await waitFor(() => expect(request).toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/strategy/run"),
      expect.objectContaining({ method: "POST", body: JSON.stringify({ refresh: false }) }),
    ));
  });
});
