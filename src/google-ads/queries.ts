import type { ResolvedDateRange } from "./date-range";

export type Granularity = "summary" | "daily" | "weekly" | "monthly";
export type Dimension = "date" | "device" | "network" | "day_of_week" | "hour";

const METRICS = [
  "metrics.impressions",
  "metrics.clicks",
  "metrics.cost_micros",
  "metrics.ctr",
  "metrics.average_cpc",
  "metrics.conversions",
  "metrics.conversions_value",
  "metrics.cost_per_conversion",
  "metrics.value_per_conversion",
  "metrics.search_impression_share",
  "metrics.search_budget_lost_impression_share",
  "metrics.search_rank_lost_impression_share",
];

const GRANULARITY_SEGMENT: Record<Granularity, string | undefined> = {
  summary: undefined,
  daily: "segments.date",
  weekly: "segments.week",
  monthly: "segments.month",
};

const DIMENSION_SEGMENT: Record<Dimension, string> = {
  date: "segments.date",
  device: "segments.device",
  network: "segments.ad_network_type",
  day_of_week: "segments.day_of_week",
  hour: "segments.hour",
};

function select(fields: Array<string | undefined>): string {
  return fields.filter(Boolean).join(",\n  ");
}

function orderBy(granularity: Granularity, fallback: string): string {
  const segment = GRANULARITY_SEGMENT[granularity];
  return segment ? `${segment} ASC` : fallback;
}

export function accountQuery(period: ResolvedDateRange, granularity: Granularity): string {
  return `SELECT
  ${select(["customer.id", "customer.descriptive_name", "customer.currency_code", "customer.time_zone", GRANULARITY_SEGMENT[granularity], ...METRICS])}
FROM customer
WHERE ${period.clause}
ORDER BY ${orderBy(granularity, "metrics.cost_micros DESC")}`;
}

export function campaignQuery(period: ResolvedDateRange, granularity: Granularity, includeRemoved: boolean): string {
  return `SELECT
  ${select(["campaign.id", "campaign.name", "campaign.status", "campaign.advertising_channel_type", "campaign.bidding_strategy_type", GRANULARITY_SEGMENT[granularity], ...METRICS])}
FROM campaign
WHERE ${period.clause}${includeRemoved ? "" : " AND campaign.status != 'REMOVED'"}
ORDER BY ${orderBy(granularity, "metrics.cost_micros DESC")}`;
}

export function adGroupQuery(period: ResolvedDateRange, granularity: Granularity, campaignId?: string): string {
  return `SELECT
  ${select(["campaign.id", "campaign.name", "ad_group.id", "ad_group.name", "ad_group.status", "ad_group.type", GRANULARITY_SEGMENT[granularity], ...METRICS])}
FROM ad_group
WHERE ${period.clause} AND ad_group.status != 'REMOVED'${campaignId ? ` AND campaign.id = ${campaignId}` : ""}
ORDER BY ${orderBy(granularity, "metrics.cost_micros DESC")}`;
}

export function adQuery(period: ResolvedDateRange, granularity: Granularity, campaignId?: string): string {
  return `SELECT
  ${select(["campaign.id", "campaign.name", "ad_group.id", "ad_group.name", "ad_group_ad.ad.id", "ad_group_ad.ad.name", "ad_group_ad.ad.type", "ad_group_ad.status", "ad_group_ad.ad.final_urls", GRANULARITY_SEGMENT[granularity], ...METRICS])}
FROM ad_group_ad
WHERE ${period.clause} AND ad_group_ad.status != 'REMOVED'${campaignId ? ` AND campaign.id = ${campaignId}` : ""}
ORDER BY ${orderBy(granularity, "metrics.cost_micros DESC")}`;
}

export function keywordQuery(period: ResolvedDateRange, granularity: Granularity, campaignId?: string): string {
  return `SELECT
  ${select(["campaign.id", "campaign.name", "ad_group.id", "ad_group.name", "ad_group_criterion.criterion_id", "ad_group_criterion.keyword.text", "ad_group_criterion.keyword.match_type", "ad_group_criterion.status", "ad_group_criterion.quality_info.quality_score", GRANULARITY_SEGMENT[granularity], ...METRICS])}
FROM keyword_view
WHERE ${period.clause} AND ad_group_criterion.status != 'REMOVED'${campaignId ? ` AND campaign.id = ${campaignId}` : ""}
ORDER BY ${orderBy(granularity, "metrics.cost_micros DESC")}`;
}

export function searchTermsQuery(period: ResolvedDateRange, campaignId?: string): string {
  return `SELECT
  search_term_view.search_term,
  search_term_view.status,
  campaign.id,
  campaign.name,
  ad_group.id,
  ad_group.name,
  segments.keyword.info.text,
  segments.keyword.info.match_type,
  ${METRICS.join(",\n  ")}
FROM search_term_view
WHERE ${period.clause} AND metrics.impressions > 0${campaignId ? ` AND campaign.id = ${campaignId}` : ""}
ORDER BY metrics.cost_micros DESC`;
}

export function assetQuery(period: ResolvedDateRange, campaignId?: string): string {
  return `SELECT
  campaign.id,
  campaign.name,
  ad_group.id,
  ad_group.name,
  asset.id,
  asset.name,
  asset.type,
  ad_group_ad_asset_view.field_type,
  ad_group_ad_asset_view.performance_label,
  ad_group_ad_asset_view.enabled,
  ${METRICS.join(",\n  ")}
FROM ad_group_ad_asset_view
WHERE ${period.clause}${campaignId ? ` AND campaign.id = ${campaignId}` : ""}
ORDER BY metrics.cost_micros DESC`;
}

export function conversionQuery(period: ResolvedDateRange, granularity: Granularity): string {
  return `SELECT
  ${select(["segments.conversion_action", "segments.conversion_action_name", "segments.conversion_action_category", GRANULARITY_SEGMENT[granularity], "metrics.conversions", "metrics.conversions_value", "metrics.all_conversions", "metrics.all_conversions_value", "metrics.cost_micros"])}
FROM customer
WHERE ${period.clause}
ORDER BY ${orderBy(granularity, "metrics.conversions DESC")}`;
}

export function dimensionQuery(period: ResolvedDateRange, dimension: Dimension): string {
  const segment = DIMENSION_SEGMENT[dimension];
  return `SELECT
  customer.id,
  ${segment},
  ${METRICS.join(",\n  ")}
FROM customer
WHERE ${period.clause}
ORDER BY metrics.cost_micros DESC`;
}

export function ensureReadOnlyGaql(query: string): string {
  const normalized = query.trim().replace(/;\s*$/, "");
  if (!/^SELECT\s/i.test(normalized)) throw new Error("A consulta GAQL deve iniciar com SELECT.");
  if (/\/\*|--|;/.test(normalized)) throw new Error("Comentários e múltiplas instruções não são permitidos.");
  return normalized;
}
