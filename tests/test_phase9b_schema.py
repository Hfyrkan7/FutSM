import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from src.db_manager import engine


def insert_fixture(conn, *, time_known, raw, basis, tz_name, utc):
    return conn.execute(
        text("""
            INSERT INTO fixtures (
                league, home_team, away_team, kickoff_date,
                kickoff_time_known, kickoff_time_raw,
                kickoff_tz_basis, kickoff_tz_name, kickoff_utc
            )
            VALUES (
                'Test League', 'Home FC', 'Away FC', '2026-01-01',
                :time_known, :raw, :basis, :tz_name, :utc
            )
        """),
        {
            "time_known": time_known,
            "raw": raw,
            "basis": basis,
            "tz_name": tz_name,
            "utc": utc,
        },
    ).lastrowid


@pytest.mark.parametrize(
    ("time_known", "raw", "basis", "tz_name", "utc"),
    [
        (0, None, "not_applicable", None, None),
        (1, "17:30", "unknown", None, None),
        (
            1, "17:30", "verified", "Europe/London",
            "2026-01-01 17:30:00",
        ),
    ],
)
def test_fixture_accepts_three_valid_kickoff_states(
    time_known, raw, basis, tz_name, utc
):
    with engine.begin() as conn:
        fixture_id = insert_fixture(
            conn,
            time_known=time_known,
            raw=raw,
            basis=basis,
            tz_name=tz_name,
            utc=utc,
        )
        assert fixture_id > 0


@pytest.mark.parametrize(
    ("time_known", "raw", "basis", "tz_name", "utc"),
    [
        (0, "17:30", "not_applicable", None, None),
        (0, None, "unknown", None, None),
        (1, None, "unknown", None, None),
        (1, "17:30", "verified", None, "2026-01-01 17:30:00"),
        (1, "17:30", "verified", "Europe/London", None),
        (1, "17:30", "unknown", "Europe/London", None),
        (1, "17:30", "not_applicable", None, None),
    ],
)
def test_fixture_rejects_invalid_kickoff_states(
    time_known, raw, basis, tz_name, utc
):
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            insert_fixture(
                conn,
                time_known=time_known,
                raw=raw,
                basis=basis,
                tz_name=tz_name,
                utc=utc,
            )


def test_fixture_quality_flag_accepts_valid_json():
    with engine.begin() as conn:
        fixture_id = insert_fixture(
            conn,
            time_known=0,
            raw=None,
            basis="not_applicable",
            tz_name=None,
            utc=None,
        )
        conn.execute(
            text("""
                INSERT INTO fixture_quality_flags (
                    fixture_id, provider, team_side, flag,
                    details_json, rule_version
                )
                VALUES (
                    :fixture_id, 'football-data', 'home',
                    'home_shots_on_target_gt_shots',
                    '{"shots": 8, "shots_on_target": 9}', 'v1'
                )
            """),
            {"fixture_id": fixture_id},
        )


def test_fixture_quality_flag_rejects_invalid_json():
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            fixture_id = insert_fixture(
                conn,
                time_known=0,
                raw=None,
                basis="not_applicable",
                tz_name=None,
                utc=None,
            )
            conn.execute(
                text("""
                    INSERT INTO fixture_quality_flags (
                        fixture_id, provider, team_side, flag,
                        details_json, rule_version
                    )
                    VALUES (
                        :fixture_id, 'football-data', 'home',
                        'test_flag', '{invalid-json}', 'v1'
                    )
                """),
                {"fixture_id": fixture_id},
            )


def test_fixture_quality_flag_rejects_duplicate_identity():
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            fixture_id = insert_fixture(
                conn,
                time_known=0,
                raw=None,
                basis="not_applicable",
                tz_name=None,
                utc=None,
            )
            values = {
                "fixture_id": fixture_id,
                "provider": "football-data",
                "team_side": "home",
                "flag": "test_flag",
                "details_json": '{"observed": 5}',
                "rule_version": "v1",
            }
            statement = text("""
                INSERT INTO fixture_quality_flags (
                    fixture_id, provider, team_side, flag,
                    details_json, rule_version
                )
                VALUES (
                    :fixture_id, :provider, :team_side, :flag,
                    :details_json, :rule_version
                )
            """)
            conn.execute(statement, values)
            conn.execute(statement, values)
def test_fixture_quality_flag_rejects_invalid_team_side():
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            fixture_id = insert_fixture(
                conn,
                time_known=0,
                raw=None,
                basis="not_applicable",
                tz_name=None,
                utc=None,
            )
            conn.execute(
                text("""
                    INSERT INTO fixture_quality_flags (
                        fixture_id, provider, team_side, flag,
                        details_json, rule_version
                    )
                    VALUES (
                        :fixture_id, 'football-data', 'invalid',
                        'test_flag', '{"observed": 5}', 'v1'
                    )
                """),
                {"fixture_id": fixture_id},
            )