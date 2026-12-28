import process from "node:process";

const base = (process.env.E2E_BASE_URL || "").replace(/\/$/, "");
if (!base) {
  console.log("E2E_BASE_URL is not configured; skipping browser smoke checks.");
  process.exit(0);
}

const pages = ["/", "/picks", "/strategy", "/predictions", "/markets", "/accumulators", "/performance", "/login"];
let failures = 0;

for (const page of pages) {
  const res = await fetch(`${base}${page}`);
  const text = await res.text();
  const ok = res.ok && text.includes("<html");
  console.log(`${ok ? "PASS" : "FAIL"} ${page} (${res.status})`);
  if (!ok) failures += 1;
}

const health = await fetch(`${base}/health`);
console.log(`${health.ok ? "PASS" : "FAIL"} /health (${health.status})`);
if (!health.ok) failures += 1;

if (failures > 0) process.exit(1);
