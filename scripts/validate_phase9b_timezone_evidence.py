"""Read-only, offline evidence-registry shape and UTC/local consistency validator.

It validates documented claims; it cannot verify that external URLs are authentic.
Return 2 when --require-verified is supplied but evidence is incomplete.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY = ROOT / "docs" / "phase9b_timezone_evidence.json"
REQUIRED_LEAGUES = ("T1", "E0", "D1", "SP1", "I1", "F1")


def validate_registry(document: dict) -> tuple[list[str], list[str]]:
    """Return (invalid-claim errors, unverified warnings), with no writes."""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(document, dict) or document.get("schema_version") != "1.0":
        return ["Invalid registry schema_version"], []
    leagues = document.get("leagues")
    if not isinstance(leagues, dict):
        return ["leagues must be a mapping"], []
    for code in REQUIRED_LEAGUES:
        row = leagues.get(code)
        if not isinstance(row, dict):
            errors.append(f"{code}: missing league record")
            continue
        status = row.get("status")
        if status not in ("unverified", "verified"):
            errors.append(f"{code}: invalid status")
            continue
        evidence = row.get("evidence", [])
        if not isinstance(evidence, list):
            errors.append(f"{code}: evidence must be a list")
            continue
        if status == "unverified":
            warnings.append(f"{code}: timezone evidence pending")
            continue
        zone_name = row.get("timezone_name")
        try:
            zone = ZoneInfo(zone_name)
        except (TypeError, ValueError, ZoneInfoNotFoundError):
            errors.append(f"{code}: invalid IANA timezone")
            continue
        if len(evidence) < 3:
            errors.append(f"{code}: at least 3 independent match references required")
            continue
        ids, seasons, domains, offsets = set(), set(), set(), set()
        for index, item in enumerate(evidence, start=1):
            if not isinstance(item, dict):
                errors.append(f"{code}: evidence {index} must be a mapping")
                continue
            try:
                match_id = str(item["fixture_ref"]).strip()
                season = str(item["season"]).strip()
                url = str(item["source_url"])
                parsed = urlparse(url)
                if not match_id or not season or parsed.scheme != "https" or not parsed.netloc:
                    raise ValueError("missing reference or source")
                local_day = date.fromisoformat(item["kickoff_date_local"])
                local_clock = datetime.strptime(item["kickoff_time_local"], "%H:%M").time()
                utc = datetime.fromisoformat(item["kickoff_utc"].replace("Z", "+00:00"))
                if utc.tzinfo is None:
                    raise ValueError("UTC needs an offset")
                local = utc.astimezone(zone)
                if local.date() != local_day or local.time().replace(tzinfo=None) != local_clock:
                    raise ValueError("local date/time mismatch")
                ids.add(match_id)
                seasons.add(season)
                domains.add(parsed.netloc.lower())
                offsets.add(local.utcoffset())
            except (KeyError, TypeError, ValueError) as exc:
                errors.append(f"{code}: evidence {index} invalid: {exc}")
        if len(ids) < 3 or len(seasons) < 2 or len(domains) < 2:
            errors.append(f"{code}: need >=3 unique fixtures, >=2 seasons, >=2 independent source domains")
        # If the zone changes offset in the reference year, evidence must
        # cover both offset regimes (winter/summer). No invented DST requirement
        # for fixed-offset zones.
        if evidence:
            try:
                year = date.fromisoformat(evidence[0]["kickoff_date_local"]).year
                jan = datetime(year, 1, 15, tzinfo=zone).utcoffset()
                jul = datetime(year, 7, 15, tzinfo=zone).utcoffset()
                if jan != jul and not {jan, jul}.issubset(offsets):
                    errors.append(f"{code}: evidence must span winter/summer timezone offsets")
            except (KeyError, TypeError, ValueError):
                pass
    return errors, warnings


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--require-verified", action="store_true")
    args = parser.parse_args(argv)
    try:
        document = json.loads(args.registry.read_text(encoding="utf-8"))
        errors, warnings = validate_registry(document)
    except (OSError, ValueError) as exc:
        print(f"Registry could not be read: {exc}")
        return 2
    for item in errors:
        print(f"ERROR {item}")
    for item in warnings:
        print(f"PENDING {item}")
    if errors or (args.require_verified and warnings):
        print("Timezone evidence gate: NOT APPROVED")
        return 2
    print("Timezone evidence document shape: valid; source proof still requires independent review.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
