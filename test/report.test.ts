import { describe, expect, it } from "vitest";
import { generateInsights } from "../src/google-ads/analytics";
import { normalizeRow, summarizeRows } from "../src/google-ads/report";

function dailyRow(date: string, cost: number, conversions: number, conversionValue: number) {
  return {
    segments: { date },
    metrics: {
      impressions: "1000",
      clicks: "100",
      costMicros: String(cost * 1_000_000),
      conversions: String(conversions),
      conversionsValue: String(conversionValue),
    },
  };
}

describe("report calculations", () => {
  it("normalizes micros and derives CPA and ROAS", () => {
    const row = normalizeRow(dailyRow("2026-08-12", 200, 10, 600));
    expect(row.metrics).toMatchObject({ cost: 200, costPerConversionValue: 20, roas: 3 });
  });

  it("summarizes rows using weighted metrics", () => {
    const summary = summarizeRows([
      dailyRow("2026-08-11", 100, 5, 300),
      dailyRow("2026-08-12", 200, 5, 400),
    ]);
    expect(summary).toMatchObject({ cost: 300, conversions: 10, cpa: 30, roas: 700 / 300 });
  });

  it("detects material deterioration on the latest day", () => {
    const insights = generateInsights([
      dailyRow("2026-08-10", 100, 10, 500),
      dailyRow("2026-08-11", 100, 10, 500),
      dailyRow("2026-08-12", 160, 4, 100),
    ]);
    expect(insights.map((item) => item.code)).toEqual(
      expect.arrayContaining(["COST_SPIKE", "CONVERSION_DROP", "CPA_INCREASE", "ROAS_DROP"]),
    );
  });
});
