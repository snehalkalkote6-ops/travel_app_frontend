"""Export crowd feedback and anonymised route choices for the ML person (Backend Guide 10.5).

    python scripts/export_feedback.py                       yesterday (IST), into EXPORT_DIR
    python scripts/export_feedback.py --date 2026-11-23     one day
    python scripts/export_feedback.py --days 7              the last 7 complete days
    python scripts/export_feedback.py --out D:/exports      another folder

Writes crowd_feedback_YYYY-MM-DD.csv and route_choices_YYYY-MM-DD.csv (never a user id; the
columns and the privacy guards are in app/data/feedback_export.py). The worker runs the same
export every night at 00:30 IST (app/worker.py, job export_feedback). Docker:
    docker compose exec api python scripts/export_feedback.py --days 7

Then copy the files to the ML person's Drive (rclone, see docs/ML_HANDOVER.md section 7):
    rclone copy exports/feedback gdrive:TravelAI/01_data/raw/crowd_feedback \
        --include "crowd_feedback_*.csv" --ignore-existing
    rclone copy exports/feedback gdrive:TravelAI/01_data/raw/app_usage \
        --include "route_choices_*.csv" --ignore-existing
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.data import db  # noqa: E402
from app.data.feedback_export import ExportResult, export_day, yesterday  # noqa: E402


def days_to_export(day: date | None, days: int, now: datetime) -> list[date]:
    """--date wins; otherwise the last `days` complete IST days, oldest first."""
    if day is not None:
        return [day]
    last = yesterday(now)
    return [last - timedelta(days=n) for n in range(days - 1, -1, -1)]


async def run(out_dir: Path, wanted: list[date]) -> list[ExportResult]:
    settings = get_settings()
    engine = db.make_engine(settings.database_url, pooled=False)
    try:
        sessions = db.make_sessionmaker(engine)
        results = []
        async with sessions() as session:
            for day in wanted:
                results.append(await export_day(session, day, out_dir))
        return results
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--date", type=date.fromisoformat, help="one IST day, YYYY-MM-DD")
    parser.add_argument("--days", type=int, default=1, help="last N complete days (default 1)")
    parser.add_argument("--out", type=Path, help="output folder (default EXPORT_DIR)")
    args = parser.parse_args(argv)
    if args.days < 1:
        parser.error("--days must be at least 1")

    out_dir = args.out or Path(get_settings().export_dir)
    wanted = days_to_export(args.date, args.days, datetime.now(UTC))
    for r in asyncio.run(run(out_dir, wanted)):
        print(f"{r.day}  crowd_feedback {r.crowd_rows:5d} row(s)  -> {r.crowd_path}")
        print(f"{r.day}  route_choices  {r.choice_rows:5d} row(s)  -> {r.choices_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
