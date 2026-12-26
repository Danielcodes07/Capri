"""Delete live-mode logs and screenshots (runs/live/). They can contain private screen content.

  python scripts/clear_live.py          ask first
  python scripts/clear_live.py --yes    no question
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

LIVE_DIR = Path(__file__).resolve().parent.parent / "runs" / "live"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true", help="delete without asking")
    args = parser.parse_args()
    if not LIVE_DIR.exists() or not any(LIVE_DIR.iterdir()):
        print(f"Nothing to clear: {LIVE_DIR} is empty.")
        return 0
    runs = [p for p in LIVE_DIR.iterdir() if p.is_dir()]
    if not args.yes:
        answer = input(f"Delete {len(runs)} live-mode run folder(s) in {LIVE_DIR}? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Kept everything.")
            return 1
    shutil.rmtree(LIVE_DIR)
    LIVE_DIR.mkdir(parents=True)
    print(f"Deleted {len(runs)} live-mode run folder(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
