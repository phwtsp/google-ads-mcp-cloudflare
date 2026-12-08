from __future__ import annotations

import pytest

from google_ads_mcp.analytics import compare_summaries, generate_insights
from google_ads_mcp.report import normalize_row, summarize_rows


def daily_row(date: str, cost: float, conversions: float, conversion_value: float) -> dict:
    return {
        "segments": {"date": date},
        "metrics": {
            "impressions": "1000",
            "clicks": "100",
            "costMicros": str(int(cost * 1_000_000)),
            "conversions": str(conversions),
            "conversionsValue": str(conversion_value),
        },
    }


def test_normalizes_micros_and_derives_cpa_and_roas() -> None:
    row = normalize_row(daily_row("2026-08-12", 200, 10, 600))
    assert row["metrics"]["cost"] == 200
    assert row["metrics"]["costPerConversionValue"] == 20
    assert row["metrics"]["roas"] == 3


def test_summarizes_rows_using_weighted_metrics() -> None:
    summary = summarize_rows(
        [
            daily_row("2026-08-11", 100, 5, 300),
            daily_row("2026-08-12", 200, 5, 400),
        ]
    )
    assert summary.cost == 300
    assert summary.conversions == 10
    assert summary.cpa == 30
    assert summary.roas == pytest.approx(700 / 300)


def test_compare_summaries_percent_change() -> None:
    current = summarize_rows([daily_row("2026-08-12", 150, 10, 600)])
    previous = summarize_rows([daily_row("2026-08-11", 100, 5, 300)])
    comparison = compare_summaries(current, previous)
    assert comparison["cost"]["changePercent"] == pytest.approx(50.0)
    assert comparison["conversions"]["changePercent"] == pytest.approx(100.0)


def test_detects_material_deterioration_on_latest_day() -> None:
    insights = generate_insights(
        [
            daily_row("2026-08-10", 100, 10, 500),
            daily_row("2026-08-11", 100, 10, 500),
            daily_row("2026-08-12", 160, 4, 100),
        ]
    )
    codes = {item["code"] for item in insights}
    assert {"COST_SPIKE", "CONVERSION_DROP", "CPA_INCREASE", "ROAS_DROP"}.issubset(codes)
