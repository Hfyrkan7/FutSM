"""Apply the Phase 9b SQLAlchemy schema-model changes safely.

This edits src/db_manager.py only. It does not connect to or modify any database.
Run from the repository root:
    python patch_phase9b_schema.py
"""
from __future__ import annotations

import ast
from pathlib import Path

TARGET = Path("src/db_manager.py")


def replace_once(source: str, old: str, new: str, label: str) -> str:
    count = source.count(old)
    if count != 1:
        raise RuntimeError(
            f"{label}: expected exactly one match, found {count}; "
            "file left unchanged."
        )
    return source.replace(old, new, 1)


def main() -> None:
    if not TARGET.is_file():
        raise SystemExit(f"Target not found: {TARGET}")

    original = TARGET.read_text(encoding="utf-8")
    updated = original

    updated = replace_once(
        updated,
        "from datetime import datetime\n",
        "from datetime import date, datetime\n",
        "datetime import",
    )
    updated = replace_once(
        updated,
        "from sqlalchemy import (\n    CheckConstraint,\n    DateTime,\n",
        "from sqlalchemy import (\n    Boolean,\n    CheckConstraint,\n    Date,\n    DateTime,\n",
        "SQLAlchemy imports",
    )

    updated = replace_once(
        updated,
        """    kickoff_utc: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
""",
        """    kickoff_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    kickoff_time_raw: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )

    kickoff_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    kickoff_time_known: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )

    kickoff_tz_basis: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
""",
        "Fixture kickoff fields",
    )
    updated = replace_once(
        updated,
        """        Index("ix_fixtures_kickoff", "kickoff_utc"),
        Index("ix_fixtures_league_season", "league", "season"),
""",
        """        CheckConstraint(
            "kickoff_tz_basis IN ('verified', 'unknown', 'not_applicable')",
            name="ck_fixtures_kickoff_tz_basis",
        ),
        Index("ix_fixtures_kickoff", "kickoff_utc"),
        Index("ix_fixtures_kickoff_date", "kickoff_date"),
        Index("ix_fixtures_league_season", "league", "season"),
""",
        "Fixture constraints and indexes",
    )

    updated = replace_once(
        updated,
        """    collected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
""",
        """    collected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    quality_flags_json: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
""",
        "FixtureStats quality flags",
    )

    updated = replace_once(
        updated,
        """    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str | None] = mapped_column(String(150))
""",
        """    captured_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    captured_at_basis: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )
    source: Mapped[str | None] = mapped_column(String(150))
""",
        "OddsSnapshot capture fields",
    )
    updated = replace_once(
        updated,
        """    __table_args__ = (
        Index("ix_odds_fixture_captured", "fixture_id", "captured_at"),
        Index("ix_odds_market_selection", "market", "selection"),
    )
""",
        """    __table_args__ = (
        CheckConstraint(
            "captured_at_basis IN ('recorded', 'kickoff_proxy', 'unknown')",
            name="ck_odds_snapshots_captured_at_basis",
        ),
        CheckConstraint(
            "(captured_at_basis = 'unknown' AND captured_at IS NULL) OR "
            "(captured_at_basis IN ('recorded', 'kickoff_proxy') "
            "AND captured_at IS NOT NULL)",
            name="ck_odds_snapshots_capture_basis_consistency",
        ),
        Index("ix_odds_fixture_captured", "fixture_id", "captured_at"),
        Index("ix_odds_market_selection", "market", "selection"),
    )
""",
        "OddsSnapshot constraints and indexes",
    )

    ast.parse(updated, filename=str(TARGET))
    if updated == original:
        raise SystemExit("No changes generated; source file left unchanged.")

    TARGET.write_text(updated, encoding="utf-8", newline="")
    print(f"Updated: {TARGET}")
    print("Python syntax validation: passed")
    print("Database files modified: none")


if __name__ == "__main__":
    main()
