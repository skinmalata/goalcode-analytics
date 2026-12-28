import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import PicksPage from "@/app/picks/page";

describe("Evidence-backed picks page", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true, status: 200,
      json: async () => ({
        total: 1, limit: 100, offset: 0,
        items: [{
          id: "123e4567-e89b-42d3-a456-426614174000",
          fixture_id: "fixture-1",
          model_version_id: "model-1",
          market: "COMBO_TTS_HOME_OV2",
          selection: "YES",
          raw_probability: 0.28,
          calibrated_probability: 0.28,
          fair_odds: 3.57,
          selection_family: "combo",
          is_statistically_supported: true,
          evidence_sources: ["recent_form"],
          evidence_detail: {
            reason: "Supported by recent_form",
            h2h: { sample_size: 5, hits: 2, hit_rate: 0.4, wilson_lower: 0.12, p_value: 0.32, significant: false },
            recent_form: { sample_size: 20, hits: 12, hit_rate: 0.6, wilson_lower: 0.38, p_value: 0.001, significant: true },
          },
          confidence_label: "low",
          confidence_score: 0.238,
          is_published: true,
          generated_at: "2026-01-01T00:00:00",
          fixture: { home_team: "Arsenal", away_team: "Chelsea", competition: "Premier League", kickoff_at: "2026-01-02T15:00:00Z" },
        }],
      }),
    }));
  });

  it("renders fair odds and evidence breakdown", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><PicksPage /></QueryClientProvider>);
    expect(screen.getByText("Evidence-backed picks")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("Arsenal vs Chelsea — YES")).toBeInTheDocument());
    expect(screen.getByText("3.57")).toBeInTheDocument();
    expect(screen.getByText(/Recent form: 12\/20/)).toBeInTheDocument();
    expect(screen.getByText(/Supported by recent_form/)).toBeInTheDocument();
  });
});
