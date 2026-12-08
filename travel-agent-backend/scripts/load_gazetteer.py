"""Load a gazetteer CSV into the gazetteer table (Backend Guide section 11, step 5).

    python -m scripts.load_gazetteer data/gazetteer_pune_seed.csv

CSV columns: city, name_en, name_hi, name_mr, aliases (separated by |), kind, lat, lon.
Lines starting with # are comments (the seed file uses them to say it is seed data).
Safe to re-run: rows are matched on (city, lower(name_en)) and updated, others inserted, all in
one transaction. Bad rows are reported with their line number and skipped; nothing is deleted.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.data import db  # noqa: E402
from app.data.gazetteer import CSV_COLUMNS, parse_row, upsert  # noqa: E402
from app.data.models import GazetteerEntry  # noqa: E402
from app.utils.geo import city_for_point  # noqa: E402


def read_csv(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """(records, problems). Comment lines are skipped; line numbers refer to the file."""
    records: list[dict[str, Any]] = []
    problems: list[str] = []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        numbered = [(n, line) for n, line in enumerate(fh, start=1) if not line.startswith("#")]
    reader = csv.DictReader(line for _, line in numbered)
    missing = [c for c in CSV_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise SystemExit(f"{path}: missing columns {', '.join(missing)}")
    for (line_no, _), row in zip(numbered[1:], reader, strict=False):
        try:
            record = parse_row(row)
        except ValueError as exc:
            problems.append(f"line {line_no}: {exc}")
            continue
        if city_for_point(record["lat"], record["lon"]) != record["city"]:
            problems.append(f"line {line_no}: {record['name_en']} is outside {record['city']}")
            continue
        records.append(record)
    return records, problems


async def load(path: Path) -> int:
    records, problems = read_csv(path)
    for problem in problems:
        print(f"  skipped {problem}")
    engine = db.make_engine(get_settings().database_url, pooled=False)
    try:
        async with db.make_sessionmaker(engine)() as session, session.begin():
            inserted, updated = await upsert(session, records)
            cities = sorted({r["city"] for r in records})
            counts = {
                c: await session.scalar(select(func.count()).where(GazetteerEntry.city == c))
                for c in cities
            }
    finally:
        await engine.dispose()
    print(
        f"{path.name}: {len(records)} rows read, {inserted} inserted, {updated} updated, "
        f"{len(problems)} skipped"
    )
    for city, n in counts.items():
        print(f"database: gazetteer {city} {n}")
    return 1 if problems and not records else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load a gazetteer CSV.")
    parser.add_argument("csv_path", type=Path)
    args = parser.parse_args(argv)
    return asyncio.run(load(args.csv_path))


if __name__ == "__main__":
    raise SystemExit(main())
