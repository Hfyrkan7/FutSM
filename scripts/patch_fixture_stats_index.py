"""Apply one guarded partial-unique-index edit to src/db_manager.py.

The target is written only after both exact-match guards and compile() succeed.
The original UTF-8 BOM (if present) and newline convention are preserved.
This script never opens or modifies a database.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "src" / "db_manager.py"

IMPORT_OLD = "    String,\n    Text,\n    UniqueConstraint,\n"
IMPORT_NEW = IMPORT_OLD + "    text,\n"

INDEX_OLD = (
    '        Index(\n'
    '            "ix_fixture_stats_fixture_provider_time",\n'
    '            "fixture_id", "provider", "collected_at",\n'
    '        ),\n'
)
INDEX_NEW = INDEX_OLD + (
    '        Index(\n'
    '            "uq_fixture_stats_untimestamped",\n'
    '            "fixture_id", "team_side", "stat_name", "provider", "period",\n'
    '            unique=True,\n'
    '            sqlite_where=text("collected_at IS NULL"),\n'
    '        ),\n'
)

INDEX_NAME = "uq_fixture_stats_untimestamped"


def main() -> int:
    if not TARGET.is_file():
        print(f"STOP: target file not found: {TARGET}")
        return 2

    raw = TARGET.read_bytes()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    try:
        original = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        print(f"STOP: target is not valid UTF-8; file unchanged: {exc}")
        return 2

    if "\r" in original.replace("\r\n", ""):
        print("STOP: unusual bare-CR line endings; file unchanged.")
        return 2

    newline = "\r\n" if "\r\n" in original else "\n"
    normalized = original.replace("\r\n", "\n")

    if normalized.count(IMPORT_OLD) != 1:
        print("STOP: SQLAlchemy import target did not match exactly once; file unchanged.")
        return 2
    if normalized.count(INDEX_OLD) != 1:
        print("STOP: FixtureStats index target did not match exactly once; file unchanged.")
        return 2
    if INDEX_NAME in normalized:
        print("STOP: partial unique index name already exists; file unchanged.")
        return 2

    updated = normalized.replace(IMPORT_OLD, IMPORT_NEW, 1)
    updated = updated.replace(INDEX_OLD, INDEX_NEW, 1)

    try:
        compile(updated, str(TARGET), "exec")
    except SyntaxError as exc:
        print(f"STOP: patched source did not compile; file unchanged: {exc}")
        return 2

    output = updated.replace("\n", newline).encode("utf-8")
    if has_bom:
        output = b"\xef\xbb\xbf" + output

    TARGET.write_bytes(output)
    print("PATCH APPLIED: FixtureStats partial unique index added.")
    print("Only src/db_manager.py was written; no database was opened.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
