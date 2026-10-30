from datetime import datetime, timezone

import pytest

from src.data_loader import (
    _get_timezone,
    _parse_kickoff,
    load_historical_odds,
    load_raw_fixtures,
)


@pytest.mark.parametrize(
    ("date_value", "expected_utc"),
    [
        (
            "24/10/2026",
            datetime(2026, 10, 24, 16, 0, tzinfo=timezone.utc),
        ),
        (
            "25/10/2026",
            datetime(2026, 10, 25, 17, 0, tzinfo=timezone.utc),
        ),
    ],
)
def test_london_dst_boundary_conversion(date_value, expected_utc):
    source_tz = _get_timezone("Europe/London")

    result = _parse_kickoff(
        {"Date": date_value, "Time": "17:00"},
        source_tz,
    )

    assert result == expected_utc


@pytest.mark.parametrize(
    "loader",
    [
        load_raw_fixtures,
        load_historical_odds,
    ],
)
def test_invalid_timezone_raises_before_row_processing(tmp_path, loader):
    csv_path = tmp_path / "fixtures.csv"
    csv_path.write_text(
        "Date,HomeTeam,AwayTeam,Div\n"
        "24/10/2026,Home,Away,E0\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Invalid timezone"):
        loader(
            csv_path,
            source="test",
            timezone_name="Invalid/Timezone",
        )
