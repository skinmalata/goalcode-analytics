import { describe, expect, it } from "vitest";
import { formatConfidence, formatKickoff, formatOdds, formatPercent } from "@/lib/utils";
import { accumulatorSchema, bookingCodeSchema } from "@/lib/validation";

describe("formatting helpers", () => {
  it("formats probabilities and odds", () => {
    expect(formatPercent(0.7234)).toBe("72.3%");
    expect(formatOdds(1.7)).toBe("1.70");
    expect(formatOdds(null)).toBe("—");
    expect(formatConfidence("high_reliability")).toBe("High Reliability");
  });
  it("formats kickoff safely", () => {
    expect(formatKickoff("not-a-date")).toBe("not-a-date");
    expect(formatKickoff("2026-01-01T12:00:00Z")).not.toBe("2026-01-01T12:00:00Z");
  });
});

describe("validation schemas", () => {
  it("rejects duplicates and non-UUID prediction ids", () => {
    const id = "123e4567-e89b-42d3-a456-426614174000";
    expect(accumulatorSchema.safeParse({ name: "A", prediction_ids: [id, id] }).success).toBe(false);
    expect(accumulatorSchema.safeParse({ name: "A", prediction_ids: ["bad"] }).success).toBe(false);
    expect(accumulatorSchema.safeParse({ name: "A", prediction_ids: [id] }).success).toBe(true);
  });
  it("requires alphanumeric booking code", () => {
    expect(bookingCodeSchema.safeParse({ code: "---" }).success).toBe(false);
    expect(bookingCodeSchema.safeParse({ code: "SB-9821" }).success).toBe(true);
  });
});
