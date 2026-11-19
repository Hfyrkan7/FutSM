"""FutSM F-06: fail-closed, read-only 1X2 *review candidate* signal engine.

Consumes a historical F-05 validation report and separate, *unplayed* target
forecasts. This module does not fetch matches, train models, contact bookmakers,
place bets, write a database, publish recommendations or infer missing times.

A positive EV is merely an arithmetic diagnostic. Review candidacy requires
historical model evidence, independently verified model linkage, quote-time
provenance, validation scope and a conservative uncertainty bound. Even a
review candidate is explicitly NOT permission to execute/publish.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from math import isfinite
from typing import Any, Iterable, Mapping, Sequence

from src.baselines import BaselineError, market_probabilities

F06_VERSION = "f06-1.0"
OUTCOMES = ("1", "X", "2")
DEFAULT_BOOKMAKERS = ("Pinnacle", "Average", "Bet365", "Betway")


class F06Error(ValueError):
    """Invalid contract, not an instruction to change production data."""


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise F06Error(f"{field} must be a non-empty string")
    return value.strip()


def _utc(value: Any, field: str) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise F06Error(f"{field} invalid ISO-8601 timestamp") from exc
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise F06Error(f"{field} requires a timezone-aware timestamp")
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise F06Error(f"{field} must be a finite number")
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise F06Error(f"{field} must be a finite number") from exc
    if not isfinite(parsed):
        raise F06Error(f"{field} must be a finite number")
    return parsed


def _triplet(value: Any, field: str, *, normalize: bool = False) -> tuple[float, float, float]:
    if isinstance(value, Mapping):
        if set(value) != set(OUTCOMES):
            raise F06Error(f"{field} requires exactly 1/X/2 keys")
        values = [value[label] for label in OUTCOMES]
    elif isinstance(value, (tuple, list)) and len(value) == 3:
        values = value
    else:
        raise F06Error(f"{field} requires exactly three 1/X/2 values")
    nums = tuple(_number(v, field) for v in values)
    if normalize:
        if any(x <= 1 for x in nums):
            raise F06Error(f"{field}: decimal odds must be >1")
    elif any(x < 0 or x > 1 for x in nums):
        raise F06Error(f"{field}: probabilities must lie in [0,1]")
    return nums  # type: ignore[return-value]


def _report_gate(report: Mapping[str, Any]) -> tuple[list[str], set[tuple[str, str]], set[str], str, tuple[str, ...]]:
    """Validate F-05 linkage; return unmet gates and F-05 in-scope population."""
    if report.get("schema_version") != "f05-1.0":
        raise F06Error("Historical evidence must be an F-05 v1 report")
    policy = report.get("policy") or {}
    comp = report.get("comparison") or {}
    if not isinstance(policy, Mapping) or not isinstance(comp, Mapping):
        raise F06Error("Invalid F-05 policy/comparison contract")
    method = policy.get("margin_method", "proportional")
    if method not in {"proportional", "power", "shin"}:
        raise F06Error("Unrecognized F-05 market margin method")
    pref = policy.get("bookmaker_preferences", DEFAULT_BOOKMAKERS)
    if not isinstance(pref, (list, tuple)) or not pref or any(not isinstance(x, str) or not x.strip() for x in pref):
        raise F06Error("Invalid F-05 bookmaker preferences")
    preferences = tuple(pref)
    if len({x.casefold() for x in preferences}) != len(preferences):
        raise F06Error("Duplicate bookmaker preferences")
    blocked: list[str] = []
    if report.get("performance_claim_allowed") is not True:
        blocked.append("f05_performance_not_approved")
    if policy.get("odds_time_policy") != "strict":
        blocked.append("f05_not_strict_recorded")
    if policy.get("source_evidence_approved") is not True:
        blocked.append("source_evidence_not_approved")
    adequacy = report.get("sample_sufficiency") or {}
    if not isinstance(adequacy, Mapping) or adequacy.get("sufficient") is not True:
        blocked.append("historical_sample_insufficient")
    metrics = comp.get("metrics")
    if not isinstance(metrics, Mapping) or not isinstance(metrics.get("model"), Mapping) or not isinstance(metrics.get("market"), Mapping):
        blocked.append("market_comparison_missing")
    else:
        m_rps = _number(metrics["model"].get("rps"), "f05.model.rps")
        b_rps = _number(metrics["market"].get("rps"), "f05.market.rps")
        if m_rps >= b_rps:
            blocked.append("model_not_better_than_market")
    paired = comp.get("paired_rps")
    if not isinstance(paired, Mapping) or not isinstance(paired.get("market"), Mapping):
        blocked.append("paired_market_confidence_missing")
    else:
        market_ci = paired["market"]
        upper = _number(market_ci.get("ci_upper"), "f05.paired_rps.market.ci_upper")
        mean = _number(market_ci.get("mean_difference_model_minus_baseline"), "f05.paired_rps.market.mean")
        if mean >= 0 or upper >= 0:
            blocked.append("market_superiority_not_established")
    rows = comp.get("rows") or []
    if not isinstance(rows, list):
        raise F06Error("F-05 comparison rows must be a list")
    scope: set[tuple[str, str]] = set()
    history_ids: set[str] = set()
    for row in rows:
        if not isinstance(row, Mapping):
            raise F06Error("F-05 comparison row must be a mapping")
        scope.add((_text(row.get("source"), "f05.source"), _text(row.get("league"), "f05.league")))
        history_ids.add(_text(row.get("fixture_id"), "f05.fixture_id"))
        market = row.get("market") or {}
        if not isinstance(market, Mapping) or market.get("status") != "available" or market.get("is_proxy") is True or market.get("captured_at_basis") != "recorded" or market.get("market_type") == "unknown":
            blocked.append("f05_comparison_contains_unsafe_market")
    if not rows:
        blocked.append("f05_comparison_scope_missing")
    return sorted(set(blocked)), scope, history_ids, method, preferences


def _quote(snapshots: Any, *, as_of: datetime, kickoff: datetime,
           method: str, preferences: Sequence[str], max_quote_age_minutes: float) -> dict[str, Any]:
    """One complete same-provenance market quote recorded by analysis time."""
    if not isinstance(snapshots, (list, tuple)):
        raise F06Error("market_snapshots must be a sequence")
    allowed = {x.casefold(): i for i, x in enumerate(preferences)}
    eligible: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    for index, snap in enumerate(snapshots):
        if not isinstance(snap, Mapping):
            raise F06Error("Each market snapshot must be a mapping")
        bookmaker = snap.get("bookmaker")
        if not isinstance(bookmaker, str) or bookmaker.casefold() not in allowed:
            continue
        if snap.get("captured_at_basis") != "recorded":
            continue
        if snap.get("market_type") not in {"closing", "pre_match"}:
            continue
        try:
            captured = _utc(snap.get("captured_at"), "snapshot.captured_at")
            if captured > as_of or captured >= kickoff:
                continue
            age_minutes = (as_of - captured).total_seconds() / 60.0
            if age_minutes > max_quote_age_minutes:
                continue
            supplied = snap.get("kickoff_utc")
            if supplied is not None and _utc(supplied, "snapshot.kickoff_utc") != kickoff:
                continue
            odds = _triplet(snap.get("odds_1x2"), "snapshot.odds_1x2", normalize=True)
            probs = market_probabilities(odds, method)
        except (F06Error, BaselineError, ValueError, TypeError, OverflowError, ZeroDivisionError):
            continue
        payload = {
            "status": "available", "bookmaker": bookmaker,
            "market_type": snap["market_type"],
            "captured_at_basis": "recorded", "captured_at": _iso(captured),
            "odds_1x2": list(odds), "probabilities": list(probs),
            "margin_method": method, "quote_age_minutes": age_minutes,
        }
        rank = (
            {"closing": 0, "pre_match": 1}[snap["market_type"]],
            allowed[bookmaker.casefold()], -captured.timestamp(), index,
        )
        eligible.append((rank, payload))
    if not eligible:
        return {"status": "unavailable", "reason": "no_verified_pre_analysis_quote"}
    return min(eligible, key=lambda x: x[0])[1]


def _valid_threshold(value: Any, field: str, *, upper: float = 1.0) -> float:
    x = _number(value, field)
    if not 0 <= x <= upper:
        raise F06Error(f"{field} must lie in [0,{upper}]")
    return x


def run_f06_signal_engine(
    f05_report: Mapping[str, Any], targets: Iterable[Mapping[str, Any]], *,
    approved_model_version: str | None = None,
    model_identity_verified: bool = False,
    uncertainty_evidence_verified: bool = False,
    min_ev: float = 0.03,
    min_market_edge: float = 0.02,
    min_conservative_ev: float = 0.01,
    min_model_probability: float = 0.35,
    max_quote_age_minutes: float = 120.0,
    max_model_age_minutes: float = 120.0,
    analysis_run_id: str = "f06-local-diagnostic",
) -> dict[str, Any]:
    """Evaluate upcoming targets; never use F-05 historical outcomes as targets.

    All review gates must be satisfied before emitting a manual-review candidate.
    The function never declares a wager safe, profitable or authorized.
    """
    if not isinstance(f05_report, Mapping):
        raise F06Error("f05_report must be a mapping")
    if not isinstance(model_identity_verified, bool) or not isinstance(uncertainty_evidence_verified, bool):
        raise F06Error("Evidence flags must be boolean")
    thresholds = {
        "min_ev": _valid_threshold(min_ev, "min_ev"),
        "min_market_edge": _valid_threshold(min_market_edge, "min_market_edge"),
        "min_conservative_ev": _valid_threshold(min_conservative_ev, "min_conservative_ev"),
        "min_model_probability": _valid_threshold(min_model_probability, "min_model_probability"),
        "max_quote_age_minutes": _valid_threshold(max_quote_age_minutes, "max_quote_age_minutes", upper=10080.0),
        "max_model_age_minutes": _valid_threshold(max_model_age_minutes, "max_model_age_minutes", upper=10080.0),
    }
    run_id = _text(analysis_run_id, "analysis_run_id")
    if approved_model_version is not None:
        _text(approved_model_version, "approved_model_version")
    blocked, scope, history_ids, method, preferences = _report_gate(f05_report)
    if not model_identity_verified or not approved_model_version:
        blocked.append("model_identity_not_independently_verified")
    if not uncertainty_evidence_verified:
        blocked.append("uncertainty_method_not_independently_verified")
    blocked = sorted(set(blocked))
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in targets:
        if not isinstance(raw, Mapping):
            raise F06Error("Each target must be a mapping")
        fid = _text(raw.get("fixture_id"), "fixture_id")
        if fid in seen:
            raise F06Error(f"Duplicate target fixture_id: {fid}")
        seen.add(fid)
        source = _text(raw.get("source"), f"{fid}.source")
        league = _text(raw.get("league"), f"{fid}.league")
        season = _text(raw.get("season"), f"{fid}.season")
        version = _text(raw.get("model_version"), f"{fid}.model_version")
        if "outcome" in raw or "result" in raw or "home_goals" in raw or "away_goals" in raw:
            raise F06Error(f"{fid}: upcoming target must not contain realized outcome or score")
        kickoff = _utc(raw.get("kickoff_utc"), f"{fid}.kickoff_utc")
        as_of = _utc(raw.get("as_of"), f"{fid}.as_of")
        generated = _utc(raw.get("model_generated_at"), f"{fid}.model_generated_at")
        training_cutoff = _utc(raw.get("model_training_cutoff"), f"{fid}.model_training_cutoff")
        if as_of >= kickoff:
            raise F06Error(f"{fid}: analysis as_of must be before kickoff")
        if generated > as_of or training_cutoff >= generated:
            raise F06Error(f"{fid}: model training/generation timestamps violate chronology")
        model_age_minutes = (as_of - generated).total_seconds() / 60.0
        probs = _triplet(raw.get("model_probabilities"), f"{fid}.model_probabilities")
        if abs(sum(probs)-1) > 1e-8:
            raise F06Error(f"{fid}: model probabilities must sum to one")
        lower_raw = raw.get("probability_lower_bounds")
        lower = None
        if lower_raw is not None:
            lower = _triplet(lower_raw, f"{fid}.probability_lower_bounds")
            if any(lo > p + 1e-10 for lo, p in zip(lower, probs)):
                raise F06Error(f"{fid}: lower probability bound exceeds model probability")
        reasons = list(blocked)
        if fid in history_ids:
            reasons.append("target_overlaps_f05_validation_sample")
        if raw.get("kickoff_tz_basis") != "verified":
            reasons.append("target_kickoff_not_verified")
        if (source, league) not in scope:
            reasons.append("target_outside_f05_source_league_scope")
        if not approved_model_version or version != approved_model_version:
            reasons.append("target_model_version_mismatch")
        if model_age_minutes > thresholds["max_model_age_minutes"]:
            reasons.append("model_forecast_stale")
        if lower is None:
            reasons.append("uncertainty_lower_bounds_missing")
        if not isinstance(raw.get("uncertainty_method"), str) or not raw.get("uncertainty_method", "").strip():
            reasons.append("uncertainty_method_missing")
        quote = _quote(raw.get("market_snapshots", ()), as_of=as_of,
                       kickoff=kickoff, method=method, preferences=preferences,
                       max_quote_age_minutes=thresholds["max_quote_age_minutes"])
        candidates: list[dict[str, Any]] = []
        if quote["status"] == "available":
            for i, selection in enumerate(OUTCOMES):
                p = probs[i]
                odd = quote["odds_1x2"][i]
                market_p = quote["probabilities"][i]
                ev = p*odd - 1.0
                implied_break_even = 1.0/odd
                conservative_ev = (lower[i]*odd-1.0) if lower is not None else None
                candidate_reasons = []
                if ev < thresholds["min_ev"]:
                    candidate_reasons.append("ev_below_threshold")
                if p-market_p < thresholds["min_market_edge"]:
                    candidate_reasons.append("market_edge_below_threshold")
                if p < thresholds["min_model_probability"]:
                    candidate_reasons.append("model_probability_below_threshold")
                if conservative_ev is None or conservative_ev < thresholds["min_conservative_ev"]:
                    candidate_reasons.append("conservative_ev_below_threshold")
                candidates.append({
                    "selection": selection, "model_probability": p,
                    "market_probability": market_p, "market_edge": p-market_p,
                    "decimal_odds": odd, "implied_break_even_probability": implied_break_even,
                    "ev": ev, "probability_lower_bound": lower[i] if lower is not None else None,
                    "conservative_ev": conservative_ev,
                    "threshold_reasons": candidate_reasons,
                })
            if not any(not item["threshold_reasons"] for item in candidates):
                reasons.append("no_selection_clears_thresholds")
        else:
            reasons.append(quote["reason"])
        eligible = [item for item in candidates if not item["threshold_reasons"]]
        eligible.sort(key=lambda item: (-item["conservative_ev"], -item["ev"], OUTCOMES.index(item["selection"])))
        reasons = sorted(set(reasons))
        status = "candidate_for_manual_review" if not reasons and eligible else "no_signal"
        rows.append({
            "fixture_id": fid, "source": source, "league": league, "season": season,
            "kickoff_utc": _iso(kickoff), "as_of": _iso(as_of),
            "model_version": version, "model_generated_at": _iso(generated),
            "model_training_cutoff": _iso(training_cutoff),
            "model_age_minutes": model_age_minutes,
            "status": status, "selected": eligible[0] if status == "candidate_for_manual_review" else None,
            "eligible_selection_count": len(eligible), "market": quote,
            "selection_diagnostics": candidates, "reasons": reasons,
        })
    tally = Counter(row["status"] for row in rows)
    return {
        "schema_version": F06_VERSION, "analysis_run_id": run_id,
        "source_report_schema": f05_report["schema_version"],
        "status": "review_candidates_present" if tally["candidate_for_manual_review"] else "no_signal",
        "execution_permitted": False, "publication_permitted": False,
        "performance_claim_allowed": False,
        "thresholds": thresholds,
        "evidence_gates": {
            "f05_approved_model_version": approved_model_version,
            "model_identity_verified": model_identity_verified,
            "uncertainty_evidence_verified": uncertainty_evidence_verified,
            "unmet": blocked,
        },
        "counts": {"targets": len(rows), "manual_review_candidates": tally["candidate_for_manual_review"],
                   "no_signal": tally["no_signal"],
                   "recorded_market_available": sum(r["market"]["status"] == "available" for r in rows)},
        "rows": rows,
        "warnings": [
            "EV and market edge are mathematical diagnostics, not evidence of profitability.",
            "No automated betting, publication or production database writes are authorized.",
        ],
    }
