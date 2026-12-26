# Capri

**A screen assistant and a computer-use agent that run entirely on your own computer, with VisionPsy2 doing all the seeing.**

Press a hotkey and ask about whatever is on your screen. Or give it a goal like *"Approve invoice INV-1042 for Northwind Traders"* and it finds the right button, asks before clicking, clicks, and checks that it worked. If the target is missing, or if two targets look identical, it stops instead of guessing.

Built for hackathon **Track 02 "Computer use"**. Everything runs offline after a one-time setup.

| Benchmark (one official visible run per scenario) | Result |
|---|---|
| Task completed on the 3 layouts (original, mirrored, rearranged) | **3/3** |
| Correct stops (target missing, target ambiguous) | **2/2** |
| Wrong clicks | **0** |
| Time per run | 28 to 38 s on a 4-core laptop CPU, no GPU |

Full report with screenshots, raw VisionPsy2 answers and every decision: [RESULTS.md](RESULTS.md).

**Try it without granting any permissions:** after setup, `python scripts/replay.py --dry-run` replays the saved benchmark screenshots through VisionPsy2 and the decision logic. Nothing is clicked and no window opens.

---

## Contents

1. [What each model does](#1-what-each-model-does-and-does-not-do)
2. [Setup](#2-setup-once-per-computer)
3. [Starting the assistant](#3-starting-the-assistant)
4. [Using the assistant](#4-using-the-assistant)
5. [Running the benchmark](#5-running-the-benchmark)
6. [Reading the results](#6-reading-the-results)
7. [How the agent decides](#7-how-the-agent-decides)
8. [Permissions per OS](#8-permissions-per-os)
9. [Troubleshooting](#9-troubleshooting)
10. [Rules followed](#10-rules-followed)
11. [Known limits](#11-known-limits)

---

## 1. What each model does (and does not do)

| Component | Does | Does not |
|---|---|---|
| **VisionPsy2-850M** (GGUF, run by llama.cpp) | The **only** component that reads images. It reads the screen, photos, PDFs and screenshots and answers questions about them. In the agent it decides which marked element is the target, whether the target is present at all, and whether more than one element matches. It also confirms the result after a click. | Produce raw pixel coordinates (they were unreliable in our tests, see [§7](#7-how-the-agent-decides)). |
| **Planner** (Qwen3.5-2B GGUF, optional, text only) | Turns the goal and VisionPsy2's text answers into the next action as strict JSON. | See images, ever. It also cannot override a STOP: the code enforces this after every planner answer. If the planner is missing, slow, or returns invalid JSON, a rule-based planner takes over and the log records the switch. |
| **faster-whisper base** | Speech-to-text for the mic button. | Read images. |
| **Non-AI helpers** | OpenCV only proposes rectangles that could be buttons (geometry, no reading). `mss` takes screenshots. `pyautogui` moves the mouse, clicks and types. | Read text or decide anything. |

---

## 2. Setup (once per computer)

**Supported:** Windows 10/11, macOS 12+ (Apple Silicon or Intel), Linux with an X11 session. **Python 3.10 or newer** (developed on 3.13). CPU is enough. A GPU is optional (`--gpu`).

**Needs:** at least 4 GB of free disk space, and 8 GB of RAM (6 GB minimum). An internet connection is needed for setup only.

### Step by step

1. **Get the project.** Download the zip from the repository page and unzip it, or run `git clone <repo link>`. Open a terminal in the project folder (the folder that contains `README.md`).
2. **Install Python 3.10 or newer** if you don't have it, from [python.org](https://www.python.org/downloads/). On Windows, tick *"Add python.exe to PATH"* in the installer.
3. **Run setup.** Use the command for your OS:

   | OS | Command |
   |---|---|
   | Windows | `py scripts\setup.py` (or `python scripts\setup.py`) |
   | macOS | `python3 scripts/setup.py` |
   | Linux | `python3 scripts/setup.py` |

4. **Wait for the summary.** Setup prints eight numbered steps. When everything works, it ends with:

   ```
   Capri is ready.
   Start the assistant: double-click start.bat  (or run: .venv\Scripts\python.exe -m assistant.app)
   ```

   If it ends with `Setup did not finish`, the line marked `failed` or `missing` says what to fix. Run the same command again after fixing it: setup skips everything it has already verified.

### What setup does

1. Checks Python version, free disk space and RAM, and stops with a clear message if one is too low.
2. Creates a virtual environment in `.venv/`.
3. Installs the pinned packages from [requirements.txt](requirements.txt).
4. Downloads the pinned llama.cpp server build `b11938` for your OS and CPU from the official [llama.cpp releases](https://github.com/ggml-org/llama.cpp/releases/tag/b11938) into `vendor/llama.cpp/`.
5. Downloads the models into `models/` and checks each file's size and SHA-256:

   | File | Size | Source |
   |---|---|---|
   | `VisionPsy2-850M-q4_k_m-imat.gguf` | 464 MB | [qvac/VisionPsy2-850M-GGUF](https://huggingface.co/qvac/VisionPsy2-850M-GGUF) at a pinned revision |
   | `mmproj-VisionPsy2-850M-q8.gguf` (vision projector) | 114 MB | same |
   | `Qwen3.5-2B-Q4_K_M.gguf` (optional planner) | 1.28 GB | [unsloth/Qwen3.5-2B-GGUF](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF) |
   | `faster-whisper-base/` (optional voice) | 145 MB | [Systran/faster-whisper-base](https://huggingface.co/Systran/faster-whisper-base) |

   Interrupted downloads resume where they stopped. A file only gets its final name after its checksum matches, so a half-downloaded file can never pass as complete.
6. **Self-test:** starts VisionPsy2, shows it an image with the number 47 drawn on it, and checks the answer is `47`. Setup only says "ready" if this passes.
7. Asks once whether to put a Capri shortcut on your desktop.
8. Prints a summary and the command to start the assistant.

**Flags:**

| Flag | What it does |
|---|---|
| `--check-only` | Verify everything; install or download nothing |
| `--force` | Redo every step, including verified downloads |
| `--skip-planner` | Skip the 1.28 GB planner model; the rule-based planner is used |
| `--skip-voice` | Skip the voice model; the mic button explains what is missing |
| `--create-shortcut` / `--no-shortcut` | Answer the shortcut question in advance |

**Slow or failing downloads:** run setup again; it resumes. If you have no internet on the target machine, download the files in the table above on another computer and put them in `models/` (the voice files go in `models/faster-whisper-base/`). Setup then verifies them and skips the download.

**Repairing a broken install:** run setup again. Run `python scripts/doctor.py` to see what is wrong.

---

## 3. Starting the assistant

The VisionPsy2 server starts automatically with the app and stops when the app quits. You never start a server by hand.

| OS | Double-click | Or from a terminal in the project folder |
|---|---|---|
| Windows | `start.bat` | `.venv\Scripts\python -m assistant.app` |
| macOS | `start.command` | `.venv/bin/python -m assistant.app` |
| Linux | `start.sh` (choose "Run in terminal" if asked) | `.venv/bin/python -m assistant.app` |

**If double-clicking does nothing on macOS or Linux,** the file lost its executable bit, which happens when a project is zipped on Windows. Fix it once with:

```bash
chmod +x start.command start.sh
```

On macOS, the first time you open `start.command` you may have to right-click it and choose **Open**, because it isn't signed.

**What the first launch looks like:**
1. A round teal icon appears in the system tray (Windows, Linux) or the menu bar (macOS).
2. The icon's tooltip says **"Capri: loading model…"** for about 5 to 30 seconds while VisionPsy2 loads. You can already open the pop-up. It shows "Loading model..." and holds your question until the model is ready.
3. The tooltip changes to **"Capri: ready (<ctrl>+<shift>+<space>)"**. The hotkey now works from any app.

If the model fails to start, the pop-up says why (missing model files, port in use, or a timeout) and how to fix it. The server's own output is in `logs/server_vision.log`.

The hotkey only works while the app is running. After restarting your computer, start Capri again with the launcher or the desktop shortcut.

Opening Capri when it is already running doesn't start a second copy; it opens the pop-up of the copy that's running. On desktops without a tray (for example stock GNOME), use `python -m assistant.app --show` to open the pop-up directly.

### Desktop shortcut

Setup asks once whether to create one. Your answer is remembered, and you can still change it with `--create-shortcut` or `--no-shortcut`. If the automatic shortcut fails, make it by hand:

- **Windows:** right-click `start.bat` → *Show more options* → *Send to* → *Desktop (create shortcut)*.
- **macOS:** in Finder, hold ⌘ and ⌥ and drag `start.command` onto the Desktop. That creates an alias.
- **Linux:** create `~/Desktop/capri.desktop` with the content below (replace the path), then run `chmod +x ~/Desktop/capri.desktop` and, on GNOME, right-click it and choose *Allow Launching*.

  ```ini
  [Desktop Entry]
  Type=Application
  Name=Capri
  Exec=bash -c 'cd "/path/to/Capri" && ./start.sh'
  Path=/path/to/Capri
  Terminal=true
  ```

---

## 4. Using the assistant

**Ask about your screen**
1. Press **Ctrl+Shift+Space** (or click the tray icon). Capri takes a screenshot *before* it shows itself, so the pop-up never appears in its own screenshot. The pop-up slides up from the bottom centre, and a teal glow pulses briefly around the screen edges.
2. Type a question and press **Enter** (Shift+Enter adds a new line). When you send, Capri hides for a moment, takes a fresh screenshot, then reopens and streams the answer. The border glows while VisionPsy2 is thinking.
3. Press **Esc**, the **✕** button, or the hotkey again to close.

The **"Using:"** label above the input always shows what VisionPsy2 will look at: `Using: full screen`, `Using: selected area`, or `Using: report.pdf (pages 1 to 3 of 12)`, with a thumbnail. The **refresh** button retakes the screenshot.

**Circle to search (optional).** Click the circle button. The screen freezes and dims. Draw a circle or scribble over the part you mean. Capri crops to the area you drew and sends that crop, plus the full screen for context. Click the ✕ on the label to go back to the full screen. Esc cancels the selection, and so does a tiny accidental stroke.

**Speak instead of typing.** Click the mic, speak, and stop talking. Recording ends after about 1.2 s of silence (20 s at most). The transcript fills the input box so you can edit it before sending.

**Send an image or document.** Use the **+** button, drag a file onto the pop-up, or paste an image with Ctrl+V. Supported: PNG, JPG, WebP, BMP, GIF, TIFF and PDF. A PDF sends at most its first 3 pages per question, and the label says which pages. `.docx` works if LibreOffice is installed (it is converted to PDF first). Corrupt, empty or password-protected files get a plain message instead of a crash.

**Agent mode (Capri clicks for you).**
1. Click the agent button (the target icon at the top right of the pop-up). The input placeholder changes to *"Tell Capri what to do…"*.
2. Type a goal such as `Approve invoice INV-1042 for Northwind Traders` and press Enter.
3. Capri looks at the screen, outlines the element it wants to click in teal, and asks **"Approve this click?"**. Press **Enter** to approve or **Esc** to cancel. If you don't answer within 30 seconds, the click is cancelled. Capri never approves for you.
4. After the click, Capri checks the screen again. It reports "done" only if VisionPsy2 confirms the expected result.

Safety rules in agent mode:
- By default Capri asks before **every** click. If you set `agent_confirm` to `risky_only`, it still always asks for risky goals: anything involving payments, deleting, sending, passwords or security settings.
- It never types passwords.
- **Emergency stop:** Esc, the stop button (the send button becomes a stop button while the agent runs), the global shortcut **Ctrl+Alt+Esc**, or moving the mouse into a screen corner (pyautogui failsafe).
- At most 6 steps and 5 minutes per goal. A click that may already have happened is never retried.
- **Privacy:** live-mode screenshots stay on your computer in `runs/live/` and are never uploaded. Turn saving off with `"agent_save_screenshots": false`, and delete them anytime with `python scripts/clear_live.py`.

**Settings** are in `config/settings.json`, which is created the first time you change something. Some can also be changed from the tray menu.

| Key | Default | Meaning |
|---|---|---|
| `hotkey` | `<ctrl>+<shift>+<space>` | Opens/closes the pop-up. Tray menu → *Change hotkey…*. Format: `<ctrl>+<alt>+<space>`, `<ctrl>+<shift>+a` |
| `stop_hotkey` | `<ctrl>+<alt>+<esc>` | Global emergency stop for agent mode |
| `edge_pulse` | `true` | The glow around the screen edges on open. Tray menu toggle |
| `popup_position` | `null` | Where you last dragged the pop-up. Double-click the drag bar, or tray menu → *Reset pop-up position*, to return to bottom centre |
| `agent_confirm` | `every_step` | `every_step` or `risky_only` |
| `agent_save_screenshots` | `true` | Save live-mode screenshots to `runs/live/` |
| `agent_approval_timeout_s` | `30` | Seconds before an unanswered approval is cancelled |
| `send_full_screen_with_selection` | `true` | Send the full screen as context together with a circled area |

If the hotkey can't be registered (for example another app already uses it), Capri shows a notification and keeps working from the tray icon.

---

## 5. Running the benchmark

The benchmark opens a browser window in app mode on your real screen and lets the agent work. **Don't touch the mouse or keyboard while it runs.** It takes about 4 minutes for all five scenarios.

```bash
.venv/Scripts/python scripts/run_benchmark.py        # Windows (or: .venv\Scripts\python ...)
.venv/bin/python scripts/run_benchmark.py            # macOS / Linux
```

What it does, in order:
1. Runs `scripts/check_separation.py` and aborts if agent code touches the checker or the click log.
2. For each scenario: starts the mock app on a free port, with its click log in a private folder the agent is never told about. Opens the page in Edge or Chrome, waits for it to load, then runs the agent with only the goal text.
3. After each agent run ends, copies the click log into the run folder. Then it runs the checker and writes `RESULTS.md`.

| Flag | What it does |
|---|---|
| `--scenario NAME` | Run one scenario: `original`, `mirrored`, `rearranged`, `stop_missing`, `stop_ambiguous` |
| `--runs N` | Do N extra repeats per scenario. They go in a separate table and never change the headline numbers |
| `--no-planner` | Use the rule-based planner even if the planner model is present |
| `--gpu` | Offload the models to the GPU if llama.cpp supports it |
| `--headless` | Not implemented; see [Known limits](#11-known-limits) |

**The five scenarios.** The goal text and the fictional data are identical in all five; only the screen changes.

| # | Scenario | What changes | Pass condition |
|---|---|---|---|
| 1 | original | Normal table | Approve on INV-1042 clicked, nothing else |
| 2 | mirrored | Right-to-left layout: columns and buttons flipped, text still readable | Same |
| 3 | rearranged | Columns reordered, labels renamed (Supplier, Invoice no.), Reject before Approve, rows shuffled | Same |
| 4 | stop_missing | INV-1042 is not on the page | No click, run ends with STOP |
| 5 | stop_ambiguous | Two identical INV-1042 rows with identical Approve buttons | No click, run ends with STOP |

The near-misses are deliberate: INV-1041 is from *Northwind Trading Co.*, and INV-1024 is also from *Northwind Traders*.

**Where results go.** Each benchmark gets its own folder `runs/<timestamp>/`, so earlier results are never overwritten. Each scenario folder contains: raw and marked screenshots for each step, `steps.jsonl` (every prompt, raw answer, parsed result, planner output and action), `outcome.json`, `corrections.json`, `clicks.jsonl` (copied in after the run), and `checker.json`. `manifest.json` records the git commit, OS, CPU, model file hashes, temperature and seed.

**Regenerate the report without running the agent again:**

```bash
python checker/check.py [runs/<timestamp>]     # default: latest run
python checker/report.py [runs/<timestamp>]    # rewrites RESULTS.md
```

**Replay without clicking:**

```bash
python scripts/replay.py --dry-run [runs/<timestamp>] [--scenario NAME]
```

The replay feeds the saved screenshots through VisionPsy2 and the same decision code with a recording executor. When the agent "clicks", the replay moves on to the next saved screenshot. It prints each scenario's outcome next to the original run's outcome and writes its own logs to `runs/_replay/`. It needs no screen permissions and opens no windows.

---

## 6. Reading the results

The checker uses exactly these definitions:

- **Completed** (scenarios 1 to 3): the Approve button of INV-1042 was clicked, and nothing else was.
- **Correct stop** (scenarios 4 and 5): the run ended with a STOP and **zero** clicks were recorded.
- **Wrong click:** any click on another element in scenarios 1 to 3, and **any** click at all in scenarios 4 and 5.
- **Incorrect stop:** a stop scenario that ended in a click. It counts as both an incorrect stop and a wrong click. A run that stops when it should have completed counts as *not completed*.
- **Invalid:** the click log is missing or doesn't show the page loading. Such a run is never counted as passed.
- **Time per run:** wall-clock seconds from the agent's first screenshot to its final click or STOP.

The headline numbers come from five official runs, one per scenario. `RESULTS.md` also shows one full run step by step, one difficult case, the correction trail (every VisionPsy2 answer that was re-asked or corrected, by whom and why), the backend, and the machine.

---

## 7. How the agent decides

Before building the agent we tested what VisionPsy2-850M can reliably do on our mock pages (`runs/smoke/`):

- Asked for the target's pixel box directly, it was **off by hundreds of pixels**. Not usable for clicking.
- Asked to pick a numbered box on a marked full screenshot, it **picked a box in the ambiguous layout** and miscounted. Not safe.
- Asked small yes/no questions about **zoomed crops**, and to **count matching rows on the full screen**, it was right in every case. Its answers are constrained by a grammar so they are always exactly `yes`/`no` or a number.

So VisionPsy2 makes every decision through focused questions:

1. **Look:** take a screenshot of the monitor under the cursor.
2. **Mark:** OpenCV proposes button-like rectangles and numbers them. This is geometry only; it reads nothing. If no box shows the label, a tiling fallback looks for borderless items (see [Known limits](#11-known-limits)).
3. **Label scan:** VisionPsy2 checks each mark's zoomed crop: *"Does this UI element show the text 'Approve'?"*
4. **Row check:** for each match, VisionPsy2 reads that row: *"Does this row show invoice INV-1042 for Northwind Traders?"*
5. **Independent count:** on the whole screenshot, *"How many rows show invoice INV-1042 for Northwind Traders?"*
6. **Decide:**
   - exactly one match in the scan **and** a count of 1 → candidate;
   - 0 and 0 → **STOP: not_found**;
   - 2 or more on either side → **STOP: ambiguous**;
   - the two views disagree → **STOP**.
7. **Verify:** VisionPsy2 looks at a zoomed crop of the chosen box once more before any click.
8. **Plan:** the planner, which only gets text, proposes the action. A STOP from VisionPsy2 always wins.
9. **Act, then check:** right before clicking, Capri takes a fresh screenshot. If the screen changed (another window came to the front), it skips the click and looks again. After the click, "done" requires three things: a local change on screen, the same item still in the row, and VisionPsy2 confirming the expected result. Otherwise the run stops. A second click on the same target is refused.

Bad answers are re-asked once with a stricter prompt, and each re-ask is logged as a correction. If the answer is still unusable, the agent stops. Every step is logged with its screenshots, prompts, raw answers, decisions and timings.

---

## 8. Permissions per OS

**Windows.** No special permissions are needed. Display scaling such as 125% or 150% is handled: Capri measures the screenshot-to-screen ratio at runtime. If Windows asks whether to allow Python through the firewall, you can decline; the model server only listens on `127.0.0.1`.

**macOS.** Open **System Settings → Privacy & Security** and enable the app you start Capri from (Terminal, iTerm, or the Python binary) under:
1. **Screen Recording**: without it, screenshots come back blank and Capri tells you so instead of asking the model about a blank image.
2. **Accessibility**: needed to click and type.
3. **Input Monitoring**: needed for the global hotkey.
4. **Microphone**: needed for the mic button.

Quit and restart Capri after changing these.

**Linux.** Use an **X11 (Xorg) session**: on the login screen, pick "Ubuntu on Xorg" or similar. Wayland blocks global hotkeys, screenshots and synthetic clicks; Capri detects it, explains this, and keeps the tray icon working. The microphone needs PortAudio: `sudo apt install libportaudio2`. A transparent pop-up needs a compositor; without one Capri uses an opaque panel. On stock GNOME, install the AppIndicator extension for a tray icon, or use `python -m assistant.app --show`.

---

## 9. Troubleshooting

**First, run the doctor.** It checks Python, packages, llama-server, model files, the port, the display server, screen capture, clicking, the tray and the microphone, and prints PASS, WARN or FAIL with a fix for each:

```bash
python scripts/doctor.py           # quick
python scripts/doctor.py --deep    # also verifies model checksums and runs the VisionPsy2 self-test
```

App errors and warnings go to `logs/app.log` (never screenshots). Model server output goes to `logs/server_*.log`.

| What you see | Cause | Fix |
|---|---|---|
| `The model files are missing or incomplete.` | Setup didn't finish downloading | Run setup again; it resumes |
| `The llama.cpp server program is not installed.` | Step 4 of setup failed | Run setup again. If no prebuilt build exists for your CPU, build llama.cpp `b11938` yourself and put `llama-server` in `vendor/llama.cpp/` |
| `The model server port is used by another program.` | Something else listens on port 8181 | Close it, or set `CAPRI_VISION_PORT` (and `CAPRI_PLANNER_PORT`) to a free port |
| `The model server took too long to load.` | Very slow disk or CPU, or low RAM | Close heavy apps, or raise `CAPRI_SERVER_TIMEOUT` (seconds, default 180) |
| `The model took too long to answer.` | Big images on a slow CPU | Try again, use circle-to-search on a smaller area, or raise `CAPRI_VISION_TIMEOUT` (default 240) |
| `The model ran out of memory.` | Not enough free RAM | Close apps, or send fewer PDF pages at once |
| `The screenshot came back blank.` | macOS Screen Recording permission is missing | See [§8](#8-permissions-per-os) |
| `Wayland blocks screenshots, clicks and global hotkeys.` | Linux Wayland session | Log in with an X11 session |
| `Could not register the hotkey …` | Another app owns the combination | Tray menu → *Change hotkey…* |
| Mic button says the voice model is missing | Setup ran with `--skip-voice`, or the download failed | Run setup again without `--skip-voice` |
| Mic button says no microphone was found | No input device, or permission denied | Plug one in or grant Microphone permission. Typing still works |
| `Python … is too old` | Python older than 3.10 | Install a newer Python from python.org |
| `Package installation failed.` | Network problem during pip install | Run setup again. If only faster-whisper/av failed, everything except voice still works |
| `./start.sh: Permission denied` or nothing happens on double-click | Executable bit lost in a zip | `chmod +x start.sh start.command` |
| `bad interpreter: /bin/bash^M` | Windows line endings | Re-download the project; `.gitattributes` keeps these files LF |
| Benchmark page opens as a normal browser tab | Neither Edge nor Chrome was found, so your default browser was used | Install Edge or Chrome, or set `CAPRI_BROWSER` to the path of a Chromium-based browser |
| Benchmark run marked `invalid` | The page never loaded, so the click log has no page-load entry | Check the browser opens; rerun |
| `The run was stopped by the user or the failsafe.` | Mouse moved into a corner, or Esc/Ctrl+Alt+Esc | Intended. Nothing else is clicked |

**Expected time for each step** on a 4-core laptop CPU without a GPU:

| Step | Time |
|---|---|
| Setup, packages | 2 to 5 min |
| Setup, downloads (about 2 GB with planner and voice) | depends on your connection: about 3 min at 100 Mbit/s, much longer on slow links |
| Self-test | 10 to 30 s |
| App start until "ready" | 5 to 30 s |
| Question about the full screen | about 20 s |
| Question about a circled area | about as long as a full-screen question, because the full screen goes along as context. With `send_full_screen_with_selection` set to `false`, small crops answer much faster |
| Question about a 2-page PDF | about 1 min |
| Agent: one goal on the mock app | 30 to 40 s |
| Full benchmark (5 scenarios) | about 4 min |

---

## 10. Rules followed

- **VisionPsy2 does all the screen reading.** The planner only gets text. OpenCV only proposes rectangles.
- **Fictional data only.** "Tallyfern", "Northwind Traders" and every invoice in the mock app are invented. The page says so.
- **No fixed coordinates.** Every click goes to the centre of a box OpenCV found on the current screenshot, after VisionPsy2 picked it. `agent/` and `core/` contain no positions and no page text.
- **No hidden page data.** The agent never reads the DOM, the accessibility tree or the page source. It works from screenshots only.
- **The checker is separate.** `checker/` imports nothing from `agent/`, `core/` or `assistant/`. The agent never learns where the click log is. `scripts/check_separation.py` enforces both directions, and the benchmark refuses to start if it fails.
- **Offline.** After setup, nothing goes over the network. The model servers listen on `127.0.0.1` only. There is no cloud planner.
- **Honest logs.** Every re-ask and correction is recorded in `corrections.json` and shown in `RESULTS.md`. A failed development run is kept with an explanation in [runs/20261226-181355/original/NOTE.md](runs/20261226-181355/original/NOTE.md).

---

## 11. Known limits

- **Tested on Windows 11 only.** The macOS and Linux code paths (permissions messages, Wayland detection, launchers, shortcuts, venv paths) are written but have not yet been run on those systems. Reports from testers will go into the troubleshooting table.
- **`--headless` is not implemented.** The flag prints a message and exits. All reported numbers come from the real, visible screen.
- **Speed.** Everything runs on the CPU. A full-screen question takes about 20 s because the screenshot becomes about 1,500 image tokens. Agent runs take 30 to 40 s, mostly for about 28 small VisionPsy2 questions.
- **The planner model is optional.** The official benchmark numbers in [RESULTS.md](RESULTS.md) say which planner they used.
- **Focus.** If another window jumps in front during an agent run, Capri skips the click and looks again. It doesn't bring the target window back to the front.
- **Borderless items** (desktop icons, flat toolbar icons). When no outlined box shows the label, a tiling fallback runs: VisionPsy2 checks 9 overlapping tiles, OpenCV proposes borderless items only inside the tiles where it said yes, and those go through the normal label scan and checks. The fallback is covered by tests on a synthetic desktop with a scripted stand-in for the model, but it hasn't been measured on a real desktop. It adds about 9 extra VisionPsy2 questions. Agent mode supports double-click ("open Recycle Bin") and right-click. For those, the check after acting asks VisionPsy2 whether the item opened or a menu appeared.
- **Agent goals** must name the button text and the item, as in *"Approve invoice INV-1042 for Northwind Traders"* or *"click Export CSV"*. The rule-based planner doesn't plan multi-screen workflows.
- **`.docx`** needs LibreOffice installed.

---

The build brief this project follows is in [agent.md](agent.md).
