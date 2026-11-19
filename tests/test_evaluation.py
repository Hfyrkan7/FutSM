import math

import pytest

from src.evaluation import (
    OUTCOME_ORDER,
    assess_sample_sufficiency,
    calibration_bins,
    calibration_slope_intercept,
    evaluate_predictions,
    match_score_vectors,
    multiclass_brier_score,
    multiclass_log_loss,
    paired_bootstrap_difference,
    ranked_probability_score,
)


def test_outcome_order_is_fixed():
    assert OUTCOME_ORDER == ("1", "X", "2")


def test_perfect_forecasts_have_zero_scores():
    outcomes = ["1", "X", "2"]
    probabilities = [(1, 0, 0), (0, 1, 0), (0, 0, 1)]
    assert multiclass_brier_score(outcomes, probabilities) == pytest.approx(0)
    assert ranked_probability_score(outcomes, probabilities) == pytest.approx(0)
    assert multiclass_log_loss(outcomes, probabilities) == pytest.approx(0)


def test_hand_calculated_brier_and_rps():
    # Actual home win: Brier = (.6-1)^2 + .3^2 + .1^2 = .26
    # RPS = ((.6-1)^2 + (.6+.3-1)^2) / 2 = .085
    outcomes = ["1"]
    probabilities = [(0.6, 0.3, 0.1)]
    assert multiclass_brier_score(outcomes, probabilities) == pytest.approx(0.26)
    assert ranked_probability_score(outcomes, probabilities) == pytest.approx(0.085)


def test_hand_calculated_log_loss():
    assert multiclass_log_loss(["X"], [(0.2, 0.5, 0.3)]) == pytest.approx(-math.log(0.5))


def test_log_loss_epsilon_clips_zero_realized_probability():
    result = multiclass_log_loss(["1"], [(0.0, 0.4, 0.6)], epsilon=1e-6)
    assert result == pytest.approx(-math.log(1e-6))


def test_score_vectors_preserve_match_order_and_metrics():
    rows = match_score_vectors(["1", "2"], [(0.7, 0.2, 0.1), (0.1, 0.2, 0.7)])
    assert [row["match_index"] for row in rows] == [0, 1]
    assert [row["outcome"] for row in rows] == ["1", "2"]
    report = evaluate_predictions(["1", "2"], [(0.7, 0.2, 0.1), (0.1, 0.2, 0.7)])
    assert report["n_matches"] == 2
    assert len(report["match_scores"]) == 2
    assert report["brier_convention"] == "sum_of_three_class_squared_errors_per_match"


def test_equal_probability_forecast_has_expected_rps():
    assert ranked_probability_score(["1"], [(1 / 3, 1 / 3, 1 / 3)]) == pytest.approx(5 / 18)


@pytest.mark.parametrize(
    "outcomes,probabilities",
    [
        ([], []),
        (["1"], []),
        (["H"], [(1, 0, 0)]),
        (["1"], [(0.5, 0.5)]),
        (["1"], [(0.5, 0.5, 0.5)]),
        (["1"], [(-0.1, 0.6, 0.5)]),
        (["1"], [(float("nan"), 0.5, 0.5)]),
        (["1"], [(float("inf"), 0, 0)]),
    ],
)
def test_invalid_inputs_are_rejected(outcomes, probabilities):
    with pytest.raises(ValueError):
        ranked_probability_score(outcomes, probabilities)


def test_calibration_bins_have_equal_width_and_include_one_in_last_bin():
    outcomes = ["1", "X", "2", "1", "2"]
    probabilities = [
        (0.0, 0.5, 0.5),
        (0.1, 0.8, 0.1),
        (0.99, 0.0, 0.01),
        (1.0, 0.0, 0.0),
        (0.0, 0.0, 1.0),
    ]
    bins = calibration_bins(outcomes, probabilities, n_bins=10)
    assert bins["1"][0]["count"] == 2
    assert bins["1"][1]["count"] == 1
    assert bins["1"][9]["count"] == 2
    assert bins["X"][0]["count"] == 3
    assert bins["2"][9]["count"] == 1
    assert bins["1"][2]["mean_predicted"] is None


def test_calibration_bin_count_sums_to_number_of_matches_for_each_class():
    outcomes = ["1", "X", "2"]
    probabilities = [(0.2, 0.3, 0.5), (0.4, 0.4, 0.2), (0.1, 0.2, 0.7)]
    bins = calibration_bins(outcomes, probabilities)
    for label in OUTCOME_ORDER:
        assert sum(item["count"] for item in bins[label]) == 3


def test_logistic_calibration_fit_returns_finite_parameters_on_nonseparable_data():
    outcomes = ["1", "X", "2", "1", "X", "2", "1", "X", "2", "1", "X", "2"]
    probabilities = [
        (0.35, 0.35, 0.30), (0.40, 0.35, 0.25), (0.20, 0.35, 0.45),
        (0.50, 0.25, 0.25), (0.20, 0.50, 0.30), (0.40, 0.20, 0.40),
        (0.25, 0.45, 0.30), (0.35, 0.40, 0.25), (0.45, 0.25, 0.30),
        (0.30, 0.35, 0.35), (0.50, 0.30, 0.20), (0.20, 0.40, 0.40),
    ]
    fit = calibration_slope_intercept(outcomes, probabilities, class_label="1")
    assert fit["converged"] is True
    assert math.isfinite(fit["intercept"])
    assert math.isfinite(fit["slope"])


def test_perfectly_calibrated_two_level_forecasts_return_zero_intercept_unit_slope():
    # For p=0.25, 1/4 are home wins; for p=0.75, 3/4 are home wins.
    outcomes = ["1", "X", "2", "X", "1", "1", "X", "1"]
    probabilities = [(0.25, 0.35, 0.40)] * 4 + [(0.75, 0.15, 0.10)] * 4
    fit = calibration_slope_intercept(outcomes, probabilities, class_label="1")
    assert fit["converged"] is True
    assert fit["intercept"] == pytest.approx(0.0, abs=1e-8)
    assert fit["slope"] == pytest.approx(1.0, abs=1e-8)


def test_calibration_fit_reports_unidentifiable_class_instead_of_fake_values():
    fit = calibration_slope_intercept(["1", "1"], [(0.6, 0.2, 0.2), (0.7, 0.2, 0.1)], class_label="1")
    assert fit["converged"] is False
    assert fit["intercept"] is None
    assert fit["slope"] is None


def test_paired_bootstrap_is_reproducible_and_negative_favors_model():
    model = [0.10, 0.20, 0.15, 0.12, 0.18]
    baseline = [0.20, 0.25, 0.20, 0.22, 0.23]
    first = paired_bootstrap_difference(model, baseline, n_bootstrap=1000, seed=17)
    second = paired_bootstrap_difference(model, baseline, n_bootstrap=1000, seed=17)
    assert first == second
    assert first["mean_difference_model_minus_baseline"] < 0
    assert first["ci_upper"] < 0
    assert first["bootstrap_method"] == "paired_match_level_percentile"


def test_paired_bootstrap_keeps_zero_difference_exact():
    result = paired_bootstrap_difference([1, 2, 3], [1, 2, 3], n_bootstrap=200)
    assert result["mean_difference_model_minus_baseline"] == 0
    assert result["ci_lower"] == 0
    assert result["ci_upper"] == 0


def test_paired_bootstrap_rejects_unpaired_or_invalid_inputs():
    with pytest.raises(ValueError):
        paired_bootstrap_difference([1], [1, 2])
    with pytest.raises(ValueError):
        paired_bootstrap_difference([float("nan")], [1])
    with pytest.raises(ValueError):
        paired_bootstrap_difference([1], [1], confidence_level=1.0)


def test_sample_sufficiency_passes_only_when_all_approved_minimums_met():
    outcomes = ["1"] * 70 + ["X"] * 70 + ["2"] * 60
    result = assess_sample_sufficiency(
        training_match_count=500,
        test_outcomes=outcomes,
        test_seasons=["2024-25", "2025-26"],
    )
    assert result["sufficient"] is True
    assert result["performance_claim_allowed"] is True


def test_sample_sufficiency_marks_small_sample_as_no_claim():
    result = assess_sample_sufficiency(
        training_match_count=499,
        test_outcomes=["1"] * 100 + ["X"] * 50 + ["2"] * 49,
        test_seasons=["2025-26"],
    )
    assert result["sufficient"] is False
    assert result["performance_claim_allowed"] is False
    assert len(result["reasons"]) >= 3


def test_epsilon_must_be_valid():
    with pytest.raises(ValueError):
        multiclass_log_loss(["1"], [(0.5, 0.3, 0.2)], epsilon=0)
