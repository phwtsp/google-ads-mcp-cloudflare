import { describe, expect, it } from "vitest";
import { resolveDateRange } from "../src/google-ads/date-range";

const NOW = new Date("2026-08-13T12:00:00.000Z");

describe("resolveDateRange", () => {
  it("uses DURING for supported LAST_X_DAYS values", () => {
    expect(resolveDateRange({ lastDays: 30 }, NOW)).toEqual({
      clause: "segments.date DURING LAST_30_DAYS",
      startDate: "2026-07-14",
      endDate: "2026-08-12",
      label: "LAST_30_DAYS",
    });
  });

  it("uses BETWEEN for arbitrary lastDays values", () => {
    expect(resolveDateRange({ lastDays: 45 }, NOW).clause).toBe(
      "segments.date BETWEEN '2026-06-29' AND '2026-08-12'",
    );
  });

  it("uses BETWEEN for explicit dates", () => {
    expect(resolveDateRange({ startDate: "2026-07-01", endDate: "2026-07-31" }, NOW).clause).toBe(
      "segments.date BETWEEN '2026-07-01' AND '2026-07-31'",
    );
  });

  it("rejects inverted ranges", () => {
    expect(() => resolveDateRange({ startDate: "2026-08-02", endDate: "2026-08-01" }, NOW)).toThrow(
      "startDate não pode ser posterior",
    );
  });
});
