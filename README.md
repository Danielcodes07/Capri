# Capri

A screen assistant and computer-use agent that runs entirely on your own computer. Press a hotkey and ask about anything on your screen, or give it a goal and let it click for you. VisionPsy2 does all the screen reading, offline.

Benchmark results: [RESULTS.md](RESULTS.md)

## Requirements

- Windows 10/11, macOS 12+, or Linux with an X11 session
- Python 3.10 or newer
- 8 GB RAM and 4 GB free disk space
- Internet for the first setup only

## Setup

1. Download or clone the project and open a terminal in the project folder.
2. Install [Python](https://www.python.org/downloads/) if you don't have it. On Windows, tick *"Add python.exe to PATH"* in the installer.
3. Run setup:

   | OS | Command |
   |---|---|
   | Windows | `py scripts\setup.py` |
   | macOS / Linux | `python3 scripts/setup.py` |

Setup creates a virtual environment, installs the packages, downloads llama.cpp and the models (about 2 GB), runs a quick self-test, and offers to create a desktop shortcut. It ends with **`Capri is ready.`**

If a download is interrupted, run setup again; it resumes and skips anything already verified. Optional flags:

| Flag | Effect |
|---|---|
| `--skip-planner` | Skip the 1.3 GB planner model. It is only used for agent requests that describe an item instead of naming it; without it, the built-in rules are used |
| `--skip-voice` | Skip the speech-to-text model |
| `--check-only` | Verify the install without changing anything |
| `--force` | Redo everything |
| `--create-shortcut` / `--no-shortcut` | Answer the shortcut question in advance |

## Starting Capri

Double-click the launcher for your OS, or run the command from the project folder:

| OS | Launcher | Command |
|---|---|---|
| Windows | `start.bat` | `.venv\Scripts\python -m assistant.app` |
| macOS | `start.command` | `.venv/bin/python -m assistant.app` |
| Linux | `start.sh` | `.venv/bin/python -m assistant.app` |


On macOS or Linux, if double-clicking does nothing, run `chmod +x start.command start.sh` once.

## Using the assistant

**Ask about your screen.** Press **Ctrl+Shift+Space**. Type your question and press **Enter**. Capri starts reading the screen as soon as the pop-up opens, so the answer usually starts right away. Press **Esc**, the **✕**, or the hotkey again to close it.

**Circle to search.** Click the circle button and draw around part of the screen to ask about just that area. Click the ✕ on the "Using:" label to go back to the full screen.

**Voice.** Click the mic and speak. Recording stops when you pause, and your words appear in the input box.

**Images and PDFs.** Click **+**, drag a file onto the pop-up, or paste an image with Ctrl+V. For a PDF with selectable text, Capri reads the text of its first pages (up to about 12,000 characters); for a scanned PDF it reads the first 3 pages as images. The label shows which pages are included.

**Agent mode.** Click the agent button at the top right of the pop-up and type a goal, for example `Approve invoice INV-1042 for Northwind Traders`, `Open Word` or `Click the Submit button`. Everyday phrasing works too ("can you open the Word app for me?", "open my browser"); it works best when the request includes the text shown on or under the item.
- It can click, double-click and right-click, and chain up to 4 steps (`Open File Explorer, then click Downloads`).
- It can't type, press keys, scroll or drag yet. If you ask for one of those, it says so and suggests what it can do instead.
- Capri outlines the element it plans to click and waits for you: **Enter** approves, **Esc** cancels.
- If you don't answer within 30 seconds, nothing is clicked.
- It stops instead of guessing when the target is missing or appears more than once.
- **Emergency stop:** Esc, the stop button, **Ctrl+Alt+Esc**, or move the mouse into a screen corner.

Agent-mode screenshots stay on your computer in `runs/live/`. Delete them with `python scripts/clear_live.py`.

## Settings

Settings live in `config/settings.json`. Some can also be changed from the tray menu.

| Setting | Default | Meaning |
|---|---|---|
| `hotkey` | `<ctrl>+<shift>+<space>` | Opens the pop-up (also in the tray menu: *Change hotkey…*) |
| `stop_hotkey` | `<ctrl>+<alt>+<esc>` | Emergency stop for agent mode |
| `edge_pulse` | `true` | Glow around the screen edges when the pop-up opens |
| `liquid_glass` | `true` | Pop-up background bends the screen behind it like water; `false` uses a plain dark panel |
| `agent_confirm` | `every_step` | `every_step`, or `risky_only` (payments, deleting, sending and passwords always ask) |
| `agent_save_screenshots` | `true` | Keep agent-mode screenshots in `runs/live/` |
| `send_full_screen_with_selection` | `true` | Send the full screen along with a circled area |

Drag the pop-up by its top bar. Double-click the bar to put it back at the bottom centre.

## Permissions

- **macOS:** in *System Settings → Privacy & Security*, allow your terminal under **Screen Recording**, **Accessibility**, **Input Monitoring** and **Microphone**. Then restart Capri.
- **Linux:** log in with an **X11** session, because Wayland blocks hotkeys, screenshots and clicks. For the mic, run `sudo apt install libportaudio2`. If there's no tray icon, run `python -m assistant.app --show`.
- **Windows:** nothing extra is needed. Display scaling is handled automatically.

## Running the benchmark

The benchmark opens a browser window with a fictional invoice app and runs the agent on 5 scenarios: 3 layouts to complete, and 2 where it must stop. Don't touch the mouse or keyboard while it runs (about 4 minutes).

```bash
.venv/Scripts/python scripts/run_benchmark.py      # Windows
.venv/bin/python scripts/run_benchmark.py          # macOS / Linux
```

Results are saved in `runs/<timestamp>/` and summarised in `RESULTS.md`.

| Command | What it does |
|---|---|
| `run_benchmark.py --scenario mirrored` | Run one scenario (`original`, `mirrored`, `rearranged`, `stop_missing`, `stop_ambiguous`) |
| `run_benchmark.py --runs 3` | Add extra repeats, reported separately |
| `run_benchmark.py --no-planner` | Use the rule-based planner |
| `python scripts/replay.py --dry-run` | Replay the saved screenshots without clicking or opening windows |
| `python checker/check.py` then `python checker/report.py` | Re-score the latest run and rebuild `RESULTS.md` |

## Troubleshooting

Run `python scripts/doctor.py`. It checks the install, models, port, screen capture, tray and microphone, and prints a fix for anything that fails. Logs are in `logs/`.

| Problem | Fix |
|---|---|
| Model files missing | Run setup again |
| Port 8181 in use | Close the other program, or set `CAPRI_VISION_PORT` to a free port |
| Model is slow or times out | Close heavy apps; raise `CAPRI_VISION_TIMEOUT` (seconds) |
| Blank screenshot on macOS | Grant Screen Recording (see Permissions) |
| Hotkey doesn't work | Another app may use it; change it from the tray menu |
| `start.sh: Permission denied` | `chmod +x start.sh start.command` |
