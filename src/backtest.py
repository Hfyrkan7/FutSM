"""Leakage-aware chronological walk-forward backtesting for 1X2 models.

A model must implement:
    fit(train_matches)
    predict_proba(matches, as_of)

Each input match is a mapping with:
    fixture_id, season, kickoff_utc, result_available_at, outcome,
    features, feature_available_at

Timestamps must be timezone-aware ISO-8601 strings or datetime objects.
Feature timestamps are keyed by feature name. Prediction inputs deliberately
omit outcome and result_available_at. Training inputs contain only results
known strictly before the prediction's as_of timestamp.
"""

from __future__ import annotations

import csv
import json
import math
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Any

from src.evaluation import (
    DEFAULT_BOOTSTRAP_REPETITIONS,
    DEFAULT_BOOTSTRAP_SEED,
    OUTCOME_ORDER,
    assess_sample_sufficiency,
    calibration_summary,
    evaluate_predictions,
    paired_bootstrap_difference,
)

DEFAULT_MIN_TRAINING_MATCHES = 500
DEFAULT_MIN_TEST_MATCHES = 200
DEFAULT_MIN_TEST_SEASONS = 2
DEFAULT_MIN_TEST_MATCHES_PER_CLASS = 20


class BacktestError(ValueError):
    """Raised when the input data or model contract violates backtest rules."""


@dataclass(frozen=True)
class PredictionRecord:
    fixture_id: str
    season: str
    kickoff_utc: str
    as_of: str
    outcome: str
    probabilities: tuple[float, float, float]
    training_match_count: int


def _timestamp(value: Any, field: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise BacktestError(f"{field} must be an ISO-8601 timestamp.") from exc
    else:
        raise BacktestError(f"{field} must be a datetime or ISO-8601 string.")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise BacktestError(f"{field} must include an explicit timezone.")
    return parsed.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, tuple):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, set):
        return frozenset(_freeze(item) for item in value)
    return value


def _normalize_matches(matches: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, source in enumerate(matches):
        if not isinstance(source, Mapping):
            raise BacktestError(f"Match at index {index} must be a mapping.")
        required = {
            "fixture_id", "season", "kickoff_utc", "result_available_at",
            "outcome", "features", "feature_available_at",
        }
        missing = required - set(source)
        if missing:
            raise BacktestError(f"Match at index {index} missing fields: {sorted(missing)}")
        fixture_id = str(source["fixture_id"])
        if not fixture_id or fixture_id in seen_ids:
            raise BacktestError(f"fixture_id must be non-empty and unique: {fixture_id!r}")
        seen_ids.add(fixture_id)
        outcome = source["outcome"]
        if outcome not in OUTCOME_ORDER:
            raise BacktestError(f"Invalid outcome for fixture {fixture_id}: {outcome!r}")
        features = source["features"]
        feature_times = source["feature_available_at"]
        if not isinstance(features, Mapping) or not isinstance(feature_times, Mapping):
            raise BacktestError("features and feature_available_at must be mappings.")
        if set(features) != set(feature_times):
            raise BacktestError(
                f"Feature values and availability keys differ for fixture {fixture_id}."
            )
        kickoff = _timestamp(source["kickoff_utc"], f"{fixture_id}.kickoff_utc")
        result_available = _timestamp(
            source["result_available_at"], f"{fixture_id}.result_available_at"
        )
        normalized.append({
            "fixture_id": fixture_id,
            "season": str(source["season"]),
            "kickoff": kickoff,
            "result_available": result_available,
            "outcome": outcome,
            "features": dict(features),
            "feature_times": {
                key: _timestamp(value, f"{fixture_id}.feature_available_at[{key!r}]")
                for key, value in feature_times.items()
            },
        })
    if len(normalized) < 2:
        raise BacktestError("At least two matches across at least two seasons are required.")
    return sorted(normalized, key=lambda row: (row["kickoff"], row["fixture_id"]))


def _season_order(matches: Sequence[dict[str, Any]]) -> list[str]:
    first_seen: dict[str, datetime] = {}
    for match in matches:
        first_seen.setdefault(match["season"], match["kickoff"])
    return sorted(first_seen, key=lambda season: (first_seen[season], season))


def _training_view(match: dict[str, Any], as_of: datetime) -> Mapping[str, Any]:
    if match["result_available"] >= as_of:
        raise BacktestError("Internal error: unavailable result entered training.")
    if any(available > match["kickoff"] for available in match["feature_times"].values()):
        raise BacktestError(
            f"Feature leakage in training fixture {match['fixture_id']}: "
            "training features must have been available by that fixture's kickoff."
        )
    return _freeze({
        "fixture_id": match["fixture_id"],
        "season": match["season"],
        "kickoff_utc": _iso(match["kickoff"]),
        "result_available_at": _iso(match["result_available"]),
        "outcome": match["outcome"],
        "features": match["features"],
        "feature_available_at": {
            key: _iso(value) for key, value in match["feature_times"].items()
        },
    })


def _prediction_view(match: dict[str, Any], as_of: datetime) -> Mapping[str, Any]:
    future_features = [
        key for key, available in match["feature_times"].items()
        if available > as_of
    ]
    if future_features:
        raise BacktestError(
            f"Feature leakage in target {match['fixture_id']}: "
            f"{sorted(future_features)} unavailable at as_of."
        )
    # Outcome and result timestamp are intentionally not passed to model code.
    return _freeze({
        "fixture_id": match["fixture_id"],
        "season": match["season"],
        "kickoff_utc": _iso(match["kickoff"]),
        "features": match["features"],
        "feature_available_at": {
            key: _iso(value) for key, value in match["feature_times"].items()
        },
    })


def _validate_probabilities(raw: Any, fixture_id: str) -> tuple[float, float, float]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)) or len(raw) != 3:
        raise BacktestError(
            f"Model must return one [P(1), P(X), P(2)] row for {fixture_id}."
        )
    try:
        values = tuple(float(value) for value in raw)
    except (TypeError, ValueError) as exc:
        raise BacktestError(f"Non-numeric model probability for {fixture_id}.") from exc
    if not all(math.isfinite(value) and 0.0 <= value <= 1.0 for value in values):
        raise BacktestError(f"Invalid model probability for {fixture_id}: {values!r}")
    if not math.isclose(sum(values), 1.0, rel_tol=0.0, abs_tol=1e-8):
        raise BacktestError(f"Probabilities for {fixture_id} must sum to 1.")
    return values  # type: ignore[return-value]


def run_walk_forward_backtest(
    matches: Iterable[Mapping[str, Any]],
    model_factory: Callable[[], Any],
    *,
    min_training_matches: int = DEFAULT_MIN_TRAINING_MATCHES,
    min_test_matches: int = DEFAULT_MIN_TEST_MATCHES,
    min_test_seasons: int = DEFAULT_MIN_TEST_SEASONS,
    min_matches_per_class: int = DEFAULT_MIN_TEST_MATCHES_PER_CLASS,
    bootstrap_repetitions: int = DEFAULT_BOOTSTRAP_REPETITIONS,
    bootstrap_seed: int = DEFAULT_BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """Run expanding-window, fixture-by-fixture walk-forward evaluation.

    The first chronological season is warm-up only. For every later fixture,
    training contains only earlier fixtures whose result was available strictly
    before the target kickoff. Previously completed fixtures in the same test
    season are included, so the window expands after each result becomes known.
    """
    if not callable(model_factory):
        raise BacktestError("model_factory must be a zero-argument callable.")
    normalized = _normalize_matches(matches)
    seasons = _season_order(normalized)
    warmup_season = seasons[0]
    test_seasons = set(seasons[1:])
    records: list[PredictionRecord] = []

    for target in normalized:
        if target["season"] == warmup_season:
            continue
        as_of = target["kickoff"]
        training = [
            row for row in normalized
            if row["fixture_id"] != target["fixture_id"]
            and row["kickoff"] < as_of
            and row["result_available"] < as_of
        ]
        # Guard against non-chronological season labels or malformed data.
        if any(row["kickoff"] >= as_of for row in training):
            raise BacktestError("Future fixture entered training.")
        # The approved minimum training window is a gate, not merely a report
        # annotation: do not emit a forecast from an undersized training set.
        if len(training) < min_training_matches:
            continue
        train_views = tuple(_training_view(row, as_of) for row in training)
        target_view = _prediction_view(target, as_of)

        model = model_factory()
        if not callable(getattr(model, "fit", None)) or not callable(
            getattr(model, "predict_proba", None)
        ):
            raise BacktestError("Model must implement fit(train_matches) and predict_proba(matches, as_of).")
        model.fit(train_views)
        raw = model.predict_proba((target_view,), as_of=_iso(as_of))
        # One target is passed per call to make the as_of cutoff unambiguous.
        if not isinstance(raw, Sequence) or len(raw) != 1:
            raise BacktestError("predict_proba must return exactly one probability row.")
        probabilities = _validate_probabilities(raw[0], target["fixture_id"])
        records.append(PredictionRecord(
            fixture_id=target["fixture_id"],
            season=target["season"],
            kickoff_utc=_iso(target["kickoff"]),
            as_of=_iso(as_of),
            outcome=target["outcome"],
            probabilities=probabilities,
            training_match_count=len(training),
        ))

    outcomes = [record.outcome for record in records]
    probabilities = [record.probabilities for record in records]
    evaluated_seasons = [record.season for record in records]
    min_train_count = min((record.training_match_count for record in records), default=0)
    sufficiency = assess_sample_sufficiency(
        training_match_count=min_train_count,
        test_outcomes=outcomes,
        test_seasons=evaluated_seasons,
    )
    if records:
        metrics = evaluate_predictions(outcomes, probabilities)
        calibration = calibration_summary(outcomes, probabilities)
    else:
        metrics = None
        calibration = None

    return {
        "schema_version": "1.0",
        "status": "completed" if sufficiency["sufficient"] else "insufficient_data",
        "model_category": "unspecified",
        "outcome_order": list(OUTCOME_ORDER),
        "walk_forward": {
            "method": "expanding_window_match_by_match",
            "warmup_season": warmup_season,
            "test_seasons": sorted(test_seasons),
            "as_of_rule": "target kickoff; training result_available_at < as_of",
            "feature_rule": "every feature_available_at <= as_of",
            "season_test_count": len(test_seasons),
        },
        "sample_sufficiency": sufficiency,
        "performance_claim_allowed": sufficiency["performance_claim_allowed"],
        "metrics": metrics,
        "calibration": calibration,
        "bootstrap": {
            "repetitions": bootstrap_repetitions,
            "seed": bootstrap_seed,
            "confidence_level": 0.95,
            "paired_fixture_resampling": True,
            "note": "Paired model-vs-baseline intervals are calculated when baseline scores are supplied.",
        },
        "predictions": [
            {
                **asdict(record),
                "probabilities": list(record.probabilities),
            }
            for record in records
        ],
    }


def add_paired_rps_comparison(
    report: dict[str, Any],
    baseline_probabilities: Sequence[Sequence[float]],
    *,
    repetitions: int = DEFAULT_BOOTSTRAP_REPETITIONS,
    seed: int = DEFAULT_BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """Attach a paired model-minus-baseline RPS comparison on identical fixtures."""
    predictions = report.get("predictions", [])
    if len(predictions) != len(baseline_probabilities) or not predictions:
        raise BacktestError("Baseline probabilities must align one-to-one with predictions.")
    outcomes = [row["outcome"] for row in predictions]
    model_probs = [row["probabilities"] for row in predictions]
    model_eval = evaluate_predictions(outcomes, model_probs)
    baseline_eval = evaluate_predictions(outcomes, baseline_probabilities)
    model_scores = [row["rps"] for row in model_eval["match_scores"]]
    baseline_scores = [row["rps"] for row in baseline_eval["match_scores"]]
    comparison = paired_bootstrap_difference(
        model_scores, baseline_scores, n_bootstrap=repetitions, seed=seed
    )
    report["paired_rps_vs_baseline"] = comparison
    report["paired_rps_vs_baseline"]["model_rps"] = model_eval["rps"]
    report["paired_rps_vs_baseline"]["baseline_rps"] = baseline_eval["rps"]
    report["paired_rps_vs_baseline"]["baseline_label"] = "caller_supplied_baseline"
    return report


def write_backtest_outputs(report: Mapping[str, Any], output_prefix: str | Path) -> tuple[Path, Path]:
    """Write a complete JSON report and a flat per-fixture CSV."""
    prefix = Path(output_prefix)
    prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path = prefix.with_suffix(".json")
    csv_path = prefix.with_suffix(".csv")
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    predictions = list(report.get("predictions", []))
    fieldnames = [
        "fixture_id", "season", "kickoff_utc", "as_of", "outcome",
        "p_1", "p_x", "p_2", "training_match_count",
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in predictions:
            probabilities = row["probabilities"]
            writer.writerow({
                "fixture_id": row["fixture_id"],
                "season": row["season"],
                "kickoff_utc": row["kickoff_utc"],
                "as_of": row["as_of"],
                "outcome": row["outcome"],
                "p_1": probabilities[0],
                "p_x": probabilities[1],
                "p_2": probabilities[2],
                "training_match_count": row["training_match_count"],
            })
    return json_path, csv_path
