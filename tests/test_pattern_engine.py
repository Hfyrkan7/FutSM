import math

import pytest

from src.pattern_engine import calculate_1x2_probabilities


def test_normalized_probabilities_sum_to_100():
    result = calculate_1x2_probabilities(2.0, 3.0, 4.0)

    probabilities = result["normalized_probabilities"]

    assert probabilities["total_sum"] == 100.0
    assert math.isclose(
        probabilities["MS_1"]
        + probabilities["MS_X"]
        + probabilities["MS_2"],
        100.0,
        abs_tol=0.02,
    )


def test_market_margin_is_calculated():
    result = calculate_1x2_probabilities(2.0, 3.0, 4.0)

    assert result["market_margin_pct"] == pytest.approx(
        round((1 / 2 + 1 / 3 + 1 / 4 - 1) * 100, 2)
    )


@pytest.mark.parametrize(
    "odds",
    [
        (0, 3.0, 4.0),
        (2.0, 0, 4.0),
        (2.0, 3.0, 0),
        (-1.0, 3.0, 4.0),
        (2.0, -3.0, 4.0),
        (2.0, 3.0, -4.0),
        (float("nan"), 3.0, 4.0),
        (2.0, float("inf"), 4.0),
        (2.0, 3.0, float("-inf")),
    ],
)
def test_invalid_odds_are_rejected(odds):
    with pytest.raises(ValueError):
        calculate_1x2_probabilities(*odds)

