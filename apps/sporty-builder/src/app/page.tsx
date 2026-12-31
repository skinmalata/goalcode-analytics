"use client";

import { useState } from "react";
import { Check, Copy, LoaderCircle, Sparkles } from "lucide-react";

type Match = {
  home_team: string;
  away_team: string;
  competition: string;
  kickoff_at: string;
  market: string;
  selection: string;
  odds: number;
  evidence_sources: string[];
  independent_verification?: { verified: boolean; reason?: string; source?: string } | null;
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
          <label className="field"><span>Maximum matches</span><select aria-label="Maximum matches" value={maxLegs} onChange={(event) => setMaxLegs(event.target.value)}>{[2, 3, 4, 5, 6, 7, 8, 9, 10].map((count) => <option key={count} value={count}>{count} matches</option>)}</select><small>Only qualified pool picks are used</small></label>
          <div className="button-row">
            <button className="generate-button" type="submit" disabled={busy}>
              {busy ? <><LoaderCircle className="spin" size={18} /> Building your code…</> : <><Sparkles size={18} /> Generate code</>}
            </button>
            <button className="shuffle-button" type="button" disabled={busy} onClick={() => void generate(null, true)}>
              {busy ? <LoaderCircle className="spin" size={18} /> : <><Sparkles size={18} /> Shuffle</>}
            </button>
          </div>
        </form>
        <p className="pool-note">Selections come from the rolling 5-day verified pool and can include goals, corners, cards, fouls, and result markets when the evidence passes.</p>
      </section>

      {error && <div className="message error" role="alert">{error}</div>}
      {status && <div className="message status" role="status">{status}</div>}

      {result && <section className="result-card" aria-live="polite">
        <div className="result-heading"><div><p className="eyebrow">YOUR CODE IS READY</p><h2>SportyBet booking code</h2></div><span className="ready"><Check size={15} /> Ready</span></div>
        <div className="code-row"><code>{result.code}</code><button type="button" onClick={copyCode} className="copy-button"><Copy size={16} />{copied ? "Copied" : "Copy code"}</button></div>
        <div className="ticket-meta"><span>{result.resolved_count} matches</span><span>Combined odds <strong>{result.combined_odds.toFixed(2)}x</strong></span></div>
        <div className="match-list">
          {result.matches.map((match, index) => <article className="match-row" key={`${match.home_team}-${match.away_team}-${index}`}>
            <span className="match-index">{String(index + 1).padStart(2, "0")}</span>
            <div className="match-info"><strong>{match.home_team} <i>vs</i> {match.away_team}</strong><span>{match.competition || (match as any).sport || "Match"} ? {new Date(match.kickoff_at).toLocaleString()}</span><span className="selection-line">{readable(match.market)}: <b>{readable(match.selection)}</b></span><span className="evidence-line">Evidence: {match.evidence_sources.length ? match.evidence_sources.map(readable).join(" + ") : "qualified pool"}{match.independent_verification?.verified ? ` ? ${(match.independent_verification?.source === "sportybet_market") ? "Live SportyBet market" : "Independently verified"}` : ""}</span></div>
            <span className="match-odds">{Number(match.odds).toFixed(2)}</span>
          </article>)}
        </div>
        <p className="verify-note">Confirm the fixtures and current odds in SportyBet before using this code. Generating a code does not place a wager.</p>
      </section>}

      <footer>Built from the GoalCode 48-hour pool <span>·</span> Selections need H2H, recent form, or both</footer>
    </main>
  );
}
