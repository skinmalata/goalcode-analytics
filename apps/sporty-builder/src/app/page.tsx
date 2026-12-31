"use client";

import { useState } from "react";
import { Check, Copy, LoaderCircle, Sparkles } from "lucide-react";

type Verification = {
  verified: boolean;
  reason?: string;
  source?: string;
  form_hits?: number;
  form_trials?: number;
  home_form_hits?: number;
  away_form_hits?: number;
  h2h_hits?: number;
  h2h_trials?: number;
  recent_home_matches?: Array<Record<string, number | string | null>>;
  recent_away_matches?: Array<Record<string, number | string | null>>;
  h2h_matches?: Array<Record<string, number | string | null>>;
};
type Match = {
  home_team: string;
  away_team: string;
  competition: string;
  sport?: string;
  kickoff_at: string;
  market: string;
  selection: string;
  odds: number;
  forecast_probability?: number | null;
  confidence?: number | null;
  quality_score?: number | null;
  evidence_sources: string[];
  independent_verification?: Verification | null;
  pick_reason?: string;
};

type GeneratedCode = {
  code: string;
  resolved_count: number;
  combined_odds: number;
  matches: Match[];
};

const apiBase = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

function readable(value: string) {
  return value.replaceAll("_", " ").replaceAll("-", " ").toLowerCase().replace(/\b\w/g, (char) => char.toUpperCase());
}

export default function HomePage() {
  const [targetOdds, setTargetOdds] = useState("5");
  const [maxLegs, setMaxLegs] = useState("6");
  const [sport, setSport] = useState("football");
  const [openMatch, setOpenMatch] = useState<number | null>(null);
  const [result, setResult] = useState<GeneratedCode | null>(null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  async function generate(event?: { preventDefault?: () => void } | null, shuffle = false) {
    event?.preventDefault?.();
    setBusy(true);
    setError("");
    setStatus("");
    setResult(null);
    setCopied(false);
    try {
      for (let attempt = 0; attempt < 12; attempt += 1) {
        const response = await fetch(`${apiBase}/api/v1/sporty-builder/generate`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            target_odds: Number(targetOdds),
            max_legs: Number(maxLegs),
            sport,
            shuffle,
            seed: shuffle ? Math.floor(Math.random() * 1_000_000_000) : undefined,
          }),
        });
        const payload = await response.json().catch(() => ({}));
        if (response.status === 202) {
          setStatus(payload.detail || "Refreshing the evidence pool. Retrying shortly…");
          await new Promise((resolve) => setTimeout(resolve, 10_000));
          continue;
        }
        if (!response.ok) throw new Error(payload.detail || payload.message || payload.error?.message || `Could not generate a code (${response.status})`);
        setResult(payload as GeneratedCode);
        setStatus("");
        return;
      }
      throw new Error("The pool is still refreshing. Try Generate again shortly.");
    } catch (cause) {
      setStatus("");
      setError(cause instanceof Error ? cause.message : "The builder could not reach the API. Try again shortly.");
    } finally {
      setBusy(false);
    }
  }

  async function copyCode() {
    if (!result?.code) return;
    try {
      await navigator.clipboard.writeText(result.code);
      setCopied(true);
    } catch {
      setError("Clipboard access is unavailable. Select the code and copy it manually.");
    }
  }

  return (
    <main className="page-shell">
      <header className="brand-row">
        <a className="brand" href="/" aria-label="Sporty Builder home"><span className="brand-mark">S</span><span>SPORTY<span className="brand-accent">BUILDER</span></span></a>
        <span className="live-pill"><span /> 48-hour evidence pool</span>
      </header>

      <section className="intro">
        <p className="eyebrow">SPORTYBET CODE BUILDER</p>
        <h1>Build your next<br /><em>booking code.</em></h1>
        <p className="intro-copy">Choose your target. We’ll find qualified matches, check their current SportyBet markets, and put the code and selections here.</p>
      </section>

      <section className="builder-card" aria-label="Generate a SportyBet code">
        <div className="card-top"><div><p className="card-kicker">YOUR TICKET</p><h2>Set your target</h2></div><span className="sport-icon">⚽</span></div>
        <form onSubmit={generate} className="builder-form">
          <label className="field"><span>Target combined odds</span><div className="input-wrap"><input aria-label="Target combined odds" type="number" min="2" max="50" step="0.5" value={targetOdds} onChange={(event) => setTargetOdds(event.target.value)} required /><span className="input-suffix">x</span></div><small>From 2.0x to 50x</small></label>
              <label className="field"><span>Sports</span><select aria-label="Sports" value={sport} onChange={(event) => setSport(event.target.value)}><option value="football">Football (verified)</option><option value="all">All sports</option><option value="basketball">Basketball (unverified)</option></select><small>Football picks are checked against recent form/H2H. Basketball is not fact-checked yet.</small></label>
          <div className="button-row">
            <button className="generate-button" type="submit" disabled={busy}>
              {busy ? <><LoaderCircle className="spin" size={18} /> Building your code…</> : <><Sparkles size={18} /> Generate code</>}
            </button>
            <button className="shuffle-button" type="button" disabled={busy} onClick={() => void generate(null, true)}>
              {busy ? <LoaderCircle className="spin" size={18} /> : <><Sparkles size={18} /> Shuffle</>}
            </button>
          </div>
        </form>
          <p className="pool-note">Selections come from the rolling 48-hour verified pool. Football picks pass independent recent-form/H2H checks; basketball picks are currently blocked because no basketball stats source is wired yet. Click a selection to see evidence.</p>
      </section>

      {error && <div className="message error" role="alert">{error}</div>}
      {status && <div className="message status" role="status">{status}</div>}

      {result && <section className="result-card" aria-live="polite">
        <div className="result-heading"><div><p className="eyebrow">YOUR CODE IS READY</p><h2>SportyBet booking code</h2></div><span className="ready"><Check size={15} /> Ready</span></div>
        <div className="code-row"><code>{result.code}</code><button type="button" onClick={copyCode} className="copy-button"><Copy size={16} />{copied ? "Copied" : "Copy code"}</button></div>
        <div className="ticket-meta"><span>{result.resolved_count} matches</span><span>Combined odds <strong>{result.combined_odds.toFixed(2)}x</strong></span></div>
        <div className="match-list">
          {result.matches.map((match, index) => {
            const open = openMatch === index;
            const v = match.independent_verification || undefined;
            return <article className={`match-row ${open ? "open" : ""}`} key={`${match.home_team}-${match.away_team}-${index}`} onClick={() => setOpenMatch(open ? null : index)} role="button" tabIndex={0}>
              <span className="match-index">{String(index + 1).padStart(2, "0")}</span>
              <div className="match-info">
                <strong>{match.home_team} <i>vs</i> {match.away_team}</strong>
                <span>{match.competition || match.sport || "Match"} ? {new Date(match.kickoff_at).toLocaleString()}</span>
                <span className="selection-line">{readable(match.market)}: <b>{readable(match.selection)}</b></span>
                <span className="evidence-line">Evidence: {match.evidence_sources.length ? match.evidence_sources.map(readable).join(" + ") : "qualified pool"}{v?.verified ? ` ? ${v.source === "sportybet_market" ? "Live SportyBet market" : v.source === "goalcode_evidence" ? "GoalCode evidence" : v.source === "openfootball/football.json" ? "OpenFootball" : "Independently verified"}` : ""}</span>
                {open && <div className="match-details">
                  <p className="pick-reason">{match.pick_reason || v?.reason || "Selected from the qualified pool."}</p>
                  <div className="detail-grid">
                    <div><span className="detail-label">Why picked</span><p>{v?.reason || "Passed pool evidence checks."}</p></div>
                    <div><span className="detail-label">Stats / confidence</span><p>{match.forecast_probability != null ? `Model probability: ${(Number(match.forecast_probability) * 100).toFixed(1)}%. ` : ""}{match.confidence != null ? `Confidence: ${(Number(match.confidence) * 100).toFixed(1)}%. ` : ""}{match.quality_score != null ? `Quality: ${Number(match.quality_score).toFixed(2)}.` : ""}{match.forecast_probability == null && match.confidence == null && match.quality_score == null ? "Live market selection; no internal model probability stored for this leg." : ""}</p></div>
                    <div><span className="detail-label">Recent / H2H</span><p>{v?.form_trials ? `Recent form support: ${v.form_hits}/${v.form_trials}${v.home_form_hits != null && v.away_form_hits != null ? ` (home ${v.home_form_hits}, away ${v.away_form_hits})` : ""}. ` : ""}{v?.h2h_trials ? `H2H support: ${v.h2h_hits}/${v.h2h_trials}.` : (v?.source === "sportybet_market" ? "Basketball leg uses live SportyBet market availability (football-data H2H not available)." : "No H2H sample available.")}</p></div>
                  </div>
                  {(v?.recent_home_matches?.length || v?.recent_away_matches?.length || v?.h2h_matches?.length) ? <div className="form-lists">
                    {v?.recent_home_matches?.length ? <div><span className="detail-label">{match.home_team} recent</span><div className="chips">{v.recent_home_matches.map((m,i)=><span key={i} className={`chip ${m.grade}`}>{m.home_score}-{m.away_score}</span>)}</div></div> : null}
                    {v?.recent_away_matches?.length ? <div><span className="detail-label">{match.away_team} recent</span><div className="chips">{v.recent_away_matches.map((m,i)=><span key={i} className={`chip ${m.grade}`}>{m.home_score}-{m.away_score}</span>)}</div></div> : null}
                    {v?.h2h_matches?.length ? <div><span className="detail-label">H2H</span><div className="chips">{v.h2h_matches.map((m,i)=><span key={i} className={`chip ${m.grade}`}>{m.home_score}-{m.away_score}</span>)}</div></div> : null}
                  </div> : null}
                </div>}
              </div>
              <span className="match-odds">{Number(match.odds).toFixed(2)}</span>
            </article>;
          })}
        </div>
        <p className="verify-note">Confirm the fixtures and current odds in SportyBet before using this code. Generating a code does not place a wager.</p>
      </section>}

      <footer>Built from the GoalCode 48-hour pool <span>?</span> Click a selection for reason, stats, and recent form</footer>
    </main>
  );
}
