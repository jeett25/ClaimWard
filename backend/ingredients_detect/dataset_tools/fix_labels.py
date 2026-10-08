"""Convert polygon labels to boxes and drop duplicates (ported from the Colab cell).

Same maths as the notebook, with the three things that version got wrong fixed:

  * it silently discarded any line whose coordinate count it didn't recognise --
    this one counts and reports them instead
  * it could write a file containing just a newline when every annotation was
    dropped, turning that image into a background sample without telling you --
    this one reports such files and leaves them genuinely empty
  * it overwrote labels in place with no way back -- this one backs up each
    split's labels folder first (disable with --no-backup)

Nothing is written unless something actually changes. Dry-run first:

    python backend/ingredients_detect/dataset_tools/fix_labels.py --dry-run
    python backend/ingredients_detect/dataset_tools/fix_labels.py
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import BASE_DATASET_DIR, SPLITS  # noqa: E402


def polygon_to_box(coords: list[float]) -> tuple[float, float, float, float]:
    """Axis-aligned bounding box of a polygon, in YOLO cx/cy/w/h form.

    Roboflow exports polygon points a little outside the image (x slightly
    above 1.0 or below 0.0), so the points are clipped to the image before the
    extent is taken -- otherwise the box sticks out past the edge and the
    dataset audit rejects it.
    """
    xs = [min(max(v, 0.0), 1.0) for v in coords[0::2]]
    ys = [min(max(v, 0.0), 1.0) for v in coords[1::2]]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(ys), max(ys)
    return (x_min + x_max) / 2, (y_min + y_max) / 2, x_max - x_min, y_max - y_min


def clamp_box(cx: float, cy: float, w: float, h: float):
    """Clip a YOLO box to the image, or return None if nothing is left.

    All four values can sit inside 0..1 while the box still extends past an
    edge (cx + w/2 > 1), so the corners are what gets clipped, not the values.
    """
    x1, x2 = max(0.0, cx - w / 2), min(1.0, cx + w / 2)
    y1, y2 = max(0.0, cy - h / 2), min(1.0, cy + h / 2)
    if x2 <= x1 or y2 <= y1:
        return None
    return (x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1


def convert_file(path: Path) -> tuple[list[str], dict]:
    """Return the rewritten lines plus what happened, without touching disk."""
    stats = {"boxes": 0, "polygons": 0, "dupes": 0, "dropped": 0,
             "degenerate": 0, "clamped": 0}
    seen: set[tuple] = set()
    out: list[str] = []

    for raw in path.read_text().splitlines():
        parts = raw.strip().split()
        if not parts:
            continue
        cls = parts[0]
        try:
            coords = [float(x) for x in parts[1:]]
        except ValueError:
            stats["dropped"] += 1
            continue

        if len(coords) == 4:
            raw_box = tuple(coords)
            stats["boxes"] += 1
        elif len(coords) >= 6 and len(coords) % 2 == 0:
            raw_box = polygon_to_box(coords)
            stats["polygons"] += 1
        else:
            # The notebook dropped these silently; count them so they're visible.
            stats["dropped"] += 1
            continue

        # Round to the output precision BEFORE clipping. Rounding afterwards
        # moves cx and w independently, so a box clipped exactly to an edge ends
        # up ~5e-5 outside it again -- which is what the audit then rejected.
        clamped = clamp_box(*(round(c, 6) for c in raw_box))
        if clamped is None:
            stats["degenerate"] += 1
            continue
        if any(abs(a - b) > 1e-9 for a, b in zip(clamped, raw_box)):
            stats["clamped"] += 1
        box = tuple(round(c, 6) for c in clamped)

        if box[2] <= 0 or box[3] <= 0:
            stats["degenerate"] += 1
            continue

        # Dedupe on a coarser key so near-identical duplicates still collapse.
        key = (cls, *(round(c, 4) for c in box))
        if key in seen:
            stats["dupes"] += 1
            continue
        seen.add(key)
        out.append(f"{cls} {box[0]:.6f} {box[1]:.6f} {box[2]:.6f} {box[3]:.6f}")

    return out, stats


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", type=Path, default=BASE_DATASET_DIR)
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would change without writing anything")
    ap.add_argument("--no-backup", action="store_true",
                    help="skip the labels.bak copy (not advised)")
    args = ap.parse_args()

    totals = {"files": 0, "changed": 0, "boxes": 0, "polygons": 0,
              "dupes": 0, "dropped": 0, "degenerate": 0, "clamped": 0, "emptied": 0}
    emptied_files: list[str] = []

    for split in SPLITS:
        lbl_dir = args.dataset / split / "labels"
        if not lbl_dir.is_dir():
            continue

        files = sorted(lbl_dir.glob("*.txt"))
        if not files:
            continue

        pending = []
        for path in files:
            new_lines, stats = convert_file(path)
            totals["files"] += 1
            for k in ("boxes", "polygons", "dupes", "dropped", "degenerate", "clamped"):
                totals[k] += stats[k]

            # Only rewrite when the content genuinely changes. Comparing strings
            # would flag every file, since reformatting turns 0.5 into 0.500000.
            had_content = any(l.strip() for l in path.read_text().splitlines())
            if (stats["polygons"] or stats["dupes"] or stats["dropped"]
                    or stats["degenerate"] or stats["clamped"]):
                pending.append((path, new_lines))
                if not new_lines and had_content:
                    totals["emptied"] += 1
                    emptied_files.append(str(path.relative_to(args.dataset)))

        if pending and not args.dry_run:
            if not args.no_backup:
                backup = lbl_dir.parent / "labels.bak"
                if not backup.exists():
                    shutil.copytree(lbl_dir, backup)
                    print(f"  backed up {split} labels -> {backup}")
            for path, new_lines in pending:
                path.write_text(("\n".join(new_lines) + "\n") if new_lines else "")

        totals["changed"] += len(pending)
        print(f"  {split:6s} {len(files):5d} files, {len(pending):5d} would change"
              if args.dry_run else
              f"  {split:6s} {len(files):5d} files, {len(pending):5d} rewritten")

    print("\n" + "=" * 52)
    print("DRY RUN - nothing written" if args.dry_run else "LABELS FIXED")
    print("=" * 52)
    print(f"files scanned:        {totals['files']}")
    print(f"files changed:        {totals['changed']}")
    print(f"box annotations:      {totals['boxes']}")
    print(f"polygons converted:   {totals['polygons']}")
    print(f"duplicates removed:   {totals['dupes']}")
    print(f"boxes clipped to edge:{totals['clamped']:>5}")
    print(f"zero-size dropped:    {totals['degenerate']}")
    print(f"unparseable dropped:  {totals['dropped']}")

    if totals["dropped"]:
        print("\nWARNING: some lines could not be parsed and were dropped. "
              "Check the source export before training.")
    if emptied_files:
        print(f"\nWARNING: {len(emptied_files)} file(s) ended up with no annotations; "
              f"those images become background samples:")
        for f in emptied_files[:10]:
            print(f"  {f}")

    if totals["changed"] == 0:
        print("\nNothing to do - labels are already clean boxes.")


if __name__ == "__main__":
    main()
