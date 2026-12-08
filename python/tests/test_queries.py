from __future__ import annotations

import pytest

from google_ads_mcp.date_range import ExplicitPeriod, resolve_date_range
from google_ads_mcp.errors import AppError
from google_ads_mcp.queries import (
    account_query,
    campaign_query,
    dimension_query,
    ensure_read_only_gaql,
)


def test_campaign_query_adds_daily_segmentation_and_status_filter() -> None:
    date_range = resolve_date_range(ExplicitPeriod(startDate="2026-08-01", endDate="2026-08-12"))
    query = campaign_query(date_range, "daily", False)
    assert "segments.date" in query
    assert "campaign.status != 'REMOVED'" in query
    assert "ORDER BY segments.date ASC" in query


def test_account_and_dimension_queries() -> None:
    date_range = resolve_date_range(ExplicitPeriod(startDate="2026-08-01", endDate="2026-08-12"))
    assert "FROM customer" in account_query(date_range, "summary")
    assert "segments.device" in dimension_query(date_range, "device")


def test_ensure_read_only_gaql() -> None:
    assert ensure_read_only_gaql("SELECT campaign.id FROM campaign;") == "SELECT campaign.id FROM campaign"

    with pytest.raises(AppError, match="SELECT"):
        ensure_read_only_gaql("UPDATE campaign SET name = 'x'")

    with pytest.raises(AppError, match="múltiplas instruções"):
        ensure_read_only_gaql("SELECT campaign.id FROM campaign; SELECT customer.id FROM customer")

    with pytest.raises(AppError, match="múltiplas instruções"):
        ensure_read_only_gaql("SELECT campaign.id FROM campaign -- comment")
