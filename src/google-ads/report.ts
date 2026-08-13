import type { Env } from "../env";
import { resolveCustomerId } from "../config";
import { GoogleAdsClient } from "./client";
import type { DateRangeInput, ResolvedDateRange } from "./date-range";
import { resolveDateRange } from "./date-range";
import type { GoogleAdsRow, ReportResult } from "./types";

export interface ReportRequest {
  customerId: string;
  period: DateRangeInput;
  maxRows?: number;
}

export interface PerformanceSummary {
  impressions: number;
  clicks: number;
  cost: number;
  conversions: number;
  conversionValue: number;
  ctr: number | null;
  averageCpc: number | null;
  cpa: number | null;
  roas: number | null;
}

export async function runReport(
  env: Env,
  request: ReportRequest,
  buildQuery: (period: ResolvedDateRange) => string,
): Promise<ReportResult> {
  const period = resolveDateRange(request.period);
  const customerId = resolveCustomerId(request.customerId, env);
  const result = await new GoogleAdsClient(env).search(customerId, buildQuery(period), request.maxRows || 500);
  return {
    period: { label: period.label, startDate: period.startDate, endDate: period.endDate },
    rowCount: result.rows.length,
    truncated: result.truncated,
    rows: result.rows.map(normalizeRow),
  };
}

export function normalizeRow(row: GoogleAdsRow): GoogleAdsRow {
  const normalized = structuredClone(row);
  const metrics = normalized.metrics;
  if (!metrics || typeof metrics !== "object" || Array.isArray(metrics)) return normalized;
  const values = metrics as Record<string, unknown>;
  const cost = micros(values.costMicros);
  const conversionValue = numberValue(values.conversionsValue);
  const conversions = numberValue(values.conversions);
  values.cost = cost;
  values.averageCpcValue = micros(values.averageCpc);
  values.costPerConversionValue = conversions > 0 ? cost / conversions : null;
  values.roas = cost > 0 ? conversionValue / cost : null;
  return normalized;
}

export function summarizeRows(rows: GoogleAdsRow[]): PerformanceSummary {
  const totals = rows.reduce<{ impressions: number; clicks: number; cost: number; conversions: number; conversionValue: number }>(
    (sum, row) => {
      const metrics = row.metrics as Record<string, unknown> | undefined;
      sum.impressions += numberValue(metrics?.impressions);
      sum.clicks += numberValue(metrics?.clicks);
      sum.cost += micros(metrics?.costMicros);
      sum.conversions += numberValue(metrics?.conversions);
      sum.conversionValue += numberValue(metrics?.conversionsValue);
      return sum;
    },
    { impressions: 0, clicks: 0, cost: 0, conversions: 0, conversionValue: 0 },
  );
  return {
    ...totals,
    ctr: totals.impressions > 0 ? totals.clicks / totals.impressions : null,
    averageCpc: totals.clicks > 0 ? totals.cost / totals.clicks : null,
    cpa: totals.conversions > 0 ? totals.cost / totals.conversions : null,
    roas: totals.cost > 0 ? totals.conversionValue / totals.cost : null,
  };
}

export function numberValue(value: unknown): number {
  const result = typeof value === "number" ? value : Number(value || 0);
  return Number.isFinite(result) ? result : 0;
}

function micros(value: unknown): number {
  return numberValue(value) / 1_000_000;
}
