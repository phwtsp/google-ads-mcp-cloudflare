from __future__ import annotations

from datetime import datetime, timezone

import pytest

from google_ads_mcp.date_range import ExplicitPeriod, LastDaysPeriod, PresetPeriod, resolve_date_range
from google_ads_mcp.errors import AppError

NOW = datetime(2026, 8, 13, 12, 0, 0, tzinfo=timezone.utc)


def test_uses_during_for_supported_last_days() -> None:
    resolved = resolve_date_range(LastDaysPeriod(lastDays=30), NOW)
    assert resolved.clause == "segments.date DURING LAST_30_DAYS"
    assert resolved.start_date == "2026-07-14"
    assert resolved.end_date == "2026-08-12"
    assert resolved.label == "LAST_30_DAYS"


def test_uses_between_for_arbitrary_last_days() -> None:
    resolved = resolve_date_range(LastDaysPeriod(lastDays=45), NOW)
    assert resolved.clause == "segments.date BETWEEN '2026-06-29' AND '2026-08-12'"


def test_uses_between_for_explicit_dates() -> None:
    resolved = resolve_date_range(ExplicitPeriod(startDate="2026-07-01", endDate="2026-07-31"), NOW)
    assert resolved.clause == "segments.date BETWEEN '2026-07-01' AND '2026-07-31'"


def test_supports_presets() -> None:
    resolved = resolve_date_range(PresetPeriod(preset="LAST_MONTH"), NOW)
    assert resolved.clause == "segments.date DURING LAST_MONTH"
    assert resolved.start_date == "2026-07-01"
    assert resolved.end_date == "2026-07-31"


def test_rejects_inverted_and_excessive_ranges() -> None:
    with pytest.raises(AppError, match="startDate não pode ser posterior"):
        resolve_date_range(ExplicitPeriod(startDate="2026-08-02", endDate="2026-08-01"), NOW)

    with pytest.raises(AppError) as exc_info:
        resolve_date_range(ExplicitPeriod(startDate="2024-01-01", endDate="2026-08-13"), NOW)
    assert exc_info.value.code == "DATE_RANGE_TOO_LARGE"
