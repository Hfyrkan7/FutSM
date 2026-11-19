from datetime import date, datetime, timezone
import csv
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import func, select

from src.data_loader import (
    FixtureIdentityError,
    _make_external_id,
    _parse_date,
    load_historical_stats,
)
from src.db_manager import Fixture, FixtureStats, get_session


HEADERS = (
    "Date,HomeTeam,AwayTeam,"
    "HxG,AxG,HS,AS,HST,AST,HF,AF,HC,AC,HY,AY,HR,AR\n"
)

VALID_ROW = (
    "24/10/2026,Home FC,Away FC,"
    "1.25,0.75,12,8,5,3,10,9,6,4,2,1,0,0\n"
)


def write_csv(tmp_path, name, content):
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def create_fixture(
    *,
    external_id=None,
    home_team="Home FC",
    away_team="Away FC",
):
    if external_id is None:
        external_id = _make_external_id(
            "football_data",
            datetime(2026, 10, 24).date(),
            home_team,
            away_team,
        )

    with get_session() as session:
        fixture = Fixture(
            kickoff_date=date(2026, 10, 24),
            kickoff_time_raw="17:00",
            kickoff_time_known=True,
            kickoff_tz_basis="verified",
            kickoff_tz_name="Europe/London",
            source="football_data",
            external_id=external_id,
            league="Test League",
            season="2026-2027",
            home_team=home_team,
            away_team=away_team,
            kickoff_utc=datetime(2026, 10, 24, 16, 0, tzinfo=timezone.utc),
            home_goals=2,
            away_goals=1,
            status="finished",
        )
        session.add(fixture)
        session.flush()
        return fixture.id


def get_stat_rows():
    with get_session() as session:
        return list(
            session.scalars(
                select(FixtureStats).order_by(
                    FixtureStats.team_side,
                    FixtureStats.stat_name,
                )
            )
        )


def get_counts():
    with get_session() as session:
        fixtures = session.scalar(
            select(func.count()).select_from(Fixture)
        )
        stats = session.scalar(
            select(func.count()).select_from(FixtureStats)
        )
    return fixtures, stats


def test_load_historical_stats_inserts_all_14_mapped_values(tmp_path):
    create_fixture()

    csv_path = write_csv(
        tmp_path,
        "stats.csv",
        HEADERS + VALID_ROW,
    )

    result = load_historical_stats(
        csv_path,
        source="football_data",
    )

    assert result == {"inserted": 14, "updated": 0, "skipped": 0}
    assert get_counts() == (1, 14)

    rows = get_stat_rows()
    values = {
        (row.team_side, row.stat_name): row.stat_value
        for row in rows
    }

    assert values == {
        ("home", "xg"): 1.25,
        ("away", "xg"): 0.75,
        ("home", "shots"): 12.0,
        ("away", "shots"): 8.0,
        ("home", "shots_on_target"): 5.0,
        ("away", "shots_on_target"): 3.0,
        ("home", "fouls"): 10.0,
        ("away", "fouls"): 9.0,
        ("home", "corners"): 6.0,
        ("away", "corners"): 4.0,
        ("home", "yellow_cards"): 2.0,
        ("away", "yellow_cards"): 1.0,
        ("home", "red_cards"): 0.0,
        ("away", "red_cards"): 0.0,
    }

    assert all(row.provider == "football_data" for row in rows)
    assert all(row.period == "full_time" for row in rows)
    assert all(row.collected_at is None for row in rows)


def test_load_historical_stats_preserves_zero_and_blank_as_null(tmp_path):
    create_fixture()

    row = (
        "24/10/2026,Home FC,Away FC,"
        "0,,0,8,0,3,10,9,6,4,2,1,0,\n"
    )
    csv_path = write_csv(tmp_path, "zero_null.csv", HEADERS + row)

    load_historical_stats(csv_path, source="football_data")

    values = {
        (item.team_side, item.stat_name): item.stat_value
        for item in get_stat_rows()
    }

    assert values[("home", "xg")] == 0.0
    assert values[("away", "xg")] is None
    assert values[("home", "shots")] == 0.0
    assert values[("away", "red_cards")] is None


def test_load_historical_stats_rejects_conflicting_values(tmp_path):
    create_fixture()

    first = write_csv(tmp_path, "first.csv", HEADERS + VALID_ROW)
    changed_row = VALID_ROW.replace("1.25,0.75", "1.50,0.90")
    second = write_csv(tmp_path, "second.csv", HEADERS + changed_row)

    first_result = load_historical_stats(
        first,
        source="football_data",
    )

    with pytest.raises(ValueError, match="Çakışan istatistik değeri"):
        load_historical_stats(
            second,
            source="football_data",
        )

    assert first_result == {"inserted": 14, "updated": 0, "skipped": 0}
    assert get_counts() == (1, 14)

    values = {
        (item.team_side, item.stat_name): item.stat_value
        for item in get_stat_rows()
    }

def test_invalid_numeric_value_skips_entire_row(tmp_path):
    create_fixture()
    invalid_row = VALID_ROW.replace("1.25", "NaN")
    csv_path = write_csv(
        tmp_path,
        "invalid.csv",
        HEADERS + invalid_row,
    )

    result = load_historical_stats(
        csv_path,
        source="football_data",
    )

    assert result == {"inserted": 0, "updated": 0, "skipped": 1}
    assert get_counts() == (1, 0)


def test_missing_fixture_rolls_back_entire_stats_csv(tmp_path):
    create_fixture()

    second_row = (
        "25/10/2026,Unknown FC,Other FC,"
        "1.0,1.0,10,10,4,4,8,8,5,5,1,1,0,0\n"
    )
    csv_path = write_csv(
        tmp_path,
        "rollback.csv",
        HEADERS + VALID_ROW + second_row,
    )

    with pytest.raises(FixtureIdentityError, match="Fixture bulunamad"):
        load_historical_stats(
            csv_path,
            source="football_data",
        )

    assert get_counts() == (1, 0)


def test_team_identity_mismatch_rolls_back_stats_csv(tmp_path):
    create_fixture(external_id="match-1")

    valid = "match-1," + VALID_ROW
    mismatch = "match-1," + VALID_ROW.replace("Home FC", "Different FC")
    csv_path = write_csv(
        tmp_path,
        "mismatch.csv",
        "external_id," + HEADERS + valid + mismatch,
    )

    with pytest.raises(FixtureIdentityError):
        load_historical_stats(csv_path, source="football_data")

    assert get_counts() == (1, 0)

def test_stats_loader_does_not_modify_fixture_fields(tmp_path):
    fixture_id = create_fixture()

    csv_path = write_csv(
        tmp_path,
        "stats.csv",
        HEADERS + VALID_ROW,
    )

    load_historical_stats(csv_path, source="football_data")

    with get_session() as session:
        fixture = session.get(Fixture, fixture_id)

        assert fixture.league == "Test League"
        assert fixture.season == "2026-2027"
        assert fixture.home_team == "Home FC"
        assert fixture.away_team == "Away FC"
        assert fixture.home_goals == 2
        assert fixture.away_goals == 1
        assert fixture.status == "finished"
        assert fixture.kickoff_utc.replace(tzinfo=timezone.utc) == datetime(
            2026, 10, 24, 16, 0, tzinfo=timezone.utc
        )

def test_real_tr_csv_loads_81_fixtures_and_is_idempotent():
    csv_path = (
        Path(__file__).resolve().parents[1]
        / "data"
        / "historical_odds"
        / "TR.csv"
    )
    assert csv_path.is_file(), f"TR.csv bulunamadi: {csv_path}"

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))

    assert len(rows) == 81

    fixture_ids = set()
    with get_session() as session:
        for row in rows:
            match_date = _parse_date(row["Date"])
            home_team = row["HomeTeam"].strip()
            away_team = row["AwayTeam"].strip()
            external_id = _make_external_id(
                "football_data", match_date, home_team, away_team
            )
            fixture_ids.add(external_id)
            session.add(
                Fixture(
                    source="football_data",
                    external_id=external_id,
                    kickoff_date=match_date,
                    kickoff_time_raw=None,
                    kickoff_time_known=False,
                    kickoff_tz_basis="not_applicable",
                    kickoff_tz_name=None,
                    league="Turkey",
                    season="2026-2027",
                    home_team=home_team,
                    away_team=away_team,
                    kickoff_utc=None,
                    home_goals=0,
                    away_goals=0,
                    status="finished",
                )
            )

    assert len(fixture_ids) == 81

    first_result = load_historical_stats(csv_path, source="football_data")
    assert first_result == {"inserted": 1134, "updated": 0, "skipped": 0}
    assert get_counts() == (81, 1134)

    with get_session() as session:
        non_null_stats = session.scalar(
            select(func.count())
            .select_from(FixtureStats)
            .where(FixtureStats.stat_value.is_not(None))
        )
    assert non_null_stats == 1134

    second_result = load_historical_stats(csv_path, source="football_data")
    assert second_result == {"inserted": 0, "updated": 0, "skipped": 0}
    assert get_counts() == (81, 1134)
    