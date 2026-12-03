#!/usr/bin/env python3
"""Apply periodic trust-score recovery.

    python scripts/apply_score_refresh.py --dry-run     # show, change nothing
    python scripts/apply_score_refresh.py               # apply

Run by the hosting platform's scheduler (Phase 5), not by the application.

**Why a script and not a scheduler inside the app.** An in-process scheduler
such as APScheduler fires once *per worker*, so a two-worker deployment would
refresh every subject twice and a four-worker one four times -- each writing its
own ledger row. A single scheduled invocation of this script cannot do that.

The alternative considered and rejected was computing the refresh lazily when a
score is next read. That writes ledger rows during a GET, which is surprising,
hard to reason about under concurrency, and means a score changes as a
side effect of someone looking at it.

Safe to run more often than the interval: `apply_refresh` reads each subject's
last refresh from the ledger and skips anything inside the window, so an
at-least-once scheduler that fires twice does nothing the second time.
"""
import argparse
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.database.session import SessionLocal
from backend.services import score_refresh_service, settings_service


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Move trust scores one step toward 100, per the admin settings.",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Report what would change and roll back without writing.",
    )
    parser.add_argument(
        "--verbose", action="store_true",
        help="List every subject that moved.",
    )
    args = parser.parse_args()

    db = SessionLocal()
    try:
        interval = settings_service.get_int(
            db, settings_service.SCORE_REFRESH_INTERVAL_DAYS, 90
        )
        step = settings_service.get_float(
            db, settings_service.SCORE_REFRESH_RECOVERY_POINTS, 15.0
        )
        print(f"Interval: {interval} days · recovery: +{step} toward 100")
        if args.dry_run:
            print("DRY RUN — nothing will be written.\n")

        outcome = score_refresh_service.apply_refresh(db, dry_run=args.dry_run)

        print(f"Subjects considered : {outcome.considered}")
        print(f"  refreshed         : {outcome.refreshed}")
        print(f"  already at 100    : {outcome.skipped_at_max}")
        print(f"  inside interval   : {outcome.skipped_too_soon}")
        print(f"  open case         : {outcome.skipped_open_case}")
        print(f"  no clean order yet: {outcome.skipped_unearned}")

        if args.verbose and outcome.details:
            print("\nMoved:")
            for row in outcome.details:
                print(
                    f"  {row['subject_type']:<17} {row['subject_id'][:8]}  "
                    f"{row['score_before']:>6} -> {row['score_after']:<6} "
                    f"({row['delta']:+})"
                )

        if outcome.refreshed == 0:
            print("\nNothing to do.")
        elif args.dry_run:
            print(f"\nWould refresh {outcome.refreshed}. Re-run without --dry-run to apply.")
        else:
            print(f"\nRefreshed {outcome.refreshed}.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
