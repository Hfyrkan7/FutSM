from datetime import date, datetime, timezone
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from src.db_manager import Fixture, FixtureStats, SessionLocal


def create_fixture(session):
    fixture = Fixture(
        kickoff_date=date(2026, 1, 1),
        kickoff_time_raw="00:00",
        kickoff_time_known=True,
        kickoff_tz_basis="verified",
        kickoff_tz_name="UTC",
        league="Test League",
        home_team="Home FC",
        away_team="Away FC",
        kickoff_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    session.add(fixture)
    session.flush()
    return fixture


def test_fixture_stats_preserve_zero_null_and_multiple_captures():
    with SessionLocal() as session:
        fixture = create_fixture(session)

        session.add_all([
            FixtureStats(
                fixture_id=fixture.id,
                team_side="home",
                stat_name="xg",
                stat_value=0.0,
                provider="provider_a",
            ),
            FixtureStats(
                fixture_id=fixture.id,
                team_side="home",
                stat_name="xg",
                stat_value=None,
                provider="provider_b",
            ),
            FixtureStats(
                fixture_id=fixture.id,
                team_side="home",
                stat_name="xg",
                stat_value=1.25,
                provider="provider_a",
                collected_at=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
            ),
        ])
        session.commit()

        rows = session.scalars(
            select(FixtureStats).where(
                FixtureStats.fixture_id == fixture.id
            )
        ).all()

        assert len(rows) == 3
        assert {row.stat_value for row in rows} == {0.0, None, 1.25}
        assert {row.provider for row in rows} == {
            "provider_a",
            "provider_b",
        }
        assert all(row.period == "full_time" for row in rows)


def test_fixture_stats_reject_invalid_team_side():
    with SessionLocal() as session:
        fixture = create_fixture(session)

        session.add(
            FixtureStats(
                fixture_id=fixture.id,
                team_side="neutral",
                stat_name="xg",
                stat_value=1.0,
                provider="provider_a",
            )
        )

        with pytest.raises(IntegrityError):
            session.commit()

        session.rollback()


def test_fixture_delete_cascades_to_fixture_stats():
    with SessionLocal() as session:
        fixture = create_fixture(session)
        fixture_id = fixture.id

        session.add(
            FixtureStats(
                fixture_id=fixture_id,
                team_side="home",
                stat_name="shots",
                stat_value=5,
                provider="provider_a",
            )
        )
        session.commit()

        session.delete(fixture)
        session.commit()

        remaining = session.scalar(
            select(func.count()).select_from(FixtureStats).where(
                FixtureStats.fixture_id == fixture_id
            )
        )


        assert remaining == 0