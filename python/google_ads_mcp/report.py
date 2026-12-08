"""Report execution, row normalization, and summary aggregation."""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from typing import Any, Callable

from .config import Settings, resolve_customer_id
from .date_range import PeriodInput, ResolvedDateRange, resolve_date_range
from .client import GoogleAdsClient

GoogleAdsRow = dict[str, Any]


@dataclass(frozen=True)
class PerformanceSummary:
    impressions: float
    clicks: float
    cost: float
    conversions: float
    conversion_value: float
    ctr: float | None
    average_cpc: float | None
    cpa: float | None
    roas: float | None

    def to_dict(self) -> dict[str, float | None]:
        return {
            "impressions": self.impressions,
            "clicks": self.clicks,
            "cost": self.cost,
            "conversions": self.conversions,
            "conversionValue": self.conversion_value,
            "ctr": self.ctr,
            "averageCpc": self.average_cpc,
            "cpa": self.cpa,
            "roas": self.roas,
        }


def number_value(value: Any) -> float:
    """Safely convert Google Ads numeric or string metric fields to float."""
    if value is None or value == "" or isinstance(value, bool):
        return 0.0
    try:
        result = float(value)
    except (TypeError, ValueError):
        return 0.0
    return result if math.isfinite(result) else 0.0


def micros(value: Any) -> float:
    return number_value(value) / 1_000_000.0


def normalize_row(row: GoogleAdsRow) -> GoogleAdsRow:
    """Clone row and attach decimal cost, averageCpcValue, costPerConversionValue, and roas."""
    normalized = copy.deepcopy(row)
    metrics = normalized.get("metrics")
    if not isinstance(metrics, dict):
        return normalized
    cost = micros(metrics.get("costMicros"))
    conversion_value = number_value(metrics.get("conversionsValue"))
    conversions = number_value(metrics.get("conversions"))
    metrics["cost"] = cost
    metrics["averageCpcValue"] = micros(metrics.get("averageCpc"))
    metrics["costPerConversionValue"] = cost / conversions if conversions > 0 else None
    metrics["roas"] = conversion_value / cost if cost > 0 else None
    return normalized


def summarize_rows(rows: list[GoogleAdsRow]) -> PerformanceSummary:
    """Aggregate rows using weighted totals for CTR, CPC, CPA, and ROAS."""
    impressions = 0.0
    clicks = 0.0
    cost = 0.0
    conversions = 0.0
    conversion_value = 0.0

    for row in rows:
        metrics = row.get("metrics")
        if not isinstance(metrics, dict):
            continue
        impressions += number_value(metrics.get("impressions"))
        clicks += number_value(metrics.get("clicks"))
        cost += micros(metrics.get("costMicros"))
        conversions += number_value(metrics.get("conversions"))
        conversion_value += number_value(metrics.get("conversionsValue"))

    return PerformanceSummary(
        impressions=impressions,
        clicks=clicks,
        cost=cost,
        conversions=conversions,
        conversion_value=conversion_value,
        ctr=clicks / impressions if impressions > 0 else None,
        average_cpc=cost / clicks if clicks > 0 else None,
        cpa=cost / conversions if conversions > 0 else None,
        roas=conversion_value / cost if cost > 0 else None,
    )


async def run_report(
    client: GoogleAdsClient,
    settings: Settings,
    customer_id: str,
    period_input: PeriodInput | dict[str, Any],
    max_rows: int,
    build_query: Callable[[ResolvedDateRange], str],
) -> dict[str, Any]:
    """Resolve date range and customer ID, execute GAQL search, and normalize rows."""
    period = resolve_date_range(period_input)
    clean_id = resolve_customer_id(customer_id, settings.accounts_json)
    result = await client.search(clean_id, build_query(period), max_rows or 500)
    return {
        "period": {
            "label": period.label,
            "startDate": period.start_date,
            "endDate": period.end_date,
        },
        "rowCount": len(result["rows"]),
        "truncated": result["truncated"],
        "rows": [normalize_row(row) for row in result["rows"]],
    }
