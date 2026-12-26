"""Capri self-check: prints PASS / WARN / FAIL with a fix for each item.

  .venv/Scripts/python scripts/doctor.py      (Windows)
  .venv/bin/python scripts/doctor.py          (macOS, Linux)
  add --deep to also verify model SHA-256 hashes and start the model server
"""
from __future__ import annotations

import argparse
import importlib
import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from core import assets, config  # noqa: E402

rows: list[tuple[str, str, str, str]] = []


def record(status: str, item: str, detail: str, fix: str = "") -> None:
    rows.append((status, item, detail, fix))


def check_python() -> None:
    ok = sys.version_info >= (3, 10)
    in_venv = Path(sys.prefix).resolve() == (ROOT / ".venv").resolve()
    record("PASS" if ok else "FAIL", "Python", platform.python_version(), "" if ok else "Install Python 3.10+ and rerun setup")
    record("PASS" if in_venv else "WARN", "Virtual env", sys.prefix,
           "" if in_venv else "Run doctor with the project's .venv Python (see the usage line at the top)")


def check_packages() -> None:
    for module, package in [("mss", "mss"), ("pyautogui", "PyAutoGUI"), ("cv2", "opencv-python-headless"),
                            ("PIL", "pillow"), ("numpy", "numpy"), ("requests", "requests"), ("PySide6", "PySide6"),
                            ("pynput", "pynput"), ("pypdfium2", "pypdfium2"), ("faster_whisper", "faster-whisper"),
                            ("sounddevice", "sounddevice")]:
        try:
            importlib.import_module(module)
            record("PASS", f"package {package}", "importable")
        except Exception as error:
            optional = module in ("faster_whisper", "sounddevice")
            fix = "sudo apt install libportaudio2" if module == "sounddevice" and sys.platform.startswith("linux") else "Run scripts/setup.py"
            record("WARN" if optional else "FAIL", f"package {package}", f"{type(error).__name__}: {error}"[:120], fix)


def check_llama() -> None:
    binary = assets.llama_server_executable()
    if binary is None:
        record("FAIL", "llama-server", "not found in vendor/llama.cpp", "Run scripts/setup.py")
        return
    result = subprocess.run([str(binary), "--version"], capture_output=True, text=True)
    text = (result.stdout + result.stderr).strip().splitlines()
    record("PASS" if result.returncode == 0 else "FAIL", "llama-server", text[-1] if text else str(binary),
           "" if result.returncode == 0 else f"This build does not run here; build llama.cpp {assets.LLAMA_CPP_TAG} from source")


def check_models(deep: bool) -> None:
    from fetch import is_verified

    for model in assets.ALL_MODELS:
        if not model.path.is_file():
            record("FAIL" if model.required else "WARN", model.filename, "missing",
                   "Run scripts/setup.py" + ("" if model.required else " (optional; rule-based planner is used)"))
            continue
        size_ok = model.path.stat().st_size == model.size
        hash_ok = is_verified(model.path, model.size, model.sha256) if deep and size_ok else None
        ok = size_ok and hash_ok is not False
        detail = f"{model.path.stat().st_size / 1e6:.0f} MB" + ("" if hash_ok is None else (", SHA-256 ok" if hash_ok else ", SHA-256 MISMATCH"))
        record("PASS" if ok else ("FAIL" if model.required else "WARN"), model.filename, detail,
               "" if ok else "Delete the file and run scripts/setup.py")
    whisper = assets.WHISPER_DIR / "model.bin"
    record("PASS" if whisper.is_file() else "WARN", "faster-whisper-base", "present" if whisper.is_file() else "missing",
           "" if whisper.is_file() else "Run scripts/setup.py (voice input only)")


def check_ports() -> None:
    from core.model_server import port_is_open, running_model_path, vision_spec

    spec = vision_spec()
    if not port_is_open(spec.port):
        record("PASS", f"port {spec.port}", "free")
        return
    model = running_model_path(spec)
    if model and Path(model).name == assets.VISION_MODEL.filename:
        record("PASS", f"port {spec.port}", "a VisionPsy2 server is already running (it will be reused)")
    else:
        record("FAIL", f"port {spec.port}", f"used by another program ({model or 'unknown'})",
               "Close it, or set CAPRI_VISION_PORT to a free port")


def check_display() -> None:
    from core.screen import capture, is_wayland, looks_blank

    if sys.platform.startswith("linux"):
        session = os.environ.get("XDG_SESSION_TYPE", "unknown")
        record("FAIL" if is_wayland() else "PASS", "display server", session,
               "Log out and pick an X11/Xorg session" if is_wayland() else "")
    try:
        shot = capture(reject_blank=False)
        blank = looks_blank(shot.image)
        record("FAIL" if blank else "PASS", "screen capture", f"{shot.image.size[0]}x{shot.image.size[1]}, monitor {shot.monitor}",
               "macOS: System Settings > Privacy & Security > Screen Recording, enable your terminal/Python" if blank else "")
    except Exception as error:
        record("FAIL", "screen capture", str(error)[:120], "See README > Permissions")
    try:
        import pyautogui

        size = pyautogui.size()
        record("PASS", "mouse control", f"pyautogui sees {size.width}x{size.height}",
               "")
        if sys.platform == "darwin":
            record("WARN", "Accessibility", "cannot be verified automatically",
                   "System Settings > Privacy & Security > Accessibility and Input Monitoring: enable your terminal/Python")
    except Exception as error:
        record("FAIL", "mouse control", str(error)[:120], "See README > Permissions")


def check_tray() -> None:
    try:
        from PySide6.QtWidgets import QApplication, QSystemTrayIcon

        app = QApplication.instance() or QApplication([])
        available = QSystemTrayIcon.isSystemTrayAvailable()
        record("PASS" if available else "WARN", "system tray", "available" if available else "not available",
               "" if available else "Use the hotkey, or open the pop-up with: python -m assistant.app --show")
        del app
    except Exception as error:
        record("WARN", "system tray", str(error)[:120], "Run scripts/setup.py")


def check_microphone() -> None:
    try:
        import sounddevice

        device = sounddevice.query_devices(kind="input")
        record("PASS", "microphone", str(device.get("name", "default input")))
    except Exception as error:
        fix = "sudo apt install libportaudio2" if sys.platform.startswith("linux") else "Connect a microphone and allow access in OS privacy settings"
        record("WARN", "microphone", str(error)[:120], fix + " (typing still works)")


def check_server_start() -> None:
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "selftest.py")], capture_output=True, text=True)
    record("PASS" if result.returncode == 0 else "FAIL", "model server self-test", result.stdout.strip().splitlines()[-1] if result.stdout.strip() else "",
           "" if result.returncode == 0 else f"See logs/server_vision.log; {config.LOGS_DIR}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--deep", action="store_true")
    args = parser.parse_args()
    for check in (check_python, check_packages, check_llama, lambda: check_models(args.deep), check_ports,
                  check_display, check_tray, check_microphone):
        try:
            check()
        except Exception as error:
            record("FAIL", getattr(check, "__name__", "check"), f"crashed: {error}"[:120], "")
    if args.deep:
        check_server_start()
    width = max(len(r[1]) for r in rows)
    for status, item, detail, fix in rows:
        print(f"[{status}] {item:<{width}}  {detail}" + (f"\n        fix: {fix}" if fix else ""))
    failed = sum(1 for r in rows if r[0] == "FAIL")
    print(f"\n{failed} problem(s) found." if failed else "\nNo problems found.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
