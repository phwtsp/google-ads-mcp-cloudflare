import { describe, expect, it } from "vitest";
import { campaignQuery, ensureReadOnlyGaql } from "../src/google-ads/queries";
import { resolveDateRange } from "../src/google-ads/date-range";

describe("GAQL builders", () => {
  it("adds daily segmentation and safe status filtering", () => {
    const range = resolveDateRange({ startDate: "2026-08-01", endDate: "2026-08-12" });
    const query = campaignQuery(range, "daily", false);
    expect(query).toContain("segments.date");
    expect(query).toContain("campaign.status != 'REMOVED'");
    expect(query).toContain("ORDER BY segments.date ASC");
  });

  it("accepts one read-only SELECT", () => {
    expect(ensureReadOnlyGaql("SELECT campaign.id FROM campaign;")).toBe("SELECT campaign.id FROM campaign");
  });

  it("rejects non-SELECT and multiple statements", () => {
    expect(() => ensureReadOnlyGaql("UPDATE campaign SET name = 'x' ")).toThrow("SELECT");
    expect(() => ensureReadOnlyGaql("SELECT campaign.id FROM campaign; SELECT customer.id FROM customer")).toThrow(
      "múltiplas instruções",
    );
  });
});
