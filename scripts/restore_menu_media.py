#!/usr/bin/env python3
"""Put the menu photographs back into storage, whatever the database says.

Why this exists, and why it is separate from seed_data.py:

`seed()` copies menu photographs into STORAGE_DIR, but it returns early the
moment it finds `admin@foodguard.local` -- correctly, because re-seeding a
populated database would duplicate everything. `demo_refresh` has the mirror
problem: it restores every menu row and writes `image_url` pointing at
`/api/storage/menu/<file>`, but it never copies the file.

On a host where the database and the filesystem have the same lifetime that
is harmless: if the rows survived, so did the images. It stops being harmless
the moment those lifetimes differ, which is exactly the hosted arrangement --
Postgres is managed and persistent, while the container filesystem is wiped on
every restart. The second boot then has menu rows whose images 404, with
nothing in the logs to say why: seeding "succeeded" by skipping.

So this runs on every start, independently of any database state. It is a
file-level mirror, deliberately dumber than the seed: it copies anything in
the demonstration set that is not already in storage and leaves the rest
alone. Copying a few files that no menu row references is far cheaper than
reasoning about which ones are needed and getting it wrong.

    python scripts/restore_menu_media.py
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.core.config import settings  # noqa: E402

SOURCE_DIR = ROOT_DIR / "data" / "mega-project-display-data"
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def restore() -> int:
    """Copy any missing demonstration image into the menu storage directory."""
    if not SOURCE_DIR.is_dir():
        # Not fatal. A deployment built without the demonstration set is a
        # valid thing to want; it simply has no menu photographs to restore.
        print(f"[restore_menu_media] no source directory at {SOURCE_DIR}; nothing to do")
        return 0

    destination = Path(settings.MENU_IMAGES_DIR)
    destination.mkdir(parents=True, exist_ok=True)

    copied = 0
    for source in sorted(SOURCE_DIR.iterdir()):
        if not source.is_file() or source.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        target = destination / source.name
        if target.exists():
            continue
        # copy2 keeps mtime, so a later integrity check can tell a restored
        # file from one a user uploaded.
        shutil.copy2(source, target)
        copied += 1

    present = sum(1 for p in destination.iterdir() if p.is_file())
    print(f"[restore_menu_media] copied {copied} file(s); {present} now in {destination}")
    return copied


if __name__ == "__main__":
    restore()
