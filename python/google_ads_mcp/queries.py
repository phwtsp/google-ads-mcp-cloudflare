"""Controlled read-only GAQL query builders."""

from __future__ import annotations

import re
from typing import Literal

from .date_range import ResolvedDateRange
from .errors import AppError

Granularity = Literal["summary", "daily", "weekly", "monthly"]
Dimension = Literal["date", "device", "network", "day_of_week", "hour"]

METRICS: tuple[str, ...] = (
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
)

GRANULARITY_SEGMENT: dict[Granularity, str | None] = {
    "summary": None,
    "daily": "segments.date",
    "weekly": "segments.week",
    "monthly": "segments.month",
}

DIMENSION_SEGMENT: dict[Dimension, str] = {
    "date": "segments.date",
    "device": "segments.device",
    "network": "segments.ad_network_type",
    "day_of_week": "segments.day_of_week",
    "hour": "segments.hour",
}


def _select(fields: list[str | None]) -> str:
    return ",\n  ".join(field for field in fields if field)


def _order_by(granularity: Granularity, fallback: str) -> str:
    segment = GRANULARITY_SEGMENT[granularity]
    return f"{segment} ASC" if segment else fallback


def account_query(period: ResolvedDateRange, granularity: Granularity) -> str:
    return (
        "SELECT\n  "
        + _select(
            [
                "customer.id",
                "customer.descriptive_name",
                "customer.currency_code",
                "customer.time_zone",
                GRANULARITY_SEGMENT[granularity],
                *METRICS,
            ]
        )
        + f"\nFROM customer\nWHERE {period.clause}\nORDER BY {_order_by(granularity, 'metrics.cost_micros DESC')}"
    )


def campaign_query(period: ResolvedDateRange, granularity: Granularity, include_removed: bool) -> str:
    removed_filter = "" if include_removed else " AND campaign.status != 'REMOVED'"
    return (
        "SELECT\n  "
        + _select(
            [
                "campaign.id",
                "campaign.name",
                "campaign.status",
                "campaign.advertising_channel_type",
                "campaign.bidding_strategy_type",
                GRANULARITY_SEGMENT[granularity],
                *METRICS,
            ]
        )
        + f"\nFROM campaign\nWHERE {period.clause}{removed_filter}\nORDER BY {_order_by(granularity, 'metrics.cost_micros DESC')}"
    )


def ad_group_query(period: ResolvedDateRange, granularity: Granularity, campaign_id: str | None = None) -> str:
    campaign_filter = f" AND campaign.id = {campaign_id}" if campaign_id else ""
    return (
        "SELECT\n  "
        + _select(
            [
                "campaign.id",
                "campaign.name",
                "ad_group.id",
                "ad_group.name",
                "ad_group.status",
                "ad_group.type",
                GRANULARITY_SEGMENT[granularity],
                *METRICS,
            ]
        )
        + f"\nFROM ad_group\nWHERE {period.clause} AND ad_group.status != 'REMOVED'{campaign_filter}\nORDER BY {_order_by(granularity, 'metrics.cost_micros DESC')}"
    )


def ad_query(period: ResolvedDateRange, granularity: Granularity, campaign_id: str | None = None) -> str:
    campaign_filter = f" AND campaign.id = {campaign_id}" if campaign_id else ""
    return (
        "SELECT\n  "
        + _select(
            [
                "campaign.id",
                "campaign.name",
                "ad_group.id",
                "ad_group.name",
                "ad_group_ad.ad.id",
                "ad_group_ad.ad.name",
                "ad_group_ad.ad.type",
                "ad_group_ad.status",
                "ad_group_ad.ad.final_urls",
                GRANULARITY_SEGMENT[granularity],
                *METRICS,
            ]
        )
        + f"\nFROM ad_group_ad\nWHERE {period.clause} AND ad_group_ad.status != 'REMOVED'{campaign_filter}\nORDER BY {_order_by(granularity, 'metrics.cost_micros DESC')}"
    )


def keyword_query(period: ResolvedDateRange, granularity: Granularity, campaign_id: str | None = None) -> str:
    campaign_filter = f" AND campaign.id = {campaign_id}" if campaign_id else ""
    return (
        "SELECT\n  "
        + _select(
            [
                "campaign.id",
                "campaign.name",
                "ad_group.id",
                "ad_group.name",
                "ad_group_criterion.criterion_id",
                "ad_group_criterion.keyword.text",
                "ad_group_criterion.keyword.match_type",
                "ad_group_criterion.status",
                "ad_group_criterion.quality_info.quality_score",
                GRANULARITY_SEGMENT[granularity],
                *METRICS,
            ]
        )
        + f"\nFROM keyword_view\nWHERE {period.clause} AND ad_group_criterion.status != 'REMOVED'{campaign_filter}\nORDER BY {_order_by(granularity, 'metrics.cost_micros DESC')}"
    )


def search_terms_query(period: ResolvedDateRange, campaign_id: str | None = None) -> str:
    campaign_filter = f" AND campaign.id = {campaign_id}" if campaign_id else ""
    metrics_block = ",\n  ".join(METRICS)
    return (
        "SELECT\n"
        "  search_term_view.search_term,\n"
        "  search_term_view.status,\n"
        "  campaign.id,\n"
        "  campaign.name,\n"
        "  ad_group.id,\n"
        "  ad_group.name,\n"
        "  segments.keyword.info.text,\n"
        "  segments.keyword.info.match_type,\n"
        f"  {metrics_block}\n"
        "FROM search_term_view\n"
        f"WHERE {period.clause} AND metrics.impressions > 0{campaign_filter}\n"
        "ORDER BY metrics.cost_micros DESC"
    )


def asset_query(period: ResolvedDateRange, campaign_id: str | None = None) -> str:
    campaign_filter = f" AND campaign.id = {campaign_id}" if campaign_id else ""
    metrics_block = ",\n  ".join(METRICS)
    return (
        "SELECT\n"
        "  campaign.id,\n"
        "  campaign.name,\n"
        "  ad_group.id,\n"
        "  ad_group.name,\n"
        "  asset.id,\n"
        "  asset.name,\n"
        "  asset.type,\n"
        "  ad_group_ad_asset_view.field_type,\n"
        "  ad_group_ad_asset_view.performance_label,\n"
        "  ad_group_ad_asset_view.enabled,\n"
        f"  {metrics_block}\n"
        "FROM ad_group_ad_asset_view\n"
        f"WHERE {period.clause}{campaign_filter}\n"
        "ORDER BY metrics.cost_micros DESC"
    )


def conversion_query(period: ResolvedDateRange, granularity: Granularity) -> str:
    return (
        "SELECT\n  "
        + _select(
            [
                "segments.conversion_action",
                "segments.conversion_action_name",
                "segments.conversion_action_category",
                GRANULARITY_SEGMENT[granularity],
                "metrics.conversions",
                "metrics.conversions_value",
                "metrics.all_conversions",
                "metrics.all_conversions_value",
                "metrics.cost_micros",
            ]
        )
        + f"\nFROM customer\nWHERE {period.clause}\nORDER BY {_order_by(granularity, 'metrics.conversions DESC')}"
    )


def dimension_query(period: ResolvedDateRange, dimension: Dimension) -> str:
    segment = DIMENSION_SEGMENT[dimension]
    metrics_block = ",\n  ".join(METRICS)
    return (
        "SELECT\n"
        "  customer.id,\n"
        f"  {segment},\n"
        f"  {metrics_block}\n"
        "FROM customer\n"
        f"WHERE {period.clause}\n"
        "ORDER BY metrics.cost_micros DESC"
    )


def ensure_read_only_gaql(query: str) -> str:
    """Validate that a raw GAQL query is a single read-only SELECT statement."""
    normalized = re.sub(r";\s*$", "", query.strip())
    if not re.match(r"^SELECT\s", normalized, re.IGNORECASE):
        raise AppError("INVALID_GAQL", "A consulta GAQL deve iniciar com SELECT.")
    if re.search(r"/\*|--|;", normalized):
        raise AppError("INVALID_GAQL", "Comentários e múltiplas instruções não são permitidos.")
    return normalized
