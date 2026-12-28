"""One-command first-time setup for Capri. Safe to run again: it skips what is verified.

  python scripts/setup.py                  (Windows: py scripts\\setup.py; macOS/Linux: python3 scripts/setup.py)
  --check-only       verify everything, install nothing
  --force            redo every step (re-download, reinstall)
  --create-shortcut  create the desktop shortcut without asking
  --no-shortcut      never ask about or create a shortcut
  --skip-planner     do not download the optional planner model (1.3 GB)
  --skip-voice       do not download the speech-to-text model

The only step that needs the internet. Afterwards the assistant and the
benchmark run offline.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

MIN_PYTHON = (3, 10)
MIN_FREE_GB = 4.0
MIN_RAM_GB = 6.0


def say(text: str) -> None:
    print(text, flush=True)


def python_hint() -> str:
    if sys.platform == "win32":
        return "py scripts\\setup.py"
    return "python3 scripts/setup.py"


def check_python() -> None:
    if sys.version_info < MIN_PYTHON:
        say(f"Python {sys.version.split()[0]} is too old; Capri needs Python 3.10 or newer.")
        say("Install it from https://www.python.org/downloads/ and run: " + python_hint())
        raise SystemExit(1)


check_python()

from core import assets  # noqa: E402
from core import settings as user_settings  # noqa: E402
from fetch import DownloadError, download, extract, is_verified  # noqa: E402

VENV = ROOT / ".venv"


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def ram_gb() -> float | None:
    try:
        if sys.platform == "win32":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("pt", ctypes.c_ulonglong), ("pa", ctypes.c_ulonglong),
                            ("vt", ctypes.c_ulonglong), ("va", ctypes.c_ulonglong), ("ve", ctypes.c_ulonglong)]

            status = MemoryStatus()
            status.length = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return status.total / 1e9
        if sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout
            return int(out.strip()) / 1e9
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
    except Exception:
        return None


def step_prerequisites(results: dict) -> bool:
    say("[1/8] Checking prerequisites")
    free = shutil.disk_usage(ROOT).free / 1e9
    ram = ram_gb()
    say(f"  Python {platform.python_version()} ({sys.executable})")
    say(f"  free disk: {free:.1f} GB (need {MIN_FREE_GB} GB)   RAM: {'unknown' if ram is None else f'{ram:.1f} GB'} (need {MIN_RAM_GB} GB)")
    ok = free >= MIN_FREE_GB and (ram is None or ram >= MIN_RAM_GB)
    if free < MIN_FREE_GB:
        say(f"  Not enough disk space: free at least {MIN_FREE_GB - free:.1f} GB more and run setup again.")
    if ram is not None and ram < MIN_RAM_GB:
        say("  Less RAM than recommended; Capri may be slow or run out of memory.")
        ok = free >= MIN_FREE_GB
    if sys.platform.startswith("linux"):
        if not Path("/usr/lib/x86_64-linux-gnu/libportaudio.so.2").exists() and not shutil.which("pactl"):
            say("  Note: for the microphone install PortAudio: sudo apt install libportaudio2")
        if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
            say("  Note: you are on Wayland. Screenshots, clicks and hotkeys need an X11 (Xorg) session.")
    results["prerequisites"] = "ok" if ok else "failed"
    return ok


def step_venv(results: dict, args: argparse.Namespace) -> bool:
    say("[2/8] Virtual environment (.venv)")
    if args.force and VENV.exists() and not args.check_only:
        shutil.rmtree(VENV)
    if venv_python().exists():
        probe = subprocess.run([str(venv_python()), "-c", "import sys; print(sys.version_info[:2])"], capture_output=True, text=True)
        if probe.returncode == 0:
            say("  exists")
            results["venv"] = "ok"
            return True
        say("  the existing .venv is broken; recreating it")
        if not args.check_only:
            shutil.rmtree(VENV, ignore_errors=True)
    if args.check_only:
        results["venv"] = "missing"
        return False
    created = subprocess.run([sys.executable, "-m", "venv", str(VENV)])
    if created.returncode != 0:
        say("  Could not create the virtual environment.")
        if sys.platform.startswith("linux"):
            say("  On Debian/Ubuntu install it first: sudo apt install python3-venv")
        results["venv"] = "failed"
        return False
    results["venv"] = "created"
    return True


def step_packages(results: dict, args: argparse.Namespace) -> bool:
    say("[3/8] Python packages (pinned in requirements.txt)")
    py = str(venv_python())
    check = subprocess.run([py, "-c", "import mss, pyautogui, cv2, PIL, numpy, requests, PySide6, pynput, pypdfium2"],
                           capture_output=True, text=True)
    if check.returncode == 0 and not args.force:
        say("  already installed")
        results["packages"] = "ok"
        return True
    if args.check_only:
        results["packages"] = "missing"
        say("  missing: " + (check.stderr.strip().splitlines() or ["?"])[-1])
        return False
    subprocess.run([py, "-m", "pip", "install", "--upgrade", "pip"], check=False)
    installed = subprocess.run([py, "-m", "pip", "install", "--only-binary=av", "-r", str(ROOT / "requirements.txt")])
    if installed.returncode != 0:
        say("  Package installation failed. Check the internet connection and run setup again.")
        say("  If only faster-whisper/av failed, everything except voice still works.")
        results["packages"] = "failed"
        return False
    results["packages"] = "installed"
    return True


def step_llama(results: dict, args: argparse.Namespace) -> bool:
    say(f"[4/8] llama.cpp server (release {assets.LLAMA_CPP_TAG}, prebuilt, CPU)")
    name = assets.llama_archive_name()
    if name is None:
        say(f"  No prebuilt llama.cpp for {sys.platform}/{platform.machine()}. Build it from source "
            f"(https://github.com/ggml-org/llama.cpp, tag {assets.LLAMA_CPP_TAG}) and put llama-server in vendor/llama.cpp/.")
        results["llama.cpp"] = "unsupported platform"
        return False
    binary = assets.llama_server_executable()
    marker = assets.LLAMA_DIR / "CAPRI_VERSION.json"
    if binary and not args.force:
        version = subprocess.run([str(binary), "--version"], capture_output=True, text=True)
        if version.returncode == 0:
            say(f"  installed: {binary.relative_to(ROOT)}")
            if not marker.exists() and not args.check_only:
                marker.write_text(json.dumps({"tag": assets.LLAMA_CPP_TAG, "archive": name}), encoding="utf-8")
            results["llama.cpp"] = "ok"
            return True
        say("  the installed llama-server does not run on this machine:\n    " + (version.stderr or version.stdout).strip()[:300])
    if args.check_only:
        results["llama.cpp"] = "missing"
        return False
    try:
        archive = download(f"{assets.LLAMA_RELEASE_URL}/{name}", assets.VENDOR_DIR / name)
        extract(archive, assets.LLAMA_DIR)
    except (DownloadError, OSError) as error:
        say(f"  {error}")
        results["llama.cpp"] = "failed"
        return False
    binary = assets.llama_server_executable()
    version = subprocess.run([str(binary), "--version"], capture_output=True, text=True) if binary else None
    if version is None or version.returncode != 0:
        say("  llama-server was downloaded but does not run here (old CPU or missing system library). "
            f"Build llama.cpp {assets.LLAMA_CPP_TAG} from source and place llama-server in vendor/llama.cpp/.")
        results["llama.cpp"] = "failed"
        return False
    marker.write_text(json.dumps({"tag": assets.LLAMA_CPP_TAG, "archive": name}), encoding="utf-8")
    results["llama.cpp"] = "installed"
    return True


def step_models(results: dict, args: argparse.Namespace) -> bool:
    say("[5/8] Models (verified by SHA-256)")
    ok = True
    wanted = [assets.VISION_MODEL, assets.VISION_MMPROJ] + ([] if args.skip_planner else [assets.PLANNER_MODEL])
    for model in wanted:
        if not args.force and model.path.exists() and model.path.stat().st_size == model.size and is_verified(model.path, model.size, model.sha256):
            say(f"  {model.filename}: ok")
            results[model.key] = "ok"
            continue
        if args.check_only:
            say(f"  {model.filename}: missing or incomplete")
            results[model.key] = "missing"
            ok = ok and not model.required
            continue
        if args.force and model.path.exists():
            model.path.unlink()
        try:
            download(model.url, model.path, model.size, model.sha256)
            results[model.key] = "downloaded"
        except DownloadError as error:
            say(f"  {error}")
            results[model.key] = "failed"
            if model.required:
                ok = False
            else:
                say("  (optional: Capri falls back to its rule-based planner)")
    if not args.skip_voice:
        for filename, size, digest in assets.WHISPER_FILES:
            target = assets.WHISPER_DIR / filename
            if not args.force and is_verified(target, size, digest):
                continue
            if args.check_only:
                results["whisper"] = "missing"
                break
            try:
                download(f"{assets.WHISPER_URL}/{filename}", target, size, digest)
            except DownloadError as error:
                say(f"  speech-to-text model: {error} (optional: typing still works)")
                results["whisper"] = "failed"
                break
        else:
            results["whisper"] = "ok"
            say("  faster-whisper-base: ok")
    return ok


def step_selftest(results: dict) -> bool:
    say("[6/8] Self-test: start VisionPsy2 and read a test image")
    test = subprocess.run([str(venv_python()), str(ROOT / "scripts" / "selftest.py")])
    results["self-test"] = "passed" if test.returncode == 0 else "failed"
    return test.returncode == 0


def desktop_dir() -> Path:
    if sys.platform == "win32":
        out = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                             capture_output=True, text=True).stdout.strip()
        if out:
            return Path(out)
    if sys.platform.startswith("linux") and shutil.which("xdg-user-dir"):
        out = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True).stdout.strip()
        if out:
            return Path(out)
    return Path.home() / "Desktop"


def create_shortcut() -> Path:
    desktop = desktop_dir()
    desktop.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        link = desktop / "Capri.lnk"

        def ps(path: Path) -> str:  # PowerShell single-quoted literal
            return "'" + str(path).replace("'", "''") + "'"

        # straight to pythonw: no console window, and the pop-up opens as soon as Capri starts
        script = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({ps(link)});"
                  f"$s.TargetPath={ps(ROOT / '.venv' / 'Scripts' / 'pythonw.exe')};"
                  "$s.Arguments='-m assistant.app --show';"
                  f"$s.WorkingDirectory={ps(ROOT)};$s.IconLocation={ps(ROOT / 'assistant' / 'capri.ico')};"
                  "$s.Description='Capri screen assistant';$s.Save()")
        subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, capture_output=True)
        return link
    if sys.platform == "darwin":
        link = desktop / "Capri.command"
        link.write_text(f'#!/bin/bash\ncd "{ROOT}" && ./start.command\n', encoding="utf-8")
    else:
        link = desktop / "capri.desktop"
        link.write_text("[Desktop Entry]\nType=Application\nName=Capri\nComment=Capri screen assistant\n"
                        f"Exec=bash -c 'cd \"{ROOT}\" && ./start.sh'\nPath={ROOT}\nTerminal=true\n", encoding="utf-8")
    link.chmod(0o755)
    return link


def step_shortcut(results: dict, args: argparse.Namespace) -> None:
    say("[7/8] Desktop shortcut")
    stored = user_settings.load()
    if args.no_shortcut or args.check_only:
        results["shortcut"] = "skipped"
        return
    wanted = args.create_shortcut
    if not wanted:
        if stored.get("shortcut_asked"):
            results["shortcut"] = "created earlier" if stored.get("shortcut_created") else "declined earlier"
            say("  " + results["shortcut"] + " (use --create-shortcut to make one now)")
            return
        if not sys.stdin.isatty():
            results["shortcut"] = "skipped (no terminal to ask)"
            return
        wanted = input("  Create a desktop shortcut? (y/n) ").strip().lower().startswith("y")
    if not wanted:
        user_settings.save({"shortcut_asked": True, "shortcut_created": False})
        results["shortcut"] = "declined"
        return
    try:
        link = create_shortcut()
        user_settings.save({"shortcut_asked": True, "shortcut_created": True})
        results["shortcut"] = f"created: {link}"
    except Exception as error:
        results["shortcut"] = "failed"
        say(f"  Could not create the shortcut ({error}). Make one by hand: see 'Desktop shortcut' in README.md.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--create-shortcut", action="store_true")
    parser.add_argument("--no-shortcut", action="store_true")
    parser.add_argument("--skip-planner", action="store_true")
    parser.add_argument("--skip-voice", action="store_true")
    args = parser.parse_args()
    os.chdir(ROOT)
    results: dict[str, str] = {}
    ok = step_prerequisites(results) and step_venv(results, args) and step_packages(results, args)
    ok = ok and step_llama(results, args)
    ok = step_models(results, args) and ok
    if ok and not args.check_only:
        ok = step_selftest(results)
    step_shortcut(results, args)
    say("[8/8] Summary")
    for key, value in results.items():
        say(f"  {key:16} {value}")
    if ok:
        start = "start.bat" if sys.platform == "win32" else ("./start.command" if sys.platform == "darwin" else "./start.sh")
        say("\nCapri is ready." if not args.check_only else "\nEverything checked is in place.")
        say(f"Start the assistant: double-click {start}  (or run: {venv_python().relative_to(ROOT)} -m assistant.app)")
        say("Run the benchmark: " + str(venv_python().relative_to(ROOT)) + " scripts/run_benchmark.py")
        return 0
    say("\nSetup did not finish. Fix the item marked failed/missing above and run it again: " + python_hint())
    say("For a full diagnosis run: " + str(venv_python().relative_to(ROOT)) + " scripts/doctor.py")
    return 1


if __name__ == "__main__":
    sys.exit(main())
