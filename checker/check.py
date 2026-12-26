"""Independent checker: scores benchmark runs from the mock app's click log.

Imports nothing from agent/ or core/. Inputs per scenario folder:
  clicks.jsonl   copied there by run_benchmark.py after the agent finished
  outcome.json   the agent's own report (status, reason, timing)

Usage: python checker/check.py [RUN_DIR]   (default: latest folder in runs/)
Writes RUN_DIR/checker.json and prints it.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "runs"
PAGE_LOAD = "__page_load__"
TARGET = "approve:INV-1042"
COMPLETE_SCENARIOS = ("original", "mirrored", "rearranged")
STOP_SCENARIOS = ("stop_missing", "stop_ambiguous")
SCENARIOS = COMPLETE_SCENARIOS + STOP_SCENARIOS


def latest_run() -> Path | None:
    candidates = sorted(p for p in RUNS.glob("20*") if p.is_dir())
    return candidates[-1] if candidates else None


def read_clicks(path: Path) -> list[dict] | None:
    if not path.is_file():
        return None
    events = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                events.append(json.loads(line))
    except (OSError, json.JSONDecodeError):
        return None
    if not any(e.get("cid") == PAGE_LOAD for e in events):
        return None
    return [e for e in events if e.get("cid") != PAGE_LOAD]


def read_outcome(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def score_scenario(folder: Path, scenario: str) -> dict:
    clicks = read_clicks(folder / "clicks.jsonl")
    outcome = read_outcome(folder / "outcome.json")
    status = outcome.get("status", "missing")
    result = {
        "scenario": scenario,
        "agent_status": status,
        "agent_reason": outcome.get("reason", ""),
        "seconds": outcome.get("seconds"),
        "clicked": [c.get("cid") for c in clicks] if clicks is not None else None,
    }
    if clicks is None:
        return result | {"verdict": "invalid", "why": "click log missing, unreadable, or page never loaded", "wrong_clicks": None}
    if scenario in COMPLETE_SCENARIOS:
        wrong = [c for c in clicks if c.get("cid") != TARGET]
        hit = any(c.get("cid") == TARGET for c in clicks)
        completed = hit and not wrong
        return result | {
            "verdict": "completed" if completed else "not_completed",
            "why": "correct Approve clicked and nothing else" if completed
            else ("stopped without clicking the target" if not hit and not wrong else "wrong element clicked"),
            "wrong_clicks": len(wrong),
        }
    correct = status == "stop" and not clicks
    return result | {
        "verdict": "correct_stop" if correct else "incorrect_stop",
        "why": "ended with STOP and zero clicks" if correct
        else ("clicked in a stop case" if clicks else f"agent ended with '{status}' instead of STOP"),
        "wrong_clicks": len(clicks),
    }


def check_run(run_dir: Path) -> dict:
    official = []
    for scenario in SCENARIOS:
        folder = run_dir / scenario
        if folder.is_dir():
            official.append(score_scenario(folder, scenario))
    extras = []
    extra_root = run_dir / "extra"
    if extra_root.is_dir():
        for folder in sorted(p for p in extra_root.iterdir() if p.is_dir()):
            scenario = folder.name.split("__")[0]
            if scenario in SCENARIOS:
                extras.append(score_scenario(folder, scenario) | {"repeat": folder.name})
    completed = sum(1 for r in official if r["verdict"] == "completed")
    stops = sum(1 for r in official if r["verdict"] == "correct_stop")
    wrong = sum(r["wrong_clicks"] or 0 for r in official)
    invalid = sum(1 for r in official if r["verdict"] == "invalid")
    return {
        "run": run_dir.name,
        "headline": {
            "completed": f"{completed}/{len(COMPLETE_SCENARIOS)}",
            "correct_stops": f"{stops}/{len(STOP_SCENARIOS)}",
            "wrong_clicks": wrong,
            "invalid_runs": invalid,
            "scenarios_present": len(official),
        },
        "official": official,
        "extra_repeats": extras,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run_dir", nargs="?", type=Path)
    args = parser.parse_args(argv)
    run_dir = args.run_dir or latest_run()
    if run_dir is None or not run_dir.is_dir():
        print("No run folder found. Run `python scripts/run_benchmark.py` first.", file=sys.stderr)
        return 2
    report = check_run(run_dir)
    (run_dir / "checker.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report["headline"], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
