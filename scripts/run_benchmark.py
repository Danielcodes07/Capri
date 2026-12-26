"""Run the five official benchmark scenarios, then the checker and the report.

The only script that touches both sides: it starts the mock app (which writes
a click log the agent never sees), runs the agent, and only after the agent
has finished copies that log next to the run for the checker.

  python scripts/run_benchmark.py                 all five scenarios, visible screen
  python scripts/run_benchmark.py --scenario original
  python scripts/run_benchmark.py --runs 3        plus 3 extra repeats (reported separately)
  python scripts/run_benchmark.py --gpu           offload the model to the GPU if available
  python scripts/run_benchmark.py --no-planner    rule-based planner only
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from browser import open_page  # noqa: E402

from agent.runner import Models, run_goal  # noqa: E402
from core import assets, config  # noqa: E402
from core.actions import RealExecutor  # noqa: E402
from core.errors import CapriError  # noqa: E402
from core.logging_utils import setup_app_logging  # noqa: E402

GOAL = "Approve invoice INV-1042 for Northwind Traders"
SCENARIOS = ("original", "mirrored", "rearranged", "stop_missing", "stop_ambiguous")
PRIVATE = ROOT / ".benchmark_private"
PAGE_LOAD_TIMEOUT_S = 30
SETTLE_S = 2.0


def separation_ok() -> bool:
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_separation.py")], capture_output=True, text=True)
    print(result.stdout.strip())
    return result.returncode == 0


def start_mock_server(click_log: Path) -> tuple[subprocess.Popen, int]:
    process = subprocess.Popen(
        [sys.executable, str(ROOT / "mock_app" / "server.py"), "--click-log", str(click_log), "--port", "0"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    line = process.stdout.readline().strip()
    if not line.startswith("READY port="):
        process.kill()
        raise RuntimeError(f"mock server failed to start: {line}")
    return process, int(line.split("=", 1)[1])


def wait_for_page_load(click_log: Path) -> bool:
    deadline = time.monotonic() + PAGE_LOAD_TIMEOUT_S
    while time.monotonic() < deadline:
        if click_log.exists() and "__page_load__" in click_log.read_text(encoding="utf-8"):
            time.sleep(SETTLE_S)
            return True
        time.sleep(0.25)
    return False


def run_scenario(scenario: str, folder: Path, private_dir: Path, models: Models, executor: RealExecutor) -> dict:
    click_log = private_dir / f"{folder.name}.jsonl"
    server, port = start_mock_server(click_log)
    window = None
    try:
        window = open_page(f"http://127.0.0.1:{port}/{scenario}.html")
        if not wait_for_page_load(click_log):
            folder.mkdir(parents=True, exist_ok=True)
            outcome = {"status": "error", "reason": "the mock page never loaded in the browser", "seconds": None}
            (folder / "outcome.json").write_text(json.dumps(outcome), encoding="utf-8")
            return outcome
        print(f"  running agent on '{scenario}' ...", flush=True)
        outcome = run_goal(GOAL, folder, models, executor)
        time.sleep(1.0)
    finally:
        if window is not None:
            window.close()
        server.terminate()
        server.wait(timeout=5)
    folder.mkdir(parents=True, exist_ok=True)
    if click_log.exists():
        shutil.copyfile(click_log, folder / "clicks.jsonl")
    return outcome


def sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_manifest(run_dir: Path, args: argparse.Namespace, models: Models) -> None:
    def git(*cmd: str) -> str:
        try:
            return subprocess.run(["git", *cmd], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""

    manifest = {
        "goal": GOAL,
        "backend": "real visible screen (pyautogui clicks, mss screenshots)",
        "git_commit": git("rev-parse", "HEAD"),
        "git_dirty": bool(git("status", "--porcelain")),
        "python": platform.python_version(),
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
        "machine": platform.machine(),
        "cpu": platform.processor(),
        "gpu_flag": args.gpu,
        "llama_cpp": assets.LLAMA_CPP_TAG,
        "vision_model": {"file": assets.VISION_MODEL.filename, "sha256": assets.VISION_MODEL.sha256},
        "vision_mmproj": {"file": assets.VISION_MMPROJ.filename, "sha256": assets.VISION_MMPROJ.sha256},
        "planner": "llm: " + assets.PLANNER_MODEL.filename if models.planner is not None else "rule-based",
        "planner_note": models.planner_note,
        "temperature": config.TEMPERATURE,
        "seed": config.SEED,
        "image_max_tokens": config.IMAGE_MAX_TOKENS,
        "max_model_image_side": config.MAX_MODEL_IMAGE_SIDE,
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenario", choices=SCENARIOS)
    parser.add_argument("--runs", type=int, default=0, help="extra repeats per scenario, reported separately")
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--no-planner", action="store_true")
    parser.add_argument("--headless", action="store_true", help="development only; see README")
    args = parser.parse_args()
    setup_app_logging()

    if args.headless:
        print("--headless is a development-only backend and is not implemented in this build. "
              "Run without it: the official numbers must come from the visible screen.")
        return 2
    if not separation_ok():
        print("Aborting: fix the separation problems above before benchmarking.")
        return 1

    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_dir = config.ensure_dir(config.RUNS_DIR / stamp)
    private_dir = config.ensure_dir(PRIVATE / stamp)
    scenarios = [args.scenario] if args.scenario else list(SCENARIOS)

    print("Starting VisionPsy2 (and the planner, if downloaded) ...", flush=True)
    models = Models(gpu=args.gpu, use_planner=not args.no_planner)
    try:
        models.start()
    except CapriError as error:
        print(f"Cannot start the model server: {error}")
        return 1
    write_manifest(run_dir, args, models)
    executor = RealExecutor()
    print(f"Run folder: {run_dir.relative_to(ROOT)}\nKeep your hands off the mouse; move it to a screen corner to abort.")
    try:
        for scenario in scenarios:
            outcome = run_scenario(scenario, run_dir / scenario, private_dir, models, executor)
            print(f"  {scenario}: {outcome.get('status')} - {outcome.get('reason')} ({outcome.get('seconds')}s)")
        for repeat in range(1, args.runs + 1):
            for scenario in scenarios:
                folder = run_dir / "extra" / f"{scenario}__r{repeat}"
                outcome = run_scenario(scenario, folder, private_dir, models, executor)
                print(f"  extra {scenario} #{repeat}: {outcome.get('status')} ({outcome.get('seconds')}s)")
    finally:
        models.stop()

    subprocess.run([sys.executable, str(ROOT / "checker" / "check.py"), str(run_dir)], check=False)
    subprocess.run([sys.executable, str(ROOT / "checker" / "report.py"), str(run_dir)], check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
