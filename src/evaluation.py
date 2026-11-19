"""Pure-Python evaluation utilities for chronological 1X2 football forecasts.

Outcome order is fixed as ("1", "X", "2"). Lower scores are better.
The multiclass Brier score is the sum of the three class-wise squared errors
per match (not divided by three), averaged over matches.
"""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Any

OUTCOME_ORDER = ("1", "X", "2")
DEFAULT_EPSILON = 1e-15
DEFAULT_BOOTSTRAP_SEED = 42
DEFAULT_BOOTSTRAP_REPETITIONS = 10_000
MIN_TRAINING_MATCHES = 500
MIN_TEST_MATCHES = 200
MIN_TEST_SEASONS = 2
MIN_TEST_MATCHES_PER_CLASS = 20


def _validate_inputs(
    y_true: Iterable[str],
    probabilities: Iterable[Sequence[float]],
    *,
    sum_tolerance: float = 1e-8,
) -> tuple[list[str], list[tuple[float, float, float]]]:
    outcomes = list(y_true)
    rows_raw = list(probabilities)
    if not outcomes:
        raise ValueError("At least one match is required.")
    if len(outcomes) != len(rows_raw):
        raise ValueError("y_true and probabilities must have equal length.")

    rows: list[tuple[float, float, float]] = []
    for index, outcome in enumerate(outcomes):
        if outcome not in OUTCOME_ORDER:
            raise ValueError(
                f"Invalid outcome at index {index}: {outcome!r}; "
                f"expected one of {OUTCOME_ORDER}."
            )
        row = rows_raw[index]
        if len(row) != 3:
            raise ValueError(f"Probability row {index} must contain exactly 3 values.")
        try:
            values = tuple(float(value) for value in row)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Non-numeric probability at index {index}.") from exc
        if not all(math.isfinite(value) for value in values):
            raise ValueError(f"Probabilities at index {index} must be finite.")
        if any(value < 0.0 or value > 1.0 for value in values):
            raise ValueError(f"Probabilities at index {index} must be in [0, 1].")
        if not math.isclose(sum(values), 1.0, rel_tol=0.0, abs_tol=sum_tolerance):
            raise ValueError(
                f"Probabilities at index {index} must sum to 1; got {sum(values)!r}."
            )
        rows.append(values)  # type: ignore[arg-type]
    return outcomes, rows


def _one_hot(outcome: str) -> tuple[int, int, int]:
    return tuple(int(outcome == label) for label in OUTCOME_ORDER)  # type: ignore[return-value]


def match_score_vectors(
    y_true: Iterable[str],
    probabilities: Iterable[Sequence[float]],
    *,
    epsilon: float = DEFAULT_EPSILON,
) -> list[dict[str, Any]]:
    """Return one score record per match, preserving input order."""
    _validate_epsilon(epsilon)
    outcomes, rows = _validate_inputs(y_true, probabilities)
    result: list[dict[str, Any]] = []
    for index, (outcome, row) in enumerate(zip(outcomes, rows)):
        observed = _one_hot(outcome)
        brier = sum((p - y) ** 2 for p, y in zip(row, observed))
        predicted_cumulative = (row[0], row[0] + row[1])
        observed_cumulative = (observed[0], observed[0] + observed[1])
        rps = sum(
            (p - y) ** 2
            for p, y in zip(predicted_cumulative, observed_cumulative)
        ) / 2.0
        log_loss = -math.log(max(row[OUTCOME_ORDER.index(outcome)], epsilon))
        result.append(
            {
                "match_index": index,
                "outcome": outcome,
                "brier_score": brier,
                "log_loss": log_loss,
                "rps": rps,
            }
        )
    return result


def multiclass_brier_score(
    y_true: Iterable[str], probabilities: Iterable[Sequence[float]]
) -> float:
    """Mean 1X2 Brier score; sum class errors per match, then average matches."""
    scores = match_score_vectors(y_true, probabilities)
    return sum(item["brier_score"] for item in scores) / len(scores)


def multiclass_log_loss(
    y_true: Iterable[str],
    probabilities: Iterable[Sequence[float]],
    *,
    epsilon: float = DEFAULT_EPSILON,
) -> float:
    """Mean multiclass log loss, clipping only the realized-class p at epsilon."""
    scores = match_score_vectors(y_true, probabilities, epsilon=epsilon)
    return sum(item["log_loss"] for item in scores) / len(scores)


def ranked_probability_score(
    y_true: Iterable[str], probabilities: Iterable[Sequence[float]]
) -> float:
    """Mean ranked probability score for ordered outcomes 1 < X < 2."""
    scores = match_score_vectors(y_true, probabilities)
    return sum(item["rps"] for item in scores) / len(scores)


def evaluate_predictions(
    y_true: Iterable[str],
    probabilities: Iterable[Sequence[float]],
    *,
    epsilon: float = DEFAULT_EPSILON,
) -> dict[str, Any]:
    """Calculate aggregate metrics and per-match score vectors in one pass."""
    scores = match_score_vectors(y_true, probabilities, epsilon=epsilon)
    count = len(scores)
    return {
        "outcome_order": list(OUTCOME_ORDER),
        "n_matches": count,
        "brier_score": sum(row["brier_score"] for row in scores) / count,
        "log_loss": sum(row["log_loss"] for row in scores) / count,
        "rps": sum(row["rps"] for row in scores) / count,
        "log_loss_epsilon": epsilon,
        "brier_convention": "sum_of_three_class_squared_errors_per_match",
        "match_scores": scores,
    }


def calibration_bins(
    y_true: Iterable[str],
    probabilities: Iterable[Sequence[float]],
    *,
    n_bins: int = 10,
) -> dict[str, list[dict[str, float | int | None]]]:
    """Return one-vs-rest reliability bins for each outcome class.

    Bins are equal-width on [0, 1): [0,.1), [.1,.2), ...; the final bin
    includes p=1. Empty bins are retained with None means/frequencies.
    """
    if not isinstance(n_bins, int) or n_bins < 1:
        raise ValueError("n_bins must be a positive integer.")
    outcomes, rows = _validate_inputs(y_true, probabilities)
    output: dict[str, list[dict[str, float | int | None]]] = {}
    for class_index, label in enumerate(OUTCOME_ORDER):
        buckets: list[list[tuple[float, int]]] = [[] for _ in range(n_bins)]
        for outcome, row in zip(outcomes, rows):
            probability = row[class_index]
            bucket_index = min(int(probability * n_bins), n_bins - 1)
            buckets[bucket_index].append((probability, int(outcome == label)))
        class_bins = []
        for index, bucket in enumerate(buckets):
            count = len(bucket)
            class_bins.append(
                {
                    "bin_index": index,
                    "lower_bound": index / n_bins,
                    "upper_bound": (index + 1) / n_bins,
                    "count": count,
                    "mean_predicted": (
                        sum(item[0] for item in bucket) / count if count else None
                    ),
                    "observed_frequency": (
                        sum(item[1] for item in bucket) / count if count else None
                    ),
                }
            )
        output[label] = class_bins
    return output


def _sigmoid(value: float) -> float:
    if value >= 0:
        z = math.exp(-min(value, 700.0))
        return 1.0 / (1.0 + z)
    z = math.exp(max(value, -700.0))
    return z / (1.0 + z)


def _logit(probability: float, epsilon: float) -> float:
    clipped = min(max(probability, epsilon), 1.0 - epsilon)
    return math.log(clipped / (1.0 - clipped))


def _log_likelihood(intercept: float, slope: float, xs: list[float], ys: list[int]) -> float:
    total = 0.0
    for x, y in zip(xs, ys):
        z = intercept + slope * x
        # Stable Bernoulli log likelihood.
        total += y * (-math.log1p(math.exp(-z))) if z >= 0 else y * (z - math.log1p(math.exp(z)))
        total += (1 - y) * (-z - math.log1p(math.exp(-z))) if z >= 0 else (1 - y) * (-math.log1p(math.exp(z)))
    return total


def calibration_slope_intercept(
    y_true: Iterable[str],
    probabilities: Iterable[Sequence[float]],
    *,
    class_label: str,
    epsilon: float = DEFAULT_EPSILON,
    max_iter: int = 100,
    tolerance: float = 1e-8,
) -> dict[str, Any]:
    """Fit logistic recalibration: logit(y) = intercept + slope * logit(p).

    This is a one-vs-rest maximum-likelihood fit. If the fit is not identifiable
    or does not converge (for example, complete separation), parameters are None
    and a reason is returned rather than presenting an unstable estimate.
    """
    _validate_epsilon(epsilon)
    if class_label not in OUTCOME_ORDER:
        raise ValueError(f"class_label must be one of {OUTCOME_ORDER}.")
    if not isinstance(max_iter, int) or max_iter < 1:
        raise ValueError("max_iter must be a positive integer.")
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("tolerance must be a positive finite number.")
    outcomes, rows = _validate_inputs(y_true, probabilities)
    class_index = OUTCOME_ORDER.index(class_label)
    ys = [int(outcome == class_label) for outcome in outcomes]
    if sum(ys) == 0 or sum(ys) == len(ys):
        return {"class_label": class_label, "intercept": None, "slope": None,
                "converged": False, "iterations": 0,
                "reason": "both outcome classes are required"}
    xs = [_logit(row[class_index], epsilon) for row in rows]
    if max(xs) - min(xs) <= tolerance:
        return {"class_label": class_label, "intercept": None, "slope": None,
                "converged": False, "iterations": 0,
                "reason": "predicted probabilities have no variation"}

    intercept, slope = 0.0, 1.0
    for iteration in range(1, max_iter + 1):
        gradient_0 = gradient_1 = h00 = h01 = h11 = 0.0
        for x, y in zip(xs, ys):
            mu = _sigmoid(intercept + slope * x)
            weight = max(mu * (1.0 - mu), 1e-15)
            residual = y - mu
            gradient_0 += residual
            gradient_1 += x * residual
            h00 += weight
            h01 += weight * x
            h11 += weight * x * x
        determinant = h00 * h11 - h01 * h01
        if not math.isfinite(determinant) or determinant <= 1e-18:
            return {"class_label": class_label, "intercept": None, "slope": None,
                    "converged": False, "iterations": iteration,
                    "reason": "singular calibration fit (possible separation)"}
        delta_0 = (h11 * gradient_0 - h01 * gradient_1) / determinant
        delta_1 = (h00 * gradient_1 - h01 * gradient_0) / determinant
        old_ll = _log_likelihood(intercept, slope, xs, ys)
        step = 1.0
        accepted = False
        while step >= 1e-8:
            candidate_0 = intercept + step * delta_0
            candidate_1 = slope + step * delta_1
            if (math.isfinite(candidate_0) and math.isfinite(candidate_1)
                    and _log_likelihood(candidate_0, candidate_1, xs, ys) >= old_ll - 1e-12):
                intercept, slope = candidate_0, candidate_1
                accepted = True
                break
            step *= 0.5
        if not accepted:
            return {"class_label": class_label, "intercept": None, "slope": None,
                    "converged": False, "iterations": iteration,
                    "reason": "line search failed (possible separation)"}
        if max(abs(step * delta_0), abs(step * delta_1)) < tolerance:
            return {"class_label": class_label, "intercept": intercept, "slope": slope,
                    "converged": True, "iterations": iteration, "reason": None}
    return {"class_label": class_label, "intercept": None, "slope": None,
            "converged": False, "iterations": max_iter,
            "reason": "maximum iterations reached"}


def calibration_summary(
    y_true: Iterable[str],
    probabilities: Iterable[Sequence[float]],
    *,
    n_bins: int = 10,
    epsilon: float = DEFAULT_EPSILON,
) -> dict[str, Any]:
    """Return calibration bins and one-vs-rest logistic slope/intercept fits."""
    outcomes, rows = _validate_inputs(y_true, probabilities)
    bins = calibration_bins(outcomes, rows, n_bins=n_bins)
    fits = {
        label: calibration_slope_intercept(
            outcomes, rows, class_label=label, epsilon=epsilon
        )
        for label in OUTCOME_ORDER
    }
    return {"n_matches": len(outcomes), "n_bins": n_bins, "bins": bins,
            "logistic_recalibration": fits}


def _percentile(sorted_values: list[float], probability: float) -> float:
    position = (len(sorted_values) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    weight = position - lower
    return sorted_values[lower] * (1.0 - weight) + sorted_values[upper] * weight


def paired_bootstrap_difference(
    model_scores: Iterable[float],
    baseline_scores: Iterable[float],
    *,
    n_bootstrap: int = DEFAULT_BOOTSTRAP_REPETITIONS,
    confidence_level: float = 0.95,
    seed: int = DEFAULT_BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """Paired percentile-bootstrap CI for mean(model_score - baseline_score).

    Lower scores are better, so a negative difference favors the model. The
    same sampled match indices are used for model and baseline in each draw.
    """
    model = [float(value) for value in model_scores]
    baseline = [float(value) for value in baseline_scores]
    if not model or len(model) != len(baseline):
        raise ValueError("Paired score arrays must be non-empty and equal in length.")
    if not all(math.isfinite(value) for value in model + baseline):
        raise ValueError("Scores must be finite.")
    if not isinstance(n_bootstrap, int) or n_bootstrap < 1:
        raise ValueError("n_bootstrap must be a positive integer.")
    if not math.isfinite(confidence_level) or not 0.0 < confidence_level < 1.0:
        raise ValueError("confidence_level must be between 0 and 1.")
    if not isinstance(seed, int):
        raise ValueError("seed must be an integer.")

    differences = [left - right for left, right in zip(model, baseline)]
    observed = sum(differences) / len(differences)
    rng = random.Random(seed)
    n = len(differences)
    bootstrap_means = []
    for _ in range(n_bootstrap):
        sample_sum = sum(differences[rng.randrange(n)] for _ in range(n))
        bootstrap_means.append(sample_sum / n)
    bootstrap_means.sort()
    tail = (1.0 - confidence_level) / 2.0
    return {
        "n_matches": n,
        "mean_difference_model_minus_baseline": observed,
        "confidence_level": confidence_level,
        "ci_lower": _percentile(bootstrap_means, tail),
        "ci_upper": _percentile(bootstrap_means, 1.0 - tail),
        "n_bootstrap": n_bootstrap,
        "seed": seed,
        "interpretation": "negative favors model; positive favors baseline",
        "bootstrap_method": "paired_match_level_percentile",
    }


def assess_sample_sufficiency(
    *,
    training_match_count: int,
    test_outcomes: Iterable[str],
    test_seasons: Iterable[str | int],
) -> dict[str, Any]:
    """Apply the approved minimum-data rule; insufficient means no claim."""
    outcomes = list(test_outcomes)
    seasons = {str(season) for season in test_seasons}
    invalid = [outcome for outcome in outcomes if outcome not in OUTCOME_ORDER]
    if invalid:
        raise ValueError(f"Invalid test outcomes: {invalid!r}")
    counts = Counter(outcomes)
    reasons = []
    if training_match_count < MIN_TRAINING_MATCHES:
        reasons.append(f"training matches below {MIN_TRAINING_MATCHES}")
    if len(outcomes) < MIN_TEST_MATCHES:
        reasons.append(f"test matches below {MIN_TEST_MATCHES}")
    if len(seasons) < MIN_TEST_SEASONS:
        reasons.append(f"test seasons below {MIN_TEST_SEASONS}")
    for label in OUTCOME_ORDER:
        if counts[label] < MIN_TEST_MATCHES_PER_CLASS:
            reasons.append(
                f"test class {label} below {MIN_TEST_MATCHES_PER_CLASS} matches"
            )
    return {
        "sufficient": not reasons,
        "training_match_count": training_match_count,
        "test_match_count": len(outcomes),
        "test_season_count": len(seasons),
        "test_class_counts": {label: counts[label] for label in OUTCOME_ORDER},
        "minimums": {
            "training_matches": MIN_TRAINING_MATCHES,
            "test_matches": MIN_TEST_MATCHES,
            "test_seasons": MIN_TEST_SEASONS,
            "test_matches_per_class": MIN_TEST_MATCHES_PER_CLASS,
        },
        "reasons": reasons,
        "performance_claim_allowed": not reasons,
    }


def _validate_epsilon(epsilon: float) -> None:
    if not math.isfinite(epsilon) or not 0.0 < epsilon < 0.5:
        raise ValueError("epsilon must be finite and between 0 and 0.5.")
