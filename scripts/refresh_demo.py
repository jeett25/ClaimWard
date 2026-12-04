"""Put the demonstration back to a clean state, now.

The application does this on its own every 24 hours. This is the same thing on
demand, for the five minutes before you present to somebody.

    python -m scripts.refresh_demo

It keeps the accounts and the restaurants and restores the menus; it deletes
every order, complaint, conversation, evidence photograph, refund and trust
event, and puts the admin settings back to their defaults.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.database.session import SessionLocal
from backend.services import demo_refresh


def main() -> None:
    if "--yes" not in sys.argv:
        answer = input(
            "This deletes every order, complaint and evidence photo, and "
            "resets all trust scores. Type 'refresh' to continue: "
        )
        if answer.strip().lower() != "refresh":
            print("Aborted.")
            sys.exit(1)

    db = SessionLocal()
    try:
        summary = demo_refresh.refresh_demo_data(db)
    finally:
        db.close()

    print("Demo refreshed.")
    for key, value in summary.items():
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
