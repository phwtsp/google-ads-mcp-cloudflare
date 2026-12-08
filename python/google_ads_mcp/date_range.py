"""Date range resolution matching the Google Ads MCP GAQL contract."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Union

from pydantic import BaseModel, ConfigDict, Field

from .errors import AppError

DatePreset = Literal[
    "TODAY",
    "YESTERDAY",
    "LAST_7_DAYS",
    "LAST_14_DAYS",
    "LAST_30_DAYS",
    "THIS_MONTH",
    "LAST_MONTH",
    "THIS_WEEK_MON_TODAY",
    "LAST_WEEK_MON_SUN",
]

DIRECT_PRESETS: frozenset[str] = frozenset(
    {
        "TODAY",
        "YESTERDAY",
        "LAST_7_DAYS",
        "LAST_14_DAYS",
        "LAST_30_DAYS",
        "THIS_MONTH",
        "LAST_MONTH",
        "THIS_WEEK_MON_TODAY",
        "LAST_WEEK_MON_SUN",
    }
)


class PresetPeriod(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preset: DatePreset = Field(..., description="Preset oficial de período GAQL.")


class LastDaysPeriod(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lastDays: int = Field(..., ge=1, le=365, description="Quantidade de dias anteriores até ontem (1 a 365).")


class ExplicitPeriod(BaseModel):
    model_config = ConfigDict(extra="forbid")
    startDate: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="Data inicial YYYY-MM-DD.")
    endDate: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="Data final YYYY-MM-DD.")


PeriodInput = Union[PresetPeriod, LastDaysPeriod, ExplicitPeriod]


@dataclass(frozen=True)
class ResolvedDateRange:
    clause: str
    start_date: str
    end_date: str
    label: str


def _parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise AppError("INVALID_DATE", f"Data inválida: {value}. Use YYYY-MM-DD.") from exc


def _preset_bounds(preset: str, current: date) -> tuple[date, date]:
    yesterday = current - timedelta(days=1)
    if preset == "TODAY":
        return current, current
    if preset == "YESTERDAY":
        return yesterday, yesterday
    if preset.startswith("LAST_") and preset.endswith("_DAYS"):
        days = int(preset.split("_")[1])
        return current - timedelta(days=days), yesterday
    if preset == "THIS_MONTH":
        return date(current.year, current.month, 1), current
    if preset == "LAST_MONTH":
        first_of_this_month = date(current.year, current.month, 1)
        last_of_prev_month = first_of_this_month - timedelta(days=1)
        return date(last_of_prev_month.year, last_of_prev_month.month, 1), last_of_prev_month
    # Python weekday(): Monday=0 .. Sunday=6
    this_monday = current - timedelta(days=current.weekday())
    if preset == "THIS_WEEK_MON_TODAY":
        return this_monday, current
    return this_monday - timedelta(days=7), this_monday - timedelta(days=1)


def resolve_date_range(
    period: PeriodInput | dict[str, object],
    now: datetime | date | None = None,
) -> ResolvedDateRange:
    """Resolve preset, lastDays, or explicit startDate/endDate into a GAQL WHERE clause."""
    if isinstance(now, datetime):
        current = now.astimezone(timezone.utc).date()
    elif isinstance(now, date):
        current = now
    else:
        current = datetime.now(timezone.utc).date()

    if isinstance(period, dict):
        if "preset" in period and len(period) == 1:
            period = PresetPeriod.model_validate(period)
        elif "lastDays" in period and len(period) == 1:
            period = LastDaysPeriod.model_validate(period)
        elif "startDate" in period and "endDate" in period and len(period) == 2:
            period = ExplicitPeriod.model_validate(period)
        else:
            raise AppError("INVALID_PERIOD", "Informe exatamente preset, lastDays, ou startDate/endDate.")

    if isinstance(period, PresetPeriod):
        if period.preset not in DIRECT_PRESETS:
            raise AppError("INVALID_DATE_PRESET", "Preset de data não suportado.")
        start, end = _preset_bounds(period.preset, current)
        return ResolvedDateRange(
            clause=f"segments.date DURING {period.preset}",
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            label=period.preset,
        )

    if isinstance(period, LastDaysPeriod):
        if period.lastDays < 1 or period.lastDays > 365:
            raise AppError("INVALID_LAST_DAYS", "lastDays deve ser um inteiro entre 1 e 365.")
        end = current - timedelta(days=1)
        start = end - timedelta(days=period.lastDays - 1)
        preset_label = f"LAST_{period.lastDays}_DAYS"
        clause = (
            f"segments.date DURING {preset_label}"
            if period.lastDays in (7, 14, 30)
            else f"segments.date BETWEEN '{start.isoformat()}' AND '{end.isoformat()}'"
        )
        return ResolvedDateRange(
            clause=clause,
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            label=preset_label,
        )

    start = _parse_iso_date(period.startDate)
    end = _parse_iso_date(period.endDate)
    if start > end:
        raise AppError("INVALID_DATE_RANGE", "startDate não pode ser posterior a endDate.")
    if (end - start).days > 730:
        raise AppError("DATE_RANGE_TOO_LARGE", "O período máximo é de 731 dias.")
    return ResolvedDateRange(
        clause=f"segments.date BETWEEN '{period.startDate}' AND '{period.endDate}'",
        start_date=period.startDate,
        end_date=period.endDate,
        label=f"{period.startDate}/{period.endDate}",
    )
