"""Read-only adapter: SQLAlchemy Fixture and OddsSnapshot -> F-05 contract.

No DB session is opened here. Critical: result_available_at MUST be provided
by a verified result feed; neither kickoff+3h nor finish time is invented.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from src.f05_comparison import F05Error


def _iso_db_utc(value: Any, *, verified: bool) -> str | None:
    if value is None:
        return None
    if not isinstance(value, datetime):
        raise F05Error("Database kickoff/capture time must be datetime")
    if value.tzinfo is None:
        # SQLite strips tzinfo from DateTime columns; the FutSM DB contract
        # explicitly stores UTC values. Never apply this to arbitrary CSV input.
        if not verified:
            return None
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def from_db_fixture(
    fixture: Any,
    snapshots: Iterable[Any],
    *,
    result_available_at: datetime | str | None = None,
    features: Mapping[str, Any] | None = None,
    feature_available_at: Mapping[str, datetime | str] | None = None,
) -> dict[str, Any]:
    """Build a canonical match, preserving odds timestamps and missingness.

    All 1/X/2 selections must share bookmaker, market, odds_type, capture
    basis and timestamp. Conflicting duplicate selections invalidate that group.
    """
    basis = getattr(fixture, "kickoff_tz_basis", None)
    kickoff = _iso_db_utc(getattr(fixture, "kickoff_utc", None), verified=basis == "verified")
    kickoff_day = getattr(fixture, "kickoff_date", None)
    kickoff_day = kickoff_day.isoformat() if hasattr(kickoff_day, "isoformat") else None
    home = getattr(fixture, "home_goals", None)
    away = getattr(fixture, "away_goals", None)
    outcome = None
    if home is not None and away is not None and getattr(fixture, "status", None) == "finished":
        outcome = "1" if home > away else "2" if home < away else "X"
    groups: dict[tuple, dict[str, Any]] = {}
    rejected_groups: set[tuple] = set()
    for row in snapshots:
        if getattr(row, "market", None) != "1X2":
            continue
        raw_type = getattr(row, "odds_type", "unknown")
        market_type = {"closing": "closing", "opening": "pre_match", "pre_match": "pre_match"}.get(raw_type, "unknown")
        capture_basis = getattr(row, "captured_at_basis", "unknown")
        captured = _iso_db_utc(getattr(row, "captured_at", None), verified=capture_basis in {"recorded", "kickoff_proxy"})
        key = (getattr(row, "bookmaker", ""), market_type, capture_basis, captured)
        selected = getattr(row, "selection", None)
        if selected not in {"1", "X", "2"}:
            rejected_groups.add(key)
            continue
        group = groups.setdefault(key, {})
        value = getattr(row, "odds", None)
        if selected in group:  # even equal duplicate rows are not silently reconciled
            rejected_groups.add(key)
            continue
        group[selected] = value

    grouped = []
    for (bookmaker, market_type, capture_basis, captured), odds in sorted(
        groups.items(), key=lambda item: tuple(str(x) for x in item[0])
    ):
        key = (bookmaker, market_type, capture_basis, captured)
        if key in rejected_groups or set(odds) != {"1", "X", "2"}:
            continue
        grouped.append({
            "bookmaker": bookmaker, "market_type": market_type,
            "captured_at_basis": capture_basis, "captured_at": captured,
            "kickoff_utc": kickoff, "odds_1x2": odds,
        })
    if isinstance(result_available_at, datetime):
        if result_available_at.tzinfo is None or result_available_at.utcoffset() is None:
            raise F05Error("result_available_at must have an explicit timezone")
        result_available_at = result_available_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return {
        "fixture_id": str(getattr(fixture, "id", "")),
        "source": getattr(fixture, "source", None),
        "league": getattr(fixture, "league", None),
        "season": getattr(fixture, "season", None),
        "kickoff_date": kickoff_day,
        "kickoff_utc": kickoff, "kickoff_tz_basis": basis,
        "outcome": outcome, "result_available_at": result_available_at,
        "features": dict(features or {}),
        "feature_available_at": dict(feature_available_at or {}),
        "market_snapshots": grouped,
    }
