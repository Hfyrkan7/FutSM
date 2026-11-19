"""Centralized Phase 9b/R2 test factories with source-local kickoff dates."""
from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from src.db_manager import Fixture, OddsSnapshot


def add_fixture(
    session,
    *,
    home="R2 Home",
    away="R2 Away",
    kickoff_utc: datetime | None = None,
    kickoff_date: date | None = None,
    kickoff_time_raw: str | None = None,
    timezone_name: str | None = None,
    status="finished",
    goals=(1, 0),
    league="T1",
    source="football_data",
):
    """Insert a fixture without guessing its time or timezone.

    Three states:
    1) date-only: date, no raw/timezone/UTC
    2) time known, unverified: date + raw, no timezone/UTC
    3) verified: aware UTC + timezone, compute *local* date and raw time
    """
    if kickoff_utc is not None:
        if timezone_name is None or kickoff_utc.tzinfo is None:
            raise ValueError("Verified fixtures require an aware UTC and timezone name")
        local = kickoff_utc.astimezone(ZoneInfo(timezone_name))
        if kickoff_date is not None and kickoff_date != local.date():
            raise ValueError("kickoff_date must equal local calendar date")
        if kickoff_time_raw is not None and kickoff_time_raw != local.strftime("%H:%M"):
            raise ValueError("kickoff_time_raw must equal verified local time")
        kickoff_date = local.date()
        kickoff_time_raw = local.strftime("%H:%M")
        kickoff_time_known = True
        kickoff_tz_basis = "verified"
    elif kickoff_time_raw is not None:
        if kickoff_date is None or timezone_name is not None:
            raise ValueError("Unknown timezone fixture requires local date and no tz name")
        kickoff_time_known = True
        kickoff_tz_basis = "unknown"
    else:
        if kickoff_date is None or timezone_name is not None:
            raise ValueError("Date-only fixture requires date and no time zone")
        kickoff_time_known = False
        kickoff_tz_basis = "not_applicable"
    fixture = Fixture(
        source=source, league=league, season="2026-2027",
        home_team=home, away_team=away,
        kickoff_date=kickoff_date, kickoff_time_raw=kickoff_time_raw,
        kickoff_time_known=kickoff_time_known,
        kickoff_tz_basis=kickoff_tz_basis, kickoff_tz_name=timezone_name,
        kickoff_utc=kickoff_utc,
        status=status,
        home_goals=goals[0] if goals is not None else None,
        away_goals=goals[1] if goals is not None else None,
    )
    session.add(fixture)
    session.flush()
    return fixture


def add_odds(session, fixture, *, basis="unknown", captured_at=None,
             odds=(2.0, 3.4, 3.8), bookmaker="Bet365"):
    """Insert one complete, same-basis 1X2 group."""
    if basis in ("recorded", "kickoff_proxy") and captured_at is None:
        raise ValueError("Recorded/proxy odds require a capture/proxy time")
    if basis == "unknown" and captured_at is not None:
        raise ValueError("Unknown capture basis must have NULL capture time")
    for selection, value in zip(("1", "X", "2"), odds):
        session.add(OddsSnapshot(
            fixture_id=fixture.id, bookmaker=bookmaker, market="1X2",
            selection=selection, odds=value, captured_at=captured_at,
            captured_at_basis=basis, source=fixture.source,
        ))
    session.flush()
