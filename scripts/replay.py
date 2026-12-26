"""Replay saved benchmark screenshots through VisionPsy2 and the planner, with no clicking.

  python scripts/replay.py --dry-run                 latest run folder, all scenarios
  python scripts/replay.py --dry-run RUN_DIR --scenario stop_ambiguous

The screen is replaced by the run's saved screenshots: step 1 until the agent
"acts", then step 2. Clicks go to a recorder that never touches the mouse, so
reviewers can check the decisions without granting any OS permissions.
Results go to runs/_replay/<timestamp>/ and are compared with the original run.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from agent.runner import Models, run_goal  # noqa: E402
from core.actions import DryRunExecutor  # noqa: E402
from core.errors import CapriError  # noqa: E402
from core.logging_utils import setup_app_logging  # noqa: E402
from core.screen import Capture, Monitor  # noqa: E402

SCENARIOS = ("original", "mirrored", "rearranged", "stop_missing", "stop_ambiguous")


class SavedScreens:
    def __init__(self, folder: Path):
        self.frames = [Image.open(p).convert("RGB") for p in sorted(folder.glob("step_*_raw.png"))]
        self.monitor = Monitor(0, 0, *self.frames[0].size) if self.frames else Monitor(0, 0, 1, 1)
        self.index = 0

    def capture(self) -> Capture:
        frame = self.frames[min(self.index, len(self.frames) - 1)]
        return Capture(image=frame, monitor=self.monitor)

    def advance(self) -> None:
        self.index += 1


class AdvancingRecorder(DryRunExecutor):
    def __init__(self, screens: SavedScreens):
        super().__init__()
        self.screens = screens

    def perform(self, kind, capture, px, py, text=""):
        result = super().perform(kind, capture, px, py, text)
        self.screens.advance()
        return result


def latest_run() -> Path | None:
    runs = sorted(p for p in (ROOT / "runs").glob("20*") if p.is_dir())
    return runs[-1] if runs else None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run_dir", nargs="?", type=Path)
    parser.add_argument("--dry-run", action="store_true", required=True, help="required: never click")
    parser.add_argument("--scenario", choices=SCENARIOS)
    parser.add_argument("--gpu", action="store_true")
    args = parser.parse_args()
    setup_app_logging()
    run_dir = args.run_dir or latest_run()
    if run_dir is None:
        print("No run folder found under runs/.")
        return 2
    goal = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8")).get("goal") if (run_dir / "manifest.json").is_file() \
        else "Approve invoice INV-1042 for Northwind Traders"
    out = ROOT / "runs" / "_replay" / time.strftime("%Y%m%d-%H%M%S")
    models = Models(gpu=args.gpu, use_planner=True)
    try:
        models.start()
    except CapriError as error:
        print(f"Cannot start the model server: {error}")
        return 1
    rows = []
    try:
        for scenario in [args.scenario] if args.scenario else SCENARIOS:
            source = run_dir / scenario
            screens = SavedScreens(source)
            if not screens.frames:
                print(f"  {scenario}: no saved screenshots in {source}")
                continue
            recorder = AdvancingRecorder(screens)
            outcome = run_goal(goal, out / scenario, models, recorder, capture_screen=screens.capture)
            original = json.loads((source / "outcome.json").read_text(encoding="utf-8")) if (source / "outcome.json").is_file() else {}
            would_click = [f"{a['kind']} at {a['px']},{a['py']}" for a in recorder.performed]
            same = original.get("status") == outcome.get("status")
            rows.append((scenario, original.get("status"), outcome.get("status"), would_click, same))
            print(f"  {scenario}: original={original.get('status')} replay={outcome.get('status')} "
                  f"would_click={would_click or 'nothing'} {'(same)' if same else '(DIFFERENT)'}")
    finally:
        models.stop()
    print(f"\nReplay logs: {out.relative_to(ROOT)}  (no mouse or keyboard events were sent)")
    return 0 if all(r[4] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
