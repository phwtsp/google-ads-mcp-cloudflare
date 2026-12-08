"""Deterministic period comparisons and anomaly detection insights."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Literal

from .report import GoogleAdsRow, PerformanceSummary, summarize_rows


def _percent_change(current: float | None, previous: float | None) -> float | None:
    if current is None or previous is None or previous == 0:
        return None
    return ((current - previous) / abs(previous)) * 100.0


def compare_summaries(current: PerformanceSummary, previous: PerformanceSummary) -> dict[str, Any]:
    """Compare two PerformanceSummary instances and return percent deltas."""
    current_dict = current.to_dict()
    previous_dict = previous.to_dict()
    return {
        metric: {
            "current": current_dict[metric],
            "previous": previous_dict[metric],
            "changePercent": _percent_change(current_dict[metric], previous_dict[metric]),
        }
        for metric in current_dict
    }


def _segment_date(row: GoogleAdsRow) -> str:
    segments = row.get("segments")
    if isinstance(segments, dict):
        return str(segments.get("date") or "")
    return ""


def _average_summary(rows: list[GoogleAdsRow]) -> PerformanceSummary:
    summary = summarize_rows(rows)
    count = len(rows) or 1
    return replace(
        summary,
        impressions=summary.impressions / count,
        clicks=summary.clicks / count,
        cost=summary.cost / count,
        conversions=summary.conversions / count,
        conversion_value=summary.conversion_value / count,
    )


def _add_change_insight(
    insights: list[dict[str, Any]],
    *,
    code: str,
    severity: str,
    latest_value: float | None,
    baseline_value: float | None,
    threshold: float,
    direction: Literal["increase", "decrease"],
    message: str,
) -> None:
    change = _percent_change(latest_value, baseline_value)
    triggered = change is not None and (
        change >= threshold if direction == "increase" else change <= -threshold
    )
    if triggered:
        insights.append(
            {
                "severity": severity,
                "code": code,
                "message": message,
                "changePercent": change,
                "latest": latest_value,
                "baseline": baseline_value,
            }
        )


def generate_insights(rows: list[GoogleAdsRow]) -> list[dict[str, Any]]:
    """Detect cost spikes, conversion drops, CPA increases, and ROAS drops on the latest day."""
    if len(rows) < 2:
        return [
            {
                "severity": "info",
                "code": "INSUFFICIENT_HISTORY",
                "message": "São necessários pelo menos dois dias para gerar tendências.",
            }
        ]
    ordered = sorted(rows, key=_segment_date)
    latest = ordered[-1]
    baseline_rows = ordered[:-1]
    latest_metrics = summarize_rows([latest])
    baseline_daily = _average_summary(baseline_rows)

    insights: list[dict[str, Any]] = []
    _add_change_insight(
        insights,
        code="COST_SPIKE",
        severity="warning",
        latest_value=latest_metrics.cost,
        baseline_value=baseline_daily.cost,
        threshold=30.0,
        direction="increase",
        message="O custo do último dia aumentou significativamente.",
    )
    _add_change_insight(
        insights,
        code="CONVERSION_DROP",
        severity="warning",
        latest_value=latest_metrics.conversions,
        baseline_value=baseline_daily.conversions,
        threshold=30.0,
        direction="decrease",
        message="As conversões do último dia caíram significativamente.",
    )
    _add_change_insight(
        insights,
        code="CPA_INCREASE",
        severity="critical",
        latest_value=latest_metrics.cpa,
        baseline_value=baseline_daily.cpa,
        threshold=30.0,
        direction="increase",
        message="O CPA do último dia está acima da média anterior.",
    )
    _add_change_insight(
        insights,
        code="ROAS_DROP",
        severity="critical",
        latest_value=latest_metrics.roas,
        baseline_value=baseline_daily.roas,
        threshold=25.0,
        direction="decrease",
        message="O ROAS do último dia está abaixo da média anterior.",
    )
    if not insights:
        insights.append(
            {
                "severity": "info",
                "code": "STABLE",
                "message": "Nenhuma variação relevante foi detectada no último dia.",
            }
        )
    return insights
