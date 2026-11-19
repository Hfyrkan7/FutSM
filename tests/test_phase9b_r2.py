"""Phase 9b/R2: date-only conservatism, odds provenance, audit, UTC/local invariants."""
from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone

import pytest

from src.data_loader import _parse_kickoff_details
from src.db_manager import Base, get_session
from src.pattern_engine import find_similar_fixtures, analyze_fixture_1x2_from_db
from scripts.audit_production_data import EXIT_DATA_ERROR, EXIT_OK, audit_database
from tests.factories import add_fixture, add_odds

UTC = timezone.utc


def dt(day, hour=17):
    return datetime(2026, 10, day, hour, tzinfo=UTC)


def test_factory_uses_source_local_day_even_when_utc_day_differs():
    with get_session() as session:
        fixture = add_fixture(
            session, home="A", away="B",
            kickoff_utc=datetime(2026, 6, 1, 23, 30, tzinfo=UTC),
            timezone_name="Europe/London",
        )
        assert fixture.kickoff_date == date(2026, 6, 2)
        assert fixture.kickoff_time_raw == "00:30"


def test_factory_refuses_inconsistent_local_date():
    with get_session() as session:
        with pytest.raises(ValueError, match="local calendar"):
            add_fixture(session, kickoff_utc=dt(20), kickoff_date=date(2026, 10, 19), timezone_name="UTC")


def test_date_only_target_includes_older_day_and_excludes_same_day():
    with get_session() as session:
        target = add_fixture(session, home="Target", away="Opponent", kickoff_date=date(2026, 10, 20), status="scheduled", goals=None)
        early = add_fixture(session, home="A", away="B", kickoff_date=date(2026, 10, 18))
        same = add_fixture(session, home="C", away="D", kickoff_date=date(2026, 10, 20))
        for f in (target, early, same):
            add_odds(session, f, basis="unknown")
        result = find_similar_fixtures(session, target.id)
        assert result["parameters"]["as_of_mode"] == "date"
        assert result["parameters"]["odds_time_policy"] == "kickoff_convention"
        assert [r["fixture_id"] for r in result["neighbors"]] == [early.id]
        assert result["neighbors"][0]["kickoff_utc"] is None
        assert result["odds_captured_at"] is None
        assert any("doğrulanmadı" in w for w in result["warnings"])
        assert same.id not in [r["fixture_id"] for r in result["neighbors"]]


def test_date_mode_explicit_date_is_recorded_in_audit_trail():
    with get_session() as session:
        target = add_fixture(session, home="Target", away="Opponent", kickoff_utc=dt(20), timezone_name="UTC")
        add_odds(session, target, basis="kickoff_proxy", captured_at=dt(20))
        result = find_similar_fixtures(session, target.id, as_of=date(2026, 10, 20))
        assert result["parameters"]["as_of_mode"] == "date"
        assert result["parameters"]["as_of"] == "2026-10-20"


def test_strict_policy_excludes_proxy_and_unknown():
    with get_session() as session:
        target = add_fixture(session, home="Target", away="Opponent", kickoff_utc=dt(20), timezone_name="UTC")
        add_odds(session, target, basis="kickoff_proxy", captured_at=dt(20))
        result = find_similar_fixtures(session, target.id, odds_time_policy="strict")
        assert "error" in result


def test_strict_policy_uses_only_recorded_before_cutoff():
    with get_session() as session:
        target = add_fixture(session, home="Target", away="Opponent", kickoff_utc=dt(20), timezone_name="UTC")
        add_odds(session, target, basis="kickoff_proxy", captured_at=dt(20))
        add_odds(session, target, basis="recorded", captured_at=dt(19), odds=(2.1, 3.2, 3.7))
        add_odds(session, target, basis="recorded", captured_at=dt(21), odds=(4.5, 5.0, 6.0))
        result = find_similar_fixtures(session, target.id, odds_time_policy="strict")
        assert "error" not in result
        assert result["odds_captured_at_basis"] == "recorded"
        assert result["odds_captured_at"] == dt(19).isoformat()
        assert result["parameters"]["as_of_mode"] == "utc"


def test_date_only_strict_excludes_same_day_recording():
    with get_session() as session:
        target = add_fixture(session, home="Target", away="Opponent", kickoff_date=date(2026, 10, 20), status="scheduled", goals=None)
        add_odds(session, target, basis="recorded", captured_at=dt(20, 8))
        assert "error" in find_similar_fixtures(session, target.id, odds_time_policy="strict")
        add_odds(session, target, basis="recorded", captured_at=dt(19, 8))
        result = find_similar_fixtures(session, target.id, odds_time_policy="strict")
        assert result["odds_captured_at"] == dt(19, 8).isoformat()


def test_utc_mode_without_target_utc_requires_explicit_cutoff():
    with get_session() as session:
        target = add_fixture(session, home="Target", away="Opponent", kickoff_date=date(2026, 10, 20))
        with pytest.raises(ValueError, match="doğrulanmış"):
            find_similar_fixtures(session, target.id, as_of_mode="utc")


def test_unknown_kickoff_candidate_uses_date_cutoff_without_utc_guess():
    with get_session() as session:
        target = add_fixture(session, home="Target", away="Opponent", kickoff_utc=dt(20), timezone_name="UTC")
        past = add_fixture(session, home="Past", away="Two", kickoff_date=date(2026, 10, 18), kickoff_time_raw="22:00")
        same = add_fixture(session, home="Same", away="Day", kickoff_date=date(2026, 10, 20), kickoff_time_raw="01:00")
        for f in (target, past, same):
            add_odds(session, f, basis="unknown" if f is not target else "kickoff_proxy",
                     captured_at=dt(20) if f is target else None)
        result = find_similar_fixtures(session, target.id)
        assert past.id in {n["fixture_id"] for n in result["neighbors"]}
        assert same.id not in {n["fixture_id"] for n in result["neighbors"]}
        assert result["neighbors"][0]["kickoff_utc"] is None


def test_unverified_nearby_twin_is_excluded():
    with get_session() as session:
        target = add_fixture(session, home="Target", away="Opponent", kickoff_date=date(2026, 10, 20))
        twin = add_fixture(session, home=" target ", away="opponent", kickoff_date=date(2026, 10, 19))
        add_odds(session, target)
        add_odds(session, twin)
        result = find_similar_fixtures(session, target.id)
        assert result["excluded"]["twin_fixture"] == 1


def test_invalid_time_modes_or_naive_cutoff_rejected():
    with get_session() as session:
        target = add_fixture(session, home="Target", away="Opponent", kickoff_utc=dt(20), timezone_name="UTC")
        for args in (
            {"as_of_mode": "guess"}, {"odds_time_policy": "lenient"},
            {"as_of": datetime(2026, 10, 20, 17)},
        ):
            with pytest.raises(ValueError):
                find_similar_fixtures(session, target.id, **args)


@pytest.mark.parametrize("raw_date, raw_time", [
    ("25/10/2026", "01:30"),  # ambiguous when clocks go back
    ("29/03/2026", "01:30"),  # nonexistent when clocks go forward
])
def test_loader_does_not_invent_dst_utc(raw_date, raw_time):
    local, raw, known, basis, zone, utc = _parse_kickoff_details(
        {"Date": raw_date, "Time": raw_time}, "Europe/London"
    )
    assert raw == raw_time and known
    assert basis == "unknown" and zone is None and utc is None


def test_audit_flags_verified_local_date_mismatch(tmp_path, capsys):
    path = tmp_path / "audit.db"
    from sqlalchemy import create_engine
    e = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(e)
    e.dispose()
    with sqlite3.connect(path) as conn:
        conn.execute("""
            INSERT INTO fixtures (
                source, league, home_team, away_team, kickoff_date,
                kickoff_time_raw, kickoff_utc, kickoff_tz_name,
                kickoff_time_known, kickoff_tz_basis, status
            ) VALUES (
                'test', 'T1', 'A', 'B', '2026-06-01',
                '00:30', '2026-06-01 23:30:00', 'Europe/London',
                1, 'verified', 'finished'
            )
        """)
    assert audit_database(path, metadata=Base.metadata) == EXIT_DATA_ERROR
    assert "verified kickoff local date/time mismatches: 1" in capsys.readouterr().out


def test_audit_healthy_empty_database(tmp_path):
    from sqlalchemy import create_engine
    path = tmp_path / "empty.db"
    e = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(e)
    e.dispose()
    assert audit_database(path, metadata=Base.metadata) == EXIT_OK


def test_audit_rejects_unknown_quality_flags(tmp_path, capsys):
    from sqlalchemy import create_engine
    path = tmp_path / "unknown_flag.db"
    e = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(e)
    e.dispose()
    with sqlite3.connect(path) as conn:
        conn.execute("""
            INSERT INTO fixtures (
                source,league,home_team,away_team,kickoff_date,
                kickoff_time_known,kickoff_tz_basis,status
            ) VALUES ('test','T1','A','B','2026-01-01',0,'not_applicable','finished')
        """)
        conn.execute("""
            INSERT INTO fixture_quality_flags (
                fixture_id, provider, team_side, flag, details_json, rule_version
            ) VALUES (1,'test','home','nonexistent_flag','{}','v1')
        """)
    assert audit_database(path, metadata=Base.metadata) == EXIT_DATA_ERROR
    assert "invalid/unknown quality flags: 1" in capsys.readouterr().out


def test_single_fixture_analysis_accepts_date_only_market_without_fake_capture_time():
    with get_session() as session:
        target = add_fixture(session, kickoff_date=date(2026, 10, 20))
        add_odds(session, target, basis="unknown")
        report = analyze_fixture_1x2_from_db(session, target.id)
        assert report["odds_captured_at"] is None
        assert report["odds_captured_at_basis"] == "unknown"
        assert report["as_of_mode"] == "date"
        assert "error" in analyze_fixture_1x2_from_db(session, target.id, odds_time_policy="strict")


def test_audit_detects_broken_odds_capture_basis(tmp_path, capsys):
    from sqlalchemy import create_engine
    path = tmp_path / "odds_basis.db"
    e = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(e)
    e.dispose()
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute("""
            INSERT INTO fixtures (
                source,league,home_team,away_team,kickoff_date,
                kickoff_time_known,kickoff_tz_basis,status
            ) VALUES ('test','T1','A','B','2026-01-01',0,'not_applicable','finished')
        """)
        conn.execute("""
            INSERT INTO odds_snapshots (
                fixture_id, bookmaker, market, selection, odds,
                captured_at_basis, captured_at
            ) VALUES (1,'Bet365','1X2','1',2.0,'unknown','2026-01-01 12:00:00')
        """)
    assert audit_database(path, metadata=Base.metadata) == EXIT_DATA_ERROR
    assert "invalid odds capture basis rows: 1" in capsys.readouterr().out


def test_stale_quality_flag_is_informational_only(tmp_path, capsys):
    from sqlalchemy import create_engine
    path = tmp_path / "stale_flag.db"
    e = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(e)
    e.dispose()
    with sqlite3.connect(path) as conn:
        conn.execute("""
            INSERT INTO fixtures (
                source,league,home_team,away_team,kickoff_date,
                kickoff_time_known,kickoff_tz_basis,status
            ) VALUES ('test','T1','A','B','2026-01-01',0,'not_applicable','finished')
        """)
        for name, value in (("shots", 10), ("shots_on_target", 9)):
            conn.execute("""
                INSERT INTO fixture_stats (
                    fixture_id,team_side,stat_name,stat_value,
                    provider,period,collected_at
                ) VALUES (1,'home',?,?, 'test','full_time',NULL)
            """, (name, value))
        conn.execute("""
            INSERT INTO fixture_quality_flags (
                fixture_id,provider,team_side,flag,details_json,rule_version
            ) VALUES (1,'test','home','home_shots_on_target_gt_shots','{}','v1')
        """)
    assert audit_database(path, metadata=Base.metadata) == EXIT_OK
    assert "stale quality flags (informational): 1" in capsys.readouterr().out
