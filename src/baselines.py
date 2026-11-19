"""Phase 10c: reproducible 1X2 baselines and market snapshot selection.

Odds are decimal prices in home/draw/away (1/X/2) order. Market snapshots
must carry an explicit timestamp basis; kickoff proxies are never described
as recorded capture times.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite
from typing import Any, Iterable, Mapping, Sequence

OUTCOME_ORDER = ("1", "X", "2")
MARKET_METHODS = ("proportional", "power", "shin")


class BaselineError(ValueError):
    """Invalid baseline input or unavailable prediction."""


def _get(obj: Any, key: str, default: Any = None) -> Any:
    return obj.get(key, default) if isinstance(obj, Mapping) else getattr(obj, key, default)


def _utc(value: datetime | str) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise BaselineError("Timestamp must be timezone-aware.")
    return value.astimezone(timezone.utc)


def _positive_odds(odds: Sequence[float]) -> tuple[float, float, float]:
    if len(odds) != 3:
        raise BaselineError("Exactly three 1X2 odds are required.")
    values = tuple(float(x) for x in odds)
    if any(not isfinite(x) or x <= 1.0 for x in values):
        raise BaselineError("Decimal odds must be finite and greater than 1.")
    return values  # type: ignore[return-value]


def validate_probabilities(probabilities: Sequence[float]) -> tuple[float, float, float]:
    if len(probabilities) != 3:
        raise BaselineError("Exactly three probabilities are required.")
    values = tuple(float(x) for x in probabilities)
    if any(not isfinite(x) or x < 0.0 or x > 1.0 for x in values):
        raise BaselineError("Probabilities must be finite and in [0, 1].")
    if abs(sum(values) - 1.0) > 1e-9:
        raise BaselineError("Probabilities must sum to 1.")
    return values  # type: ignore[return-value]


def remove_margin_proportional(odds: Sequence[float]) -> tuple[float, float, float]:
    """Normalize inverse odds."""
    raw = tuple(1.0 / x for x in _positive_odds(odds))
    total = sum(raw)
    return tuple(x / total for x in raw)  # type: ignore[return-value]


def remove_margin_power(odds: Sequence[float]) -> tuple[float, float, float]:
    """Power method: solve sum((1/odds)**k) = 1."""
    inv = tuple(1.0 / x for x in _positive_odds(odds))
    if sum(inv) <= 1.0:
        return remove_margin_proportional(odds)
    lo, hi = 0.0, 1.0
    while sum(x ** hi for x in inv) > 1.0:
        hi *= 2.0
        if hi > 1024:
            raise BaselineError("Could not bracket power-method solution.")
    for _ in range(120):
        mid = (lo + hi) / 2.0
        if sum(x ** mid for x in inv) > 1.0:
            lo = mid
        else:
            hi = mid
    return validate_probabilities(tuple(x ** ((lo + hi) / 2.0) for x in inv))


def _shin_raw(z: float, inv: tuple[float, float, float]) -> tuple[float, float, float]:
    total = sum(inv)
    values = tuple(
        ( (z*z + 4.0*(1.0-z)*(x*x/total))**0.5 - z ) / (2.0*(1.0-z))
        for x in inv
    )
    return values  # type: ignore[return-value]


def remove_margin_shin(odds: Sequence[float]) -> tuple[float, float, float]:
    """Shin method with bounded bisection for its insider-trading parameter."""
    inv = tuple(1.0 / x for x in _positive_odds(odds))
    if sum(inv) <= 1.0 + 1e-12:
        return remove_margin_proportional(odds)
    lo, hi = 0.0, 0.999999
    f_lo, f_hi = sum(_shin_raw(lo, inv))-1.0, sum(_shin_raw(hi, inv))-1.0
    if f_lo * f_hi > 0:
        return remove_margin_proportional(odds)
    for _ in range(120):
        mid = (lo + hi) / 2.0
        if (sum(_shin_raw(mid, inv))-1.0) > 0:
            lo = mid
        else:
            hi = mid
    raw = _shin_raw((lo + hi) / 2.0, inv)
    total = sum(raw)
    if total <= 0 or any(not isfinite(x) or x < 0 for x in raw):
        return remove_margin_proportional(odds)
    return validate_probabilities(tuple(x / total for x in raw))


def market_probabilities(odds: Sequence[float], method: str = "proportional"):
    methods = {
        "proportional": remove_margin_proportional,
        "power": remove_margin_power,
        "shin": remove_margin_shin,
    }
    try:
        return methods[method](odds)
    except KeyError as exc:
        raise BaselineError(f"Unknown margin-removal method: {method}") from exc


@dataclass(frozen=True)
class MarketSelection:
    snapshot: Any
    bookmaker: str
    market_type: str
    captured_at_basis: str
    timestamp_used: datetime
    is_proxy: bool
    warning: str | None = None


def select_market_snapshot(
    snapshots: Iterable[Any], *, as_of: datetime | str, allow_kickoff_proxy: bool = True
) -> MarketSelection | None:
    """Select recorded closing odds first (Pinnacle, then average), then pre-match.

    Recorded snapshots require captured_at <= as_of. kickoff_proxy requires a
    kickoff_utc <= as_of and is explicitly marked as a proxy. Unknown timestamps
    and future observations are excluded.
    """
    cutoff = _utc(as_of)
    eligible = []
    for snap in snapshots:
        basis = str(_get(snap, "captured_at_basis", "unknown")).lower()
        market = str(_get(snap, "market_type", _get(snap, "snapshot_type", ""))).lower()
        bookmaker = str(_get(snap, "bookmaker", "")).lower()
        if market not in {"closing", "pre_match"} or bookmaker not in {"pinnacle", "average", "avg"}:
            continue
        if basis == "recorded":
            captured = _get(snap, "captured_at")
            if captured is None:
                continue
            timestamp = _utc(captured)
            if timestamp > cutoff:
                continue
            proxy = False
        elif basis == "kickoff_proxy" and allow_kickoff_proxy:
            kickoff = _get(snap, "kickoff_utc")
            if kickoff is None:
                continue
            timestamp = _utc(kickoff)
            if timestamp > cutoff:
                continue
            proxy = True
        else:
            continue
        # Timestamp provenance first; then closing before pre-match; then book.
        rank = (
            0 if basis == "recorded" else 1,
            0 if market == "closing" else 1,
            0 if bookmaker == "pinnacle" else 1,
        )
        selection = MarketSelection(
            snapshot=snap,
            bookmaker="average" if bookmaker == "avg" else bookmaker,
            market_type=market,
            captured_at_basis=basis,
            timestamp_used=timestamp,
            is_proxy=proxy,
            warning=("kickoff_proxy is a kickoff-time proxy, not a recorded capture time."
                     if proxy else None),
        )
        eligible.append((rank, selection))
    return min(eligible, key=lambda item: item[0])[1] if eligible else None


def _outcome(match: Any) -> str:
    value = _get(match, "outcome", _get(match, "result", _get(match, "ftr")))
    aliases = {"H": "1", "D": "X", "A": "2", "1": "1", "X": "X", "2": "2"}
    try:
        return aliases[str(value).upper()]
    except KeyError as exc:
        raise BaselineError(f"Unsupported 1X2 outcome: {value!r}") from exc


def _league(match: Any) -> str:
    league = _get(match, "league", _get(_get(match, "features", {}), "league"))
    if league is None:
        raise BaselineError("Every match needs a league for league-prior baseline.")
    return str(league)


class EqualProbabilityBaseline:
    name = "equal_probability"

    def fit(self, train_matches: Sequence[Any]):
        self.fitted = True
        return self

    def predict_proba(self, matches: Sequence[Any], as_of: datetime | str):
        _utc(as_of)
        return [(1/3, 1/3, 1/3) for _ in matches]


class LeaguePriorBaseline:
    """League-specific outcome frequencies estimated only from fit() data."""

    name = "league_prior"

    def __init__(self, alpha: float = 0.0):
        if not isfinite(alpha) or alpha < 0:
            raise BaselineError("alpha must be finite and non-negative.")
        self.alpha = float(alpha)
        self.priors: dict[str, tuple[float, float, float]] = {}

    def fit(self, train_matches: Sequence[Any]):
        counts: dict[str, list[float]] = {}
        for match in train_matches:
            bucket = counts.setdefault(_league(match), [self.alpha]*3)
            bucket[OUTCOME_ORDER.index(_outcome(match))] += 1.0
        self.priors = {
            league: tuple(value/sum(values) for value in values)
            for league, values in counts.items()
        }
        return self

    def predict_proba(self, matches: Sequence[Any], as_of: datetime | str):
        _utc(as_of)
        result = []
        for match in matches:
            league = _league(match)
            if league not in self.priors:
                raise BaselineError(f"No training prior for unseen league {league!r}.")
            result.append(self.priors[league])
        return result


class MarketBaseline:
    """Market baseline with explicit per-fixture availability and provenance."""

    def __init__(self, method: str = "proportional", *, allow_kickoff_proxy: bool = True):
        if method not in MARKET_METHODS:
            raise BaselineError(f"Unknown margin-removal method: {method}")
        self.method = method
        self.allow_kickoff_proxy = allow_kickoff_proxy
        self.name = f"market_{method}"

    def fit(self, train_matches: Sequence[Any]):
        return self

    def predict_one(self, match: Any, as_of: datetime | str) -> dict[str, Any]:
        snapshots = _get(match, "market_snapshots", _get(match, "odds_snapshots", ())) or ()
        selected = select_market_snapshot(
            snapshots, as_of=as_of, allow_kickoff_proxy=self.allow_kickoff_proxy
        )
        if selected is None:
            return {"status": "unavailable", "probabilities": None,
                    "reason": "no eligible timestamped market snapshot"}
        snap = selected.snapshot
        odds = _get(snap, "odds_1x2", _get(snap, "odds"))
        if odds is None:
            odds = (_get(snap, "home_odds"), _get(snap, "draw_odds"), _get(snap, "away_odds"))
        return {
            "status": "available",
            "probabilities": market_probabilities(odds, self.method),
            "bookmaker": selected.bookmaker,
            "market_type": selected.market_type,
            "captured_at_basis": selected.captured_at_basis,
            "timestamp_used": selected.timestamp_used.isoformat(),
            "is_proxy": selected.is_proxy,
            "warning": selected.warning,
            "method": self.method,
        }

    def predict_available(self, matches: Sequence[Any], as_of: datetime | str):
        return [self.predict_one(match, as_of) for match in matches]

    def predict_proba(self, matches: Sequence[Any], as_of: datetime | str):
        rows = self.predict_available(matches, as_of)
        missing = sum(row["status"] != "available" for row in rows)
        if missing:
            raise BaselineError(
                f"Market baseline unavailable for {missing} fixture(s); "
                "use predict_available() and compare models on common fixture IDs."
            )
        return [row["probabilities"] for row in rows]


def common_fixture_ids(prediction_sets: Mapping[str, Mapping[str, Any]]) -> tuple[str, ...]:
    """Intersection of fixture IDs with available predictions across model sets."""
    if not prediction_sets:
        return ()
    return tuple(sorted(set.intersection(*(set(rows) for rows in prediction_sets.values()))))


def evaluate_baseline_sanity(
    candidate_scores: Mapping[str, float], equal_probability_rps: float, *, tolerance: float = 0.0
) -> dict[str, dict[str, Any]]:
    """A worse score is a diagnostic warning, not a hard failure."""
    if not isfinite(equal_probability_rps) or equal_probability_rps < 0:
        raise BaselineError("equal_probability_rps must be finite and non-negative.")
    result = {}
    for name, score in candidate_scores.items():
        if not isfinite(score) or score < 0:
            raise BaselineError(f"Invalid RPS for {name!r}.")
        result[name] = {
            "rps": float(score),
            "equal_probability_rps": float(equal_probability_rps),
            "delta_rps": float(score - equal_probability_rps),
            "warning": (
                "Baseline is worse than equal probability; investigate data and setup."
                if score > equal_probability_rps + tolerance else None
            ),
        }
    return result
