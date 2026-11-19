"""FutSM F-05: chronological, same-fixture 1X2 comparison (read-only).

Public entrypoint: run_f05_comparison. No database engine, network or writer
is imported. The market baseline is evaluated at the *target kickoff*, never
at a future data capture. Kickoff proxies are clearly diagnostic-only.
"""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timezone
from math import isfinite
from typing import Any, Callable, Iterable, Mapping, Sequence

from src.backtest import BacktestError, run_walk_forward_backtest
from src.baselines import (
    BaselineError, EqualProbabilityBaseline, LeaguePriorBaseline,
    market_probabilities, validate_probabilities,
)
from src.evaluation import (
    evaluate_predictions, match_score_vectors, paired_bootstrap_difference,
    assess_sample_sufficiency,
)

F05_VERSION = "f05-1.0"
OUTCOMES = ("1", "X", "2")
POLICIES = ("strict", "kickoff_convention")
DEFAULT_BOOKMAKERS = ("Pinnacle", "Average", "Bet365", "Betway")


class F05Error(ValueError):
    """A broken contract or unsafe forecast input."""


def _utc(value: Any, *, field: str, accept_none: bool = False) -> datetime | None:
    if value is None and accept_none:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise F05Error(f"{field}: invalid ISO-8601 time") from exc
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise F05Error(f"{field}: timezone-aware UTC timestamp required")
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _probabilities(value: Any, label: str) -> tuple[float, float, float]:
    try:
        return validate_probabilities(value)
    except (TypeError, ValueError, BaselineError, OverflowError) as exc:
        raise F05Error(f"{label}: invalid probability triple: {exc}") from exc


def _odds_triplet(value: Any) -> tuple[float, float, float]:
    if isinstance(value, Mapping):
        value = (value.get("1"), value.get("X"), value.get("2"))
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise F05Error("Incomplete 1X2 market: need 1/X/2 from one snapshot group")
    try:
        parsed = tuple(float(x) for x in value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise F05Error("1X2 market has non-numeric odds") from exc
    if any(not isfinite(x) or x <= 1 for x in parsed):
        raise F05Error("1X2 market odds must be finite and >1")
    return parsed  # type: ignore[return-value]


def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise F05Error(f"{field} must be a non-empty string")
    return value.strip()


def _prepare(matches: Iterable[Mapping[str, Any]]) -> tuple[list[dict], dict, int]:
    """Fail on contradictory contracts, exclude genuinely unavailable data."""
    included: list[dict] = []
    reasons: Counter[str] = Counter()
    seen: set[str] = set()
    input_count = 0
    for raw in matches:
        input_count += 1
        if not isinstance(raw, Mapping):
            raise F05Error("Each match must be a mapping")
        fid = str(raw.get("fixture_id", "")).strip()
        if not fid or fid in seen:
            raise F05Error(f"Duplicate or empty fixture_id: {fid!r}")
        seen.add(fid)
        league = _required_text(raw.get("league"), f"{fid}.league")
        season = _required_text(raw.get("season"), f"{fid}.season")
        source = _required_text(raw.get("source"), f"{fid}.source")
        basis = raw.get("kickoff_tz_basis")
        if basis != "verified":
            reasons["kickoff_not_verified"] += 1
            continue
        kickoff = _utc(raw.get("kickoff_utc"), field=f"{fid}.kickoff_utc", accept_none=True)
        if kickoff is None:
            reasons["kickoff_not_verified"] += 1
            continue
        local_day = raw.get("kickoff_date")
        if local_day is None:
            raise F05Error(f"{fid}.kickoff_date: source-local calendar date required")
        try:
            local_day = date.fromisoformat(local_day) if isinstance(local_day, str) else local_day
        except ValueError as exc:
            raise F05Error(f"{fid}.kickoff_date: invalid date") from exc
        if not isinstance(local_day, date) or isinstance(local_day, datetime):
            raise F05Error(f"{fid}.kickoff_date must be a date")
        outcome = raw.get("outcome")
        if outcome is None:
            reasons["result_not_available"] += 1
            continue
        if outcome not in OUTCOMES:
            raise F05Error(f"{fid}.outcome must be one of {OUTCOMES}")
        available = _utc(raw.get("result_available_at"), field=f"{fid}.result_available_at", accept_none=True)
        if available is None:
            reasons["result_timestamp_missing"] += 1
            continue
        if available < kickoff:
            raise F05Error(f"{fid}.result_available_at precedes kickoff")
        features = raw.get("features", {})
        feature_times = raw.get("feature_available_at", {})
        if not isinstance(features, Mapping) or not isinstance(feature_times, Mapping):
            raise F05Error(f"{fid}: features and feature_available_at must be mappings")
        if set(features) != set(feature_times):
            raise F05Error(f"{fid}: features and feature availability keys differ")
        # Backtest will independently enforce availability and outcome isolation.
        feature_times = {k: _iso(_utc(v, field=f"{fid}.feature_available_at[{k}]"))
                         for k, v in feature_times.items()}
        snapshots = raw.get("market_snapshots", ())
        if not isinstance(snapshots, (tuple, list)):
            raise F05Error(f"{fid}.market_snapshots must be a sequence")
        included.append({
            "fixture_id": fid, "league": league, "season": season, "source": source,
            "kickoff_date": local_day.isoformat(), "kickoff_utc": _iso(kickoff),
            "result_available_at": _iso(available), "outcome": outcome,
            "features": dict(features), "feature_available_at": feature_times,
            "market_snapshots": list(snapshots),
        })
    return sorted(included, key=lambda m: (m["kickoff_utc"], m["fixture_id"])), dict(sorted(reasons.items())), input_count


def _market_for_target(match: Mapping[str, Any], *, cutoff: datetime, policy: str,
                       method: str, bookmakers: Sequence[str]) -> dict[str, Any]:
    """Choose one *complete*, same-provenance 1X2 market with deterministic ranking."""
    candidates: list[tuple[tuple, dict]] = []
    invalid = 0
    temporal_excluded = 0
    preference = {name.casefold(): i for i, name in enumerate(bookmakers)}
    for index, snap in enumerate(match["market_snapshots"]):
        if not isinstance(snap, Mapping):
            invalid += 1
            continue
        bookmaker = snap.get("bookmaker")
        if not isinstance(bookmaker, str) or bookmaker.casefold() not in preference:
            continue
        market_type = snap.get("market_type", "unknown")
        if market_type not in {"closing", "pre_match", "unknown"}:
            invalid += 1
            continue
        basis = snap.get("captured_at_basis", "unknown")
        try:
            if basis == "recorded":
                captured = _utc(snap.get("captured_at"), field="snapshot.captured_at")
                if captured >= cutoff:  # at kickoff is NOT a provably pre-match quote
                    temporal_excluded += 1
                    continue
                proxy = False
            elif basis == "kickoff_proxy" and policy == "kickoff_convention":
                # Only accept a proxy referring to *this* kickoff, never a later time.
                proxy_kickoff = _utc(snap.get("kickoff_utc"), field="snapshot.kickoff_utc")
                if proxy_kickoff != cutoff:
                    temporal_excluded += 1
                    continue
                captured = proxy_kickoff
                proxy = True
            else:
                temporal_excluded += 1
                continue
            odds = _odds_triplet(snap.get("odds_1x2"))
            probs = market_probabilities(odds, method=method)
        except (F05Error, BaselineError, TypeError, ValueError, ZeroDivisionError):
            invalid += 1
            continue
        payload = {
            "status": "available", "bookmaker": bookmaker,
            "market_type": market_type, "captured_at_basis": basis,
            "timestamp_used": _iso(captured), "is_proxy": proxy,
            "odds_1x2": list(odds), "probabilities": list(probs),
            "method": method,
            "warning": ("kickoff_proxy is NOT a recorded pre-match timestamp"
                        if proxy else ("odds_type unknown" if market_type == "unknown" else None)),
        }
        # recorded > proxy; closing > pre-match > unknown; bookmaker order;
        # latest genuine recorded quote if the above dimensions tie.
        rank = (
            1 if proxy else 0,
            {"closing": 0, "pre_match": 1, "unknown": 2}[market_type],
            preference[bookmaker.casefold()],
            -captured.timestamp(), index,
        )
        candidates.append((rank, payload))
    if candidates:
        return min(candidates, key=lambda x: x[0])[1]
    if not match["market_snapshots"]:
        reason = "no_market_snapshots"
    elif temporal_excluded and not invalid:
        reason = "no_temporally_eligible_odds"
    else:
        reason = "no_complete_valid_eligible_market"
    return {"status": "unavailable", "reason": reason, "probabilities": None}


def run_f05_comparison(
    matches: Iterable[Mapping[str, Any]],
    model_factory: Callable[[], Any],
    *,
    min_training_matches: int = 500,
    odds_time_policy: str = "strict",
    market_method: str = "proportional",
    bookmaker_preferences: Sequence[str] = DEFAULT_BOOKMAKERS,
    league_prior_alpha: float = 0.0,
    source_evidence_approved: bool = False,
    bootstrap_repetitions: int = 10_000,
    bootstrap_seed: int = 42,
) -> dict[str, Any]:
    """Join model/equal/league-prior/market on EXACTLY the same fixtures.

    Features and result availability follow existing walk-forward backtest.
    A public performance claim needs sufficient data, verified source evidence,
    strict recorded market times, and an entirely non-proxy common sample.
    """
    if odds_time_policy not in POLICIES:
        raise F05Error(f"odds_time_policy must be one of {POLICIES}")
    if market_method not in {"proportional", "power", "shin"}:
        raise F05Error("Unknown market margin-removal method")
    if not callable(model_factory):
        raise F05Error("model_factory must be callable")
    if not isinstance(min_training_matches, int) or isinstance(min_training_matches, bool) or min_training_matches < 0:
        raise F05Error("min_training_matches must be a nonnegative integer")
    if not isinstance(bootstrap_repetitions, int) or isinstance(bootstrap_repetitions, bool) or bootstrap_repetitions < 1:
        raise F05Error("bootstrap_repetitions must be a positive integer")
    if not isinstance(bootstrap_seed, int) or isinstance(bootstrap_seed, bool):
        raise F05Error("bootstrap_seed must be an integer")
    if not isinstance(source_evidence_approved, bool):
        raise F05Error("source_evidence_approved must be boolean")
    if not isinstance(bookmaker_preferences, (list, tuple)) or not bookmaker_preferences:
        raise F05Error("bookmaker_preferences must be nonempty")
    if any(not isinstance(s, str) or not s.strip() for s in bookmaker_preferences):
        raise F05Error("bookmaker_preferences must be nonempty strings")
    if len({s.casefold() for s in bookmaker_preferences}) != len(bookmaker_preferences):
        raise F05Error("bookmaker_preferences contain duplicate bookmaker")
    if not isinstance(league_prior_alpha, (int, float)) or isinstance(league_prior_alpha, bool) or not isfinite(league_prior_alpha) or league_prior_alpha < 0:
        raise F05Error("league_prior_alpha must be finite and nonnegative")

    accepted, initial_exclusions, total_count = _prepare(matches)
    warnings: list[str] = []
    if len({row["season"] for row in accepted}) < 2:
        return {
            "schema_version": F05_VERSION, "status": "insufficient_data",
            "performance_claim_allowed": False,
            "counts": {"input_matches": total_count, "eligible_match_contracts": len(accepted),
                       "model_predictions": 0, "common_matches": 0,
                       "excluded_before_backtest": initial_exclusions},
            "comparison": {"fixture_ids": [], "metrics": None, "paired_rps": None, "rows": []},
            "warnings": ["Need at least two chronological seasons with verified UTC and result timestamps."],
        }

    # The existing Phase 10 runner guarantees train/result/feature cutoffs.
    # Odds are deliberately removed from views passed into model_factory.
    model_rows = [
        {k: row[k] for k in ("fixture_id", "season", "kickoff_utc", "result_available_at",
                              "outcome", "features", "feature_available_at")}
        for row in accepted
    ]
    backtest = run_walk_forward_backtest(
        model_rows, model_factory, min_training_matches=min_training_matches
    )
    by_id = {row["fixture_id"]: row for row in accepted}
    exclusion_counts: Counter[str] = Counter()
    records: list[dict] = []
    # Backtest is the ONLY authority on which model predictions are eligible.
    for prediction in backtest["predictions"]:
        fid = prediction["fixture_id"]
        target = by_id[fid]
        cutoff = _utc(prediction["as_of"], field=f"{fid}.as_of")
        training = [
            {"league": previous["league"], "outcome": previous["outcome"]}
            for previous in accepted
            if previous["fixture_id"] != fid
            and _utc(previous["kickoff_utc"], field="kickoff") < cutoff
            and _utc(previous["result_available_at"], field="result_available_at") < cutoff
        ]
        equal = EqualProbabilityBaseline().fit(training).predict_proba([target], as_of=_iso(cutoff))[0]
        prior = LeaguePriorBaseline(alpha=float(league_prior_alpha)).fit(training)
        try:
            prior_probs = prior.predict_proba([target], as_of=_iso(cutoff))[0]
        except BaselineError:
            prior_probs = None
            exclusion_counts["league_prior_unavailable"] += 1
        market = _market_for_target(
            target, cutoff=cutoff, policy=odds_time_policy,
            method=market_method, bookmakers=bookmaker_preferences,
        )
        if market["status"] != "available":
            exclusion_counts["market_" + market["reason"]] += 1
        record = {
            "fixture_id": fid, "league": target["league"], "season": target["season"],
            "source": target["source"], "kickoff_date": target["kickoff_date"],
            "kickoff_utc": target["kickoff_utc"], "as_of": _iso(cutoff),
            "outcome": target["outcome"],
            "model": list(_probabilities(prediction["probabilities"], "model")),
            "equal_probability": list(_probabilities(equal, "equal")),
            "league_prior": (list(_probabilities(prior_probs, "league prior"))
                             if prior_probs is not None else None),
            "market": market,
        }
        records.append(record)

    common = [r for r in records
              if r["league_prior"] is not None and r["market"]["status"] == "available"]
    outcomes = [r["outcome"] for r in common]
    all_p = {
        "model": [r["model"] for r in common],
        "equal_probability": [r["equal_probability"] for r in common],
        "league_prior": [r["league_prior"] for r in common],
        "market": [r["market"]["probabilities"] for r in common],
    }
    metrics = {key: evaluate_predictions(outcomes, values) for key, values in all_p.items()} if common else None
    common_seasons = [r["season"] for r in common]
    # The sufficiency rule applies to SAME common match set, not a larger model-only sample.
    train_counts = {r["fixture_id"]: r["training_match_count"] for r in backtest["predictions"]}
    sample = assess_sample_sufficiency(
        training_match_count=min((train_counts[r["fixture_id"]] for r in common), default=0),
        test_outcomes=outcomes, test_seasons=common_seasons,
    )
    proxy_present = any(r["market"].get("is_proxy", False) for r in common)
    unknown_type = any(r["market"].get("market_type") == "unknown" for r in common)
    approved = (bool(common) and bool(sample["sufficient"])
                and odds_time_policy == "strict" and not proxy_present
                and not unknown_type and source_evidence_approved)
    paired = None
    if approved:
        paired = {}
        for baseline in ("equal_probability", "league_prior", "market"):
            model_rps = [x["rps"] for x in match_score_vectors(outcomes, all_p["model"])]
            ref_rps = [x["rps"] for x in match_score_vectors(outcomes, all_p[baseline])]
            paired[baseline] = paired_bootstrap_difference(
                model_rps, ref_rps, n_bootstrap=bootstrap_repetitions, seed=bootstrap_seed
            )
    if not sample["sufficient"]:
        warnings.append("Common comparison sample is below approved adequacy thresholds; no performance claim.")
    if odds_time_policy != "strict":
        warnings.append("kickoff_convention is diagnostic-only; proxy odds are not recorded quotes.")
    if unknown_type:
        warnings.append("Selected market odds type is unknown on some matches.")
    if not source_evidence_approved:
        warnings.append("Independent source/timezone/usage evidence has not been approved.")
    if not common:
        warnings.append("No common fixtures with all four available predictions; metrics suppressed.")
    return {
        "schema_version": F05_VERSION,
        "status": "comparison_ready" if approved else "diagnostic_only",
        "performance_claim_allowed": approved,
        "policy": {
            "odds_time_policy": odds_time_policy, "margin_method": market_method,
            "bookmaker_preferences": list(bookmaker_preferences),
            "league_prior_alpha": float(league_prior_alpha),
            "source_evidence_approved": source_evidence_approved,
            "pre_match_capture_rule": "recorded timestamp strictly BEFORE target kickoff",
            "model_cutoff_rule": "target kickoff; training result_available_at strictly BEFORE as_of",
            "outcome_order": list(OUTCOMES),
        },
        "counts": {
            "input_matches": total_count, "eligible_match_contracts": len(accepted),
            "model_predictions": len(records), "common_matches": len(common),
            "market_available": sum(r["market"]["status"] == "available" for r in records),
            "league_prior_available": sum(r["league_prior"] is not None for r in records),
            "excluded_before_backtest": initial_exclusions,
            "excluded_from_comparison": dict(sorted(exclusion_counts.items())),
        },
        "sample_sufficiency": sample,
        "backtest": {"status": backtest["status"], "walk_forward": backtest["walk_forward"],
                     "sample_sufficiency": backtest["sample_sufficiency"]},
        "comparison": {
            "fixture_ids": [r["fixture_id"] for r in common],
            "metrics": metrics, "paired_rps": paired,
            "rows": common,
        },
        "availability": records,
        "warnings": warnings,
    }
