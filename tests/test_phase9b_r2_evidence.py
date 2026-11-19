"""Prevent a syntactically valid IANA name being treated as independent proof."""
import json
from pathlib import Path

from scripts.validate_phase9b_timezone_evidence import (
    DEFAULT_REGISTRY, REQUIRED_LEAGUES, validate_registry,
)


def test_evidence_template_has_no_invented_verification():
    document = json.loads(DEFAULT_REGISTRY.read_text(encoding="utf-8"))
    errors, warnings = validate_registry(document)
    assert errors == []
    assert len(warnings) == len(REQUIRED_LEAGUES)
    assert all(document["leagues"][code]["status"] == "unverified" for code in REQUIRED_LEAGUES)


def test_iana_name_alone_is_not_verified_evidence():
    document = json.loads(DEFAULT_REGISTRY.read_text(encoding="utf-8"))
    document["leagues"]["E0"] = {
        "status": "verified", "timezone_name": "Europe/London", "evidence": [],
    }
    errors, _ = validate_registry(document)
    assert any("at least 3" in item for item in errors)


def test_invalid_timezone_status_is_rejected():
    document = json.loads(DEFAULT_REGISTRY.read_text(encoding="utf-8"))
    document["leagues"]["F1"]["status"] = "guessed"
    errors, _ = validate_registry(document)
    assert any("invalid status" in item for item in errors)
