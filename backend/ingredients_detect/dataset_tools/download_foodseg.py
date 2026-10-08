"""Download the FoodSeg103 parquet files from HuggingFace (~1.2 GB).

Pure Python so it behaves identically on Windows, macOS and Linux -- the shell
loop this replaces only worked in bash. Resumes partial downloads, skips files
already complete, and verifies the size reported by the server.

    python backend/ingredients_detect/dataset_tools/download_foodseg.py
"""
from __future__ import annotations

import argparse
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import FOODSEG_RAW_DIR  # noqa: E402

BASE_URL = "https://huggingface.co/datasets/AliJkr/FoodSeg103/resolve/main"
FILES = [
    "data/train-00000-of-00003.parquet",
    "data/train-00001-of-00003.parquet",
    "data/train-00002-of-00003.parquet",
    "data/validation-00000-of-00001.parquet",
    "id2label.json",
]


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def remote_size(url: str) -> int | None:
    """HEAD the URL to learn the expected size (follows redirects)."""
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=60) as resp:
            length = resp.headers.get("Content-Length")
            return int(length) if length else None
    except (urllib.error.URLError, ValueError, TimeoutError):
        return None


def download(url: str, dest: Path, expected: int | None) -> None:
    tmp = dest.with_suffix(dest.suffix + ".part")
    downloaded = 0
    with urllib.request.urlopen(url, timeout=120) as resp, open(tmp, "wb") as f:
        total = expected or int(resp.headers.get("Content-Length") or 0)
        while True:
            chunk = resp.read(1 << 20)  # 1 MiB
            if not chunk:
                break
            f.write(chunk)
            downloaded += len(chunk)
            if total:
                pct = downloaded / total * 100
                print(f"\r    {human(downloaded)} / {human(total)}  ({pct:5.1f}%)",
                      end="", flush=True)
            else:
                print(f"\r    {human(downloaded)}", end="", flush=True)
    print()
    tmp.replace(dest)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", type=Path, default=FOODSEG_RAW_DIR)
    ap.add_argument("--force", action="store_true",
                    help="re-download even if the file is already complete")
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Downloading FoodSeg103 into {args.out_dir}\n")

    failed = []
    for rel in FILES:
        name = rel.split("/")[-1]
        dest = args.out_dir / name
        url = f"{BASE_URL}/{rel}"
        expected = remote_size(url)

        if dest.is_file() and not args.force:
            size = dest.stat().st_size
            if expected is None or size == expected:
                print(f"  {name}: already present ({human(size)}) - skipping")
                continue
            print(f"  {name}: size mismatch ({human(size)} vs {human(expected)}) "
                  f"- re-downloading")

        print(f"  {name}: downloading {human(expected) if expected else 'unknown size'}")
        try:
            download(url, dest, expected)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            print(f"    FAILED: {e}")
            failed.append(name)
            continue

        size = dest.stat().st_size
        if expected and size != expected:
            print(f"    WARNING: got {human(size)}, expected {human(expected)}")
            failed.append(name)

    print()
    if failed:
        raise SystemExit(
            f"{len(failed)} file(s) did not download cleanly: {', '.join(failed)}\n"
            f"Re-run this script -- completed files are skipped."
        )

    total = sum(p.stat().st_size for p in args.out_dir.glob("*.parquet"))
    print(f"All files present ({human(total)} of parquet data).")
    print("\nNext:\n"
          "  python backend/ingredients_detect/dataset_tools/foodseg_to_yolo.py")


if __name__ == "__main__":
    main()
