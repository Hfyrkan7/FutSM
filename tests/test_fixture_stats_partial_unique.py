from datetime import date, datetime, timezone
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.db_manager import Fixture, FixtureStats, SessionLocal


def _fixture(session):
    item = Fixture(
        kickoff_date=date(2026, 1, 1),
        kickoff_time_raw="00:00",
        kickoff_time_known=True,
        kickoff_tz_basis="verified",
        kickoff_tz_name="UTC",
        league="Partial Index Test",
        home_team="Home FC",
        away_team="Away FC",
        kickoff_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    session.add(item)
    session.flush()
    return item


def _stat(fixture_id, *, provider="provider_a", period="full_time", value=0.0, collected_at=None):
    return FixtureStats(
        fixture_id=fixture_id,
        team_side="home",
        stat_name="xg",
        stat_value=value,
        provider=provider,
        period=period,
        collected_at=collected_at,
    )


def test_duplicate_untimestamped_stat_is_rejected():
    with SessionLocal() as session:
        fixture = _fixture(session)
        session.add(_stat(fixture.id, value=0.0))
        session.commit()

        session.add(_stat(fixture.id, value=None))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_untimestamped_stats_allow_different_provider_or_period():
    with SessionLocal() as session:
        fixture = _fixture(session)
        session.add_all([
            _stat(fixture.id, provider="provider_a"),
            _stat(fixture.id, provider="provider_b"),
            _stat(fixture.id, provider="provider_a", period="first_half"),
        ])
        session.commit()

        rows = session.scalars(
            select(FixtureStats).where(FixtureStats.fixture_id == fixture.id)
        ).all()
        assert len(rows) == 3


def test_timestamped_captures_are_not_restricted_by_partial_index():
    with SessionLocal() as session:
        fixture = _fixture(session)
        session.add_all([
            _stat(fixture.id, collected_at=datetime(2026, 1, 1, 12, tzinfo=timezone.utc)),
            _stat(fixture.id, collected_at=datetime(2026, 1, 1, 13, tzinfo=timezone.utc)),
        ])
        session.commit()

        rows = session.scalars(
            select(FixtureStats).where(FixtureStats.fixture_id == fixture.id)
        ).all()
        assert len(rows) == 2


def test_zero_and_null_values_remain_distinct():
    with SessionLocal() as session:
        fixture = _fixture(session)
        session.add_all([
            _stat(fixture.id, provider="provider_a", value=0.0),
            _stat(fixture.id, provider="provider_b", value=None),
        ])
        session.commit()

        values = session.scalars(
            select(FixtureStats.stat_value).where(FixtureStats.fixture_id == fixture.id)
        ).all()
        assert set(values) == {0.0, None}
        