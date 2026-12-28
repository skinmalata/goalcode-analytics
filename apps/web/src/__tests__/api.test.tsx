import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { apiFetch, ApiError } from "@/lib/api";

describe("apiFetch", () => {
  it("parses successful JSON", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ status: "ok" }) });
    vi.stubGlobal("fetch", fetchMock);
    const result = await apiFetch<{ status: string }>("/api/v1/health");
    expect(result.status).toBe("ok");
    vi.unstubAllGlobals();
  });
  it("throws ApiError with server message", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: false, status: 403, json: async () => ({ error: { message: "Forbidden" } }) });
    vi.stubGlobal("fetch", fetchMock);
    await expect(apiFetch("/api/v1/admin/dashboard")).rejects.toEqual(new ApiError("Forbidden", 403));
    vi.unstubAllGlobals();
  });
});

describe("Providers", () => {
  it("renders children inside query context", async () => {
    const { Providers } = await import("@/components/providers");
    render(<Providers><span>GoalCode ready</span></Providers>);
    expect(screen.getByText("GoalCode ready")).toBeInTheDocument();
  });
});
