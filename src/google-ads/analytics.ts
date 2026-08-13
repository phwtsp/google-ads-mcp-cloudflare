import type { GoogleAdsRow } from "./types";
import { numberValue, summarizeRows, type PerformanceSummary } from "./report";

type Summary = PerformanceSummary;

export function compareSummaries(current: Summary, previous: Summary): Record<string, unknown> {
  return Object.fromEntries(
    (Object.keys(current) as Array<keyof Summary>).map((metric) => {
      const currentValue = current[metric];
      const previousValue = previous[metric];
      return [metric, {
        current: currentValue,
        previous: previousValue,
        changePercent: percentChange(currentValue, previousValue),
      }];
    }),
  );
}

export function generateInsights(rows: GoogleAdsRow[]): Array<Record<string, unknown>> {
  if (rows.length < 2) return [{ severity: "info", code: "INSUFFICIENT_HISTORY", message: "São necessários pelo menos dois dias para gerar tendências." }];
  const ordered = [...rows].sort((a, b) => segmentDate(a).localeCompare(segmentDate(b)));
  const latest = ordered.at(-1)!;
  const baselineRows = ordered.slice(0, -1);
  const latestMetrics = summarizeRows([latest]);
  const baselineDaily = averageSummary(baselineRows);
  const insights: Array<Record<string, unknown>> = [];
  addChangeInsight(insights, "COST_SPIKE", "warning", latestMetrics.cost, baselineDaily.cost, 30, "increase", "O custo do último dia aumentou significativamente.");
  addChangeInsight(insights, "CONVERSION_DROP", "warning", latestMetrics.conversions, baselineDaily.conversions, 30, "decrease", "As conversões do último dia caíram significativamente.");
  addChangeInsight(insights, "CPA_INCREASE", "critical", latestMetrics.cpa, baselineDaily.cpa, 30, "increase", "O CPA do último dia está acima da média anterior.");
  addChangeInsight(insights, "ROAS_DROP", "critical", latestMetrics.roas, baselineDaily.roas, 25, "decrease", "O ROAS do último dia está abaixo da média anterior.");
  if (insights.length === 0) insights.push({ severity: "info", code: "STABLE", message: "Nenhuma variação relevante foi detectada no último dia." });
  return insights;
}

function averageSummary(rows: GoogleAdsRow[]): Summary {
  const summary = summarizeRows(rows);
  const count = rows.length || 1;
  return {
    ...summary,
    impressions: summary.impressions / count,
    clicks: summary.clicks / count,
    cost: summary.cost / count,
    conversions: summary.conversions / count,
    conversionValue: summary.conversionValue / count,
  };
}

function addChangeInsight(
  insights: Array<Record<string, unknown>>,
  code: string,
  severity: string,
  latestValue: number | null,
  baselineValue: number | null,
  threshold: number,
  direction: "increase" | "decrease",
  message: string,
): void {
  const change = percentChange(latestValue, baselineValue);
  const triggered = change !== null && (direction === "increase" ? change >= threshold : change <= -threshold);
  if (triggered) insights.push({ severity, code, message, changePercent: change, latest: latestValue, baseline: baselineValue });
}

function percentChange(current: number | null, previous: number | null): number | null {
  if (current === null || previous === null || previous === 0) return null;
  return ((current - previous) / Math.abs(previous)) * 100;
}

function segmentDate(row: GoogleAdsRow): string {
  const segments = row.segments as Record<string, unknown> | undefined;
  return String(segments?.date || "");
}

export function metricFromRow(row: GoogleAdsRow, metric: string): number {
  const metrics = row.metrics as Record<string, unknown> | undefined;
  return numberValue(metrics?.[metric]);
}
