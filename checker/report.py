"""Build RESULTS.md from checker.json and the run folders. Independent of agent/ and core/.

Usage: python checker/report.py [RUN_DIR]   (default: latest folder in runs/)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checker.check import COMPLETE_SCENARIOS, ROOT, check_run, latest_run  # noqa: E402

RESULTS = ROOT / "RESULTS.md"
PURPOSE_NAMES = {
    "full_count": "Count (whole screenshot, independent second view)",
    "context_check": "Row check (does this row show the item?)",
    "verify": "Verify (zoomed crop of the chosen box)",
    "effect_check": "After the click (did it work?)",
}


def load_events(folder: Path) -> list[dict]:
    path = folder / "steps.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def image_link(folder: Path, name: str | None, missing: list[str], alt: str) -> str:
    if not name:
        return "_(image saving was off)_"
    path = folder / name
    if not path.is_file():
        missing.append(rel(path))
        return f"_(missing: {rel(path)})_"
    return f"![{alt}]({rel(path)})"


def describe_run(folder: Path, verdict: dict, missing: list[str]) -> list[str]:
    events = load_events(folder)
    if not events:
        missing.append(rel(folder / "steps.jsonl"))
        return [f"_No step log found in `{rel(folder)}`._", ""]
    lines: list[str] = []
    goal = next((e for e in events if e["event"] == "goal"), {})
    lines += [f"Goal: **{goal.get('goal', '?')}**. The planner split it into label `{goal.get('label')}` "
              f"and context `{goal.get('context')}` (planner: {goal.get('planner')}).", ""]
    steps = sorted({e.get("step") for e in events if e.get("step") is not None})
    for step in steps:
        here = [e for e in events if e.get("step") == step]
        look = next((e for e in here if e["event"] == "look"), {})
        marks = next((e for e in here if e["event"] == "marks"), None)
        lines.append(f"#### Step {step}")
        lines.append("")
        if marks is not None:
            lines.append(f"What VisionPsy2 was shown: the screenshot with {marks['count']} numbered boxes "
                         "proposed by OpenCV (geometry only).")
            lines.append("")
            lines.append(image_link(folder, f"step_{step:02d}_marked.png", missing, f"step {step} marked"))
        else:
            lines.append(image_link(folder, look.get("screenshot"), missing, f"step {step} screenshot"))
        lines.append("")
        visions = [e for e in here if e["event"] == "vision"]
        label_checks = [e for e in visions if e["purpose"].startswith("label_m") and ":strict" not in e["purpose"]]
        if label_checks:
            yes = [e["purpose"][7:] for e in label_checks if e.get("parsed") is True]
            lines.append(f"- **Label scan**: {len(label_checks)} zoomed crops, one per box, each asked "
                         f"\"{label_checks[0]['prompt']}\". VisionPsy2 said **yes** for boxes {yes or 'none'}, "
                         f"no for the rest ({sum(e['seconds'] for e in label_checks):.0f}s total).")
        decision = next((e for e in here if e["event"] == "decision"), None)
        row_checks = [e for e in visions if e["purpose"] == "context_check"]
        if decision is not None and row_checks:
            pairs = list(zip(decision.get("label_matches") or [], row_checks))
            answers = ", ".join(f"box {box}: `{e['raw_answer']}`" for box, e in pairs)
            lines.append(f"- **Row check** for each label match, a crop of its row asked \"{row_checks[0]['prompt']}\" → {answers}.")
        for event in visions:
            purpose = event["purpose"]
            if purpose.startswith("label_m") and ":strict" not in purpose:
                continue
            if decision is not None and purpose == "context_check" and event in row_checks[: len(decision.get("label_matches") or [])]:
                continue
            name = PURPOSE_NAMES.get(purpose.split(":")[0], purpose)
            lines.append(f"- **{name}**: asked \"{event['prompt']}\" → raw answer `{event['raw_answer']}` "
                         f"({event['seconds']}s)")
        if decision is not None:
            lines.append(f"- **How the app used it**: decision `{decision['decision']}`"
                         + (f", reason `{decision['reason']}`" if decision.get("reason") else "")
                         + (f", chosen box {decision['chosen_mark']}" if decision.get("chosen_mark") else "")
                         + f"; row matches {decision.get('context_matches')}; full-screen count "
                         f"{decision.get('full_screen_count')}, pick {decision.get('full_screen_pick')}; "
                         f"{decision.get('vision_calls')} VisionPsy2 calls.")
        after = next((e for e in here if e["event"] == "after_action"), None)
        if after is not None:
            lines.append(f"- **Screen check**: {after.get('screen_changed_percent')}% of pixels changed; "
                         f"effect confirmed by VisionPsy2: {after.get('effect_confirmed')}.")
        plan = next((e for e in here if e["event"] == "plan"), None)
        if plan is not None:
            lines.append(f"- **Planner** ({plan['source']}): `{plan['action']}`"
                         + (f" box {plan['target']}" if plan.get("target") else "") + f" because {plan['reason']}.")
        act = next((e for e in here if e["event"] == "act"), None)
        if act is not None:
            lines.append(f"- **Action**: {act['action']} at screenshot pixel {act['pixel']} "
                         f"→ screen point {act['screen']} ({act['executor']}).")
        lines.append("")
    finish = next((e for e in events if e["event"] == "finish"), {})
    lines.append(f"**What happened next**: the agent ended with `{finish.get('status')}` ({finish.get('reason')}). "
                 f"The checker recorded clicks {verdict.get('clicked')} → verdict **{verdict['verdict']}**.")
    lines.append("")
    return lines


def corrections_section(run_dir: Path, official: list[dict]) -> list[str]:
    rows = []
    for result in official:
        path = run_dir / result["scenario"] / "corrections.json"
        if path.is_file():
            for item in json.loads(path.read_text(encoding="utf-8")):
                rows.append((result["scenario"], item))
    if not rows:
        return ["No VisionPsy2 answer was corrected in the official runs, by a person or by the code.", ""]
    lines = ["| Scenario | Step | Original answer | Corrected answer | Corrected by | Why |", "|---|---|---|---|---|---|"]
    for scenario, item in rows:
        lines.append(f"| {scenario} | {item.get('step')} | `{item.get('original_answer')}` | `{item.get('corrected_answer')}` "
                     f"| {item.get('corrected_by')} | {item.get('why')} |")
    return lines + [""]


def build(run_dir: Path) -> str:
    report = check_run(run_dir)
    manifest_path = run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    head = report["headline"]
    missing: list[str] = []
    out = [
        "# Results",
        "",
        f"Run `{report['run']}`: goal *\"{manifest.get('goal', 'Approve invoice INV-1042 for Northwind Traders')}\"* "
        "on the fictional mock app, one official run per scenario. Scored by the independent checker "
        "from the mock app's click log, which the agent cannot see.",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| Completed (scenarios 1-3) | **{head['completed']}** |",
        f"| Correct stops (scenarios 4-5) | **{head['correct_stops']}** |",
        f"| Wrong clicks | **{head['wrong_clicks']}** |",
        f"| Invalid runs (no usable click log) | {head['invalid_runs']} |",
        "",
        "| # | Scenario | Verdict | Agent ended with | Clicks recorded | Time (s) |",
        "|---|---|---|---|---|---|",
    ]
    for index, result in enumerate(report["official"], start=1):
        out.append(f"| {index} | {result['scenario']} | {result['verdict']} | {result['agent_status']}: {result['agent_reason']} "
                   f"| {result['clicked']} | {result['seconds']} |")
    if report["extra_repeats"]:
        out += ["", "### Extra repeats (not part of the headline numbers)", "",
                "| Repeat | Verdict | Wrong clicks | Time (s) |", "|---|---|---|---|"]
        for result in report["extra_repeats"]:
            out.append(f"| {result['repeat']} | {result['verdict']} | {result['wrong_clicks']} | {result['seconds']} |")
    out += ["", "## Setup used for these numbers", "",
            f"- Backend: {manifest.get('backend', 'unknown')}",
            f"- Machine: {manifest.get('os', '?')}, {manifest.get('machine', '?')}, CPU `{manifest.get('cpu', '?')}`, "
            f"GPU offload: {manifest.get('gpu_flag', False)}",
            f"- VisionPsy2: `{manifest.get('vision_model', {}).get('file')}` + `{manifest.get('vision_mmproj', {}).get('file')}` "
            f"on llama.cpp `{manifest.get('llama_cpp')}`, temperature {manifest.get('temperature')}, seed {manifest.get('seed')}",
            f"- Planner: {manifest.get('planner')}" + (f" ({manifest['planner_note']})" if manifest.get("planner_note") else ""),
            f"- Code: commit `{manifest.get('git_commit', '?')[:10]}`" + (" (uncommitted changes present)" if manifest.get("git_dirty") else ""),
            ""]
    full = next((r for r in report["official"] if r["verdict"] == "completed"), None) or \
        next((r for r in report["official"] if r["scenario"] in COMPLETE_SCENARIOS), None)
    if full is not None:
        out += [f"## One full run in detail: {full['scenario']}", ""]
        out += describe_run(run_dir / full["scenario"], full, missing)
    hard = next((r for r in report["official"] if r["verdict"] not in ("completed", "correct_stop")), None) or \
        next((r for r in report["official"] if r["scenario"] == "stop_ambiguous"), None)
    if hard is not None:
        out += [f"## Difficult case in detail: {hard['scenario']}", ""]
        out += describe_run(run_dir / hard["scenario"], hard, missing)
    out += ["## Correction trail", ""] + corrections_section(run_dir, report["official"])
    out += ["## All run folders", ""]
    for result in report["official"]:
        out.append(f"- [{result['scenario']}]({rel(run_dir / result['scenario'])}/): {result['verdict']} - {result['why']}")
    if missing:
        out += ["", "## Missing files", ""] + [f"- `{m}`" for m in missing]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", nargs="?", type=Path)
    args = parser.parse_args(argv)
    run_dir = args.run_dir or latest_run()
    if run_dir is None or not run_dir.is_dir():
        print("No run folder found. Run `python scripts/run_benchmark.py` first.", file=sys.stderr)
        return 2
    RESULTS.write_text(build(run_dir.resolve()), encoding="utf-8")
    print(f"Wrote {RESULTS.relative_to(ROOT)} from {run_dir.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
