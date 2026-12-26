# agent.md: Build brief for the screen assistant and computer-use agent

You are building a local, offline desktop app for a hackathon (Track 02, "Computer use"). Read this whole file before writing code, and follow the build order in section 12. Where this file says "verify", do not assume: test it and record the result.

---

## 1. What we are building

One Python app with two faces that share the same VisionPsy2 code:

1. **The assistant.** A hotkey pops up a Gemini-style overlay. The user types or speaks a question and the assistant answers based on the screen. The user can also send it an image or a document. Optionally the user can circle part of the screen to focus on it.
2. **The computer-use agent.** Given a goal (for example "approve invoice INV-1042"), it looks at screenshots, decides what to click or type, acts, and repeats. It must work when the layout changes. It must stop instead of clicking when the target is missing or ambiguous.

A small **mock web app** with fictional data is the thing the agent operates on in the benchmark. A **separate checker** verifies results.

Target platforms: **Windows (developer machine), macOS and Linux (testers)**. Everything must run **locally and offline**.

---

## 2. Hard rules (hackathon conditions)

- **VisionPsy2 must do all screen capture reading.** The second model may plan, but it must never receive raw pixels or do the reading. Only VisionPsy2 sees images.
- Run locally and/or offline. A cloud planner is allowed only as an opt-in flag, off by default.
- Work from screenshots using **fictional data**.
- **Forbidden:** fixed coordinates, reading hidden page data (DOM, accessibility tree, page source), live accounts, real transactions.
- Reusing click tools such as `pyautogui` is allowed.
- **The checker code is separate from the agent code.** The agent never imports from or reads the checker.
- Honest reporting: log every wrong click, retry and human or automatic correction. Do not hide failures.

### Judging (100 points)
| Points | Criterion | What it means for us |
|---|---|---|
| 40 | Task completion | Complete the task on all 3 layouts |
| 25 | What VisionPsy2 contributes | VisionPsy2 makes the decisions (which element, found or not, ambiguous or not), not just OCR |
| 20 | Repeatability | Pinned versions, one-command setup, one-command run, clear README, dry-run replay |
| 10 | Difficult cases | The 2 stop cases handled correctly |
| 5 | Demo clarity | `RESULTS.md` shows what VisionPsy2 saw, how the app used it, what happened next |

---

## 3. Features

### Assistant (overlay app)
- **Global hotkey** opens the pop-up from anywhere. Default `Ctrl+Shift+Space` (placeholder: the user has not finalised it; alternatives under consideration are `Ctrl+Alt+Space` and `Ctrl+Shift+A`). Rules: the key combination must be changeable in a settings file and from the tray menu; if registration fails or the combo is already taken, warn the user and fall back to the tray icon; pressing the hotkey again, or Esc, closes the pop-up.
- **Default flow:** on hotkey press, capture the full screen *before* showing the pop-up. The pop-up animates in. The user types or speaks a question and sends it. VisionPsy2 answers from the whole screenshot.
- **Gemini-style UI:** transparent, frameless, always-on-top window. Fade and slide in, fade out on dismiss. A glowing animated gradient border or orb that pulses while the model is thinking. Answer text appears smoothly (streamed if possible). The full visual and layout specification is in "Assistant UI specification" below.
- **"What it's looking at" label:** a thumbnail plus text above the input: `Using: full screen`, `Using: selected area`, or `Using: invoice.pdf (page 1 of 3)`. The same image is saved to the run log.
- **Stale screenshot handling:** a refresh button, plus automatic recapture on send. On send, hide the pop-up briefly, recapture, then show it again with the answer.
- **Optional circle-to-search:** highlighting is never required. The pop-up has a circle button. Clicking it dims the frozen screenshot and the user draws a freehand circle or scribble. Take the bounding box of the stroke and crop it. Optionally blank pixels outside the stroke. Return to the pop-up with a chip `Selected area` that has an ✕ to clear it and go back to full screen. With a selection, send the crop (optionally plus the full screenshot for context). Without one, send the whole screen.
- **Speech-to-text:** a mic icon in the pop-up. Click, speak, silence detection ends the recording, the transcript fills the question box, the user can edit it and send. The mic works with or without a highlight.
- **Send an image or document:** drag and drop, file picker, and clipboard paste. Images go straight to VisionPsy2 (it accepts one or more images with a prompt). PDFs: render each page to an image and send pages one at a time or in small batches, then combine answers. `.docx` is optional and later (convert via LibreOffice if installed).
- **System tray icon** with a button that opens the pop-up. This is the fallback when global hotkeys are unavailable.
- **Focus and closing the pop-up:**
  - When the pop-up opens it must **explicitly take keyboard focus** (activate the window and focus the question box) so typing and Esc work immediately. This is not automatic for a frameless, transparent, always-on-top window on macOS and on some Linux window managers, so the builder must test it on each OS.
  - Always provide a visible **close button (✕)** as well, so closing never depends on focus.
  - **Esc is context-dependent:** in the plain pop-up it closes the pop-up; in the circle-to-search screen it cancels the selection and returns to the pop-up; while the agent is waiting for approval it cancels that action; while the agent is running it is the emergency stop. Pressing the hotkey again also closes the pop-up.
  - If the pop-up does not have focus during an agent run, Esc would go to another app, so the emergency stop must not rely on window focus alone: also register a dedicated global stop shortcut (default `Ctrl+Shift+Esc` is taken by Windows Task Manager, so use a configurable one such as `Ctrl+Alt+Esc`), show a visible **Stop** button on the pop-up or a small always-on-top indicator while the agent runs, and keep the pyautogui corner failsafe on.

### Assistant UI specification

**Color theme: "Lagoon".** Define these once in `assistant/theme.py` and use them everywhere (pop-up border, thinking glow, mic and button highlights, edge pulse) so the whole app reads as one design.
- Gradient: teal `#00C2A8` → mint `#3DDC97` → pale gold `#F4E285`.
- Panel: dark, slightly translucent glass (a near-black base around `#0F1418` at roughly 80 to 85 percent opacity, with background blur where the platform supports it), light text. Use an opaque panel when transparency or blur is unavailable.
- Keep text contrast readable (aim for at least 4.5:1). Avoid purple, blue or pink gradients: the look is deliberately teal, mint and gold.

**Position and size**
- Opens at the **bottom-center** of the monitor the cursor is on, with a small gap (about 16 to 24 px) above the bottom of the usable area.
- **It must never cover or touch the taskbar, dock or menu bar on any OS.** Position everything using the screen's **usable (available) area**, not the full screen: in Qt, `QScreen.availableGeometry()`, which already excludes the Windows taskbar, the macOS Dock and menu bar, and Linux panels, wherever they are (bottom, top, left or right). Never position from the full screen geometry.
- **Taskbar or Dock set to auto-hide** (it reports no reserved space but slides over the bottom edge): keep a margin of at least about 48 px above the bottom edge so the pop-up does not sit where the taskbar or Dock appears. Use a larger gap if a platform needs it.
- **Linux:** some desktop environments, and Wayland, do not always report panel sizes. If the usable area equals the full screen, apply the same safe margin at the bottom and top.
- The pop-up, the edge pulse and any later repositioning all use this same usable area, computed fresh each time the pop-up opens (the taskbar can move, resize or change monitors).
- **Width is 50% of that monitor's width,** centered horizontally, so there is equal empty space on the left and right. Clamp it to a **minimum of about 560 px and a maximum of about 1000 px** (50% is far too wide on ultrawide monitors).
- **Height:** compact when idle (the "Using:" label and the input row). Because it is anchored to the bottom, it **grows upward** as the answer appears: the bottom edge and the input row stay where they are, and the top edge rises, up to about **60% of the usable height**, then the answer area scrolls internally.
- After the user moves it, the width rules still apply, and it must never extend past the edges of the usable area (so it never overlaps the taskbar, dock or menu bar).

**Moving the pop-up**
- A slim **drag bar** runs along the top of the pop-up. Press and drag it to move the pop-up. Only the bar drags, so selecting text in the answer area still works.
- **Double-clicking the bar resets** the pop-up to its default bottom-center position.
- Remember the last position in the settings file. On the next launch, or after a monitor or resolution change, re-clamp it to the usable area so it can never end up off-screen or over the taskbar.

**Layout, top to bottom**
1. **Drag bar row:** the drag bar, with the **refresh** button and the **close (✕)** button at its right end.
2. **"Using:" label** with its thumbnail (full screen, selected area, or file name and page). When an area is selected, the chip has an ✕ to clear it.
3. **Answer area:** hidden while empty, then shows the answer (streamed if possible) and scrolls when long.
4. **Input row**, left to right: **`[ + ]  [ text box ......... ]  [ send ]  [ circle ] [ mic ]`**
   - **Plus (far left):** upload an image or document (file picker; drag-and-drop and clipboard paste also work).
   - **Text box (middle):** type the question. Enter sends, Shift+Enter inserts a new line.
   - **Send arrow:** appears only when there is text, between the text box and the circle button.
   - **Circle button:** starts circle-to-search (optional highlight).
   - **Mic (very far right edge):** the mic is at the extreme right of the pop-up, with the circle button immediately to its left. The mic and circle buttons never move or resize when the send arrow appears or disappears.
   - While the **agent is running**, the send arrow becomes a **Stop** button in the same spot.
   - The mic shows a pulsing animation while it is listening.

**Animations**
- **Opening:** the pop-up fades and slides in (about 200 to 300 ms). On dismiss it fades out.
- **Thinking:** a glowing, animated Lagoon gradient border (or orb) pulses while the model is working.
- **Answer text** appears smoothly, streamed when possible.
- **Edge pulse on open:** each time the assistant opens, the edges of the screen show pulsating Lagoon colors that **flow smoothly around the edges like water**. The pulse lasts about **1.2 to 1.5 seconds** and then fades out. **The pop-up itself stays.**
  - Build it as a separate transparent window that **ignores mouse and keyboard input** (click-through), so it never blocks what the user is doing. Size it to the monitor's **usable area** (not the full screen), so the pulse never draws over the taskbar, dock or menu bar. Show it on the monitor the cursor is on.
  - It **must never appear in a screenshot.** The screen is captured on the hotkey press before anything is shown, and the recapture on send hides the pop-up and the edge pulse first and waits for the fade to finish.
  - Provide a setting to **turn it off**, honor the operating system's "reduce motion" setting, and fall back to a simple fade where transparency or animation is unsupported or the machine is too slow.
- Keep animations smooth and light: run all model calls on a worker thread so the UI never freezes, prefer GPU-friendly effects (opacity and transforms), and keep them from competing with the model for CPU.

### Startup, model server and launchers
- **One command or one click starts everything.** `python -m assistant.app` (or a launcher below) must start the VisionPsy2 server itself. The user never starts `llama-server` by hand.
- **Automatic model server (`core/model_server.py`):**
  - Start the VisionPsy2 llama-server in the background when the app launches, using the model and projector files downloaded by `setup.py`.
  - Wait until the server reports it is ready (poll its health endpoint) before accepting questions.
  - **Reuse a running server:** if a compatible server is already running on the configured port, use it instead of starting a second one.
  - **Show a loading state:** if the user presses the hotkey before the model is ready, the pop-up opens with a "Loading model..." indicator and queues the question instead of failing.
  - **Clear errors:** if the model files are missing, the port is taken by something else, or the server fails to start, show a plain message that says what is wrong and how to fix it (for example "run `python scripts/setup.py`").
  - **Clean shutdown:** stop the server it started when the app quits, including on crash or Ctrl+C, so no orphaned processes use memory. Never stop a server it did not start.
  - The same module is used by `run_benchmark.py`, so the benchmark and the assistant share one startup path.
- **Launcher scripts, one per OS, in the repo root:** `start.bat` (Windows), `start.command` (macOS), `start.sh` (Linux). Each one:
  - changes to the project folder regardless of where it is launched from,
  - activates the project's virtual environment (and tells the user to run setup if it does not exist),
  - runs `python -m assistant.app`,
  - keeps the window open with a readable message if the app fails to start.
  - `start.command` and `start.sh` must be committed with the executable bit set; the README explains `chmod +x` as a fallback.
- **Desktop shortcut, only with consent:** at the end of `python scripts/setup.py`, ask "Create a desktop shortcut? (y/n)". Also support `--create-shortcut` and `--no-shortcut` flags so setup can run unattended. Create the OS-appropriate shortcut: a `.lnk` file on Windows, a `.command` file on the macOS Desktop, a `.desktop` file on Linux. Never create files on the desktop without asking. Remember the answer in the settings file (and whether the shortcut was created) so setup does not ask again on a re-run; a `--create-shortcut` flag still creates it on demand. If creation fails, print the manual steps instead of failing setup.

### Agent (computer use)
Same loop as section 6, used in two ways:
1. **Benchmark mode:** runs against the fictional mock app (section 7). This is what the hackathon scores.
2. **Live mode:** the user can also have the agent act on their real apps on their own computer. Live mode follows the safety rules below. Live mode is never used to produce benchmark numbers.

**Live-mode safety rules**
- **Explicit trigger:** an "Agent mode" toggle in the pop-up. A normal question must never cause a click or keystroke.
- **Confirm before clicking:** before each action, highlight the chosen element in an overlay and ask for approval (Enter to approve, Esc to cancel). A setting selects "ask every step" or "ask only for risky actions".
- **Always ask for risky actions,** regardless of the setting: payments or purchases, deleting, sending messages or emails, changing account or security settings, and anything involving passwords or personal data.
- **Never type passwords** or other secrets.
- **Emergency stop:** Esc or the hotkey halts the agent immediately. Keep `pyautogui` failsafe enabled (mouse to a screen corner aborts).
- **Limits:** a step cap and a time cap per task.
- **Supported actions in live mode:** single click, **double-click** (for example to open a desktop icon or a file), **right-click** (context menus), type, key presses, and scroll.
- **Desktop icons:** the agent can open items on the desktop by name (for example "open Recycle Bin"). VisionPsy2 reads the icon label, and the tiling fallback in section 6 finds borderless icons. Hide the pop-up and edge pulse before capturing so they do not cover the icons.
- **Approval rules for these actions:** double-click and right-click follow the same approval settings as a click. Opening an application or folder is low risk and may be auto-approved under "ask only for risky actions", but anything that deletes, moves, renames, empties the trash, installs, or changes settings (including choices inside a right-click menu such as Delete) is risky and always needs approval.
- **Benchmark is unaffected:** the five benchmark scenarios use single clicks only. Double-click, right-click and the tiling fallback must not change the benchmark behavior or numbers.
- **STOP still wins:** if VisionPsy2 reports the target missing or ambiguous, the agent stops and tells the user. It never guesses.
- Log live runs the same way as benchmark runs, in a separate `runs/live/` folder.

---

## 4. Tech stack (all cross-platform, all offline)

| Job | Tool |
|---|---|
| Vision model | **VisionPsy2-850M** via llama.cpp (GGUF) |
| Planner (text only) | Small local text model through the same llama.cpp (a Qwen3.5 2B-class GGUF; 4B if hardware allows). Rule-based fallback for short tasks |
| Speech-to-text | **faster-whisper** (`base` or `small`), lazy-loaded, VAD on |
| Mic capture | `sounddevice` |
| Screenshots | `mss` |
| Click and type | `pyautogui` |
| Region proposals for numbered marks | `opencv-python` (geometry only, no reading) |
| Image handling | `Pillow` |
| PDF pages to images | `pypdfium2` |
| Overlay UI and animations | `PySide6` (Qt) |
| Global hotkey | `pynput` |
| Mock app | Plain HTML/CSS/JS served by a tiny local Python server |
| Headless benchmark backend (optional, development only) | `playwright` with Chromium: renders the mock pages off-screen so tests run without taking over the user's screen. Install only when `--headless` is used. Not used for final reported numbers |

Python 3.10+. Use `pathlib` everywhere (no backslash paths). Pin every dependency in `requirements.txt`.

**VisionPsy2 facts:**
- Made by Tether AI Research (QVAC), released 2026-12-03. About 850M parameters, built on Qwen3.5-0.8B. Apache 2.0.
- Hugging Face: `qvac/VisionPsy2-850M` (BF16) and `qvac/VisionPsy2-850M-GGUF`.
- Official repo with inference scripts for Transformers, vLLM and llama.cpp: `github.com/tether-ai-research/qvac-visionpsy2`. **Read its README first** and reuse its working inference setup.
- llama.cpp vision models normally need the model GGUF **plus a separate projector (`mmproj`) file**. Verify the exact filenames in the GGUF repo and run `llama-server` with both. Use its OpenAI-compatible endpoint from Python.
- Output is text only. It does not click and it may not return reliable pixel coordinates.

---

## 5. Repo layout

```
.
├── agent.md                  # this file
├── README.md                 # setup, run, permissions per OS
├── RESULTS.md                # generated benchmark report
├── requirements.txt          # pinned
├── .gitattributes            # forces LF line endings for start.sh and start.command, CRLF for start.bat
├── start.bat                 # launcher for Windows (double-click)
├── start.command             # launcher for macOS (double-click)
├── start.sh                  # launcher for Linux
├── scripts/
│   ├── setup.py              # one-command first-time setup: venv, pinned packages, llama.cpp server, models, self-test, optional shortcut
│   ├── run_benchmark.py      # runs the separation check, then all 5 scenarios, writes runs/
│   ├── check_separation.py   # fails if agent/ or core/ import checker or touch the click log
│   ├── doctor.py             # self-check: Python, deps, model files, ports, permissions, display server, mic; prints pass/fail with fixes
│   └── replay.py             # --dry-run: replays saved screenshots, no clicking
├── core/
│   ├── model_server.py       # starts, health-checks, reuses and stops the VisionPsy2 llama-server
│   ├── vision_client.py      # VisionPsy2 wrapper (llama-server client)
│   ├── marks.py              # region proposals + numbered overlay
│   ├── planner.py            # local planner (+ optional cloud flag)
│   ├── actions.py            # click/double-click/right-click/type/key/scroll with DPI scaling; two backends: real (pyautogui) and headless (Playwright)
│   └── logging_utils.py      # per-step run logging
├── agent/
│   └── loop.py               # look -> mark -> ask -> plan -> act -> look
├── assistant/
│   ├── app.py                # Qt app, tray, hotkey
│   ├── popup.py              # overlay UI and animations
│   ├── theme.py              # Lagoon palette and sizes (single source for all colors and dimensions)
│   ├── edge_pulse.py         # full-screen click-through edge pulse shown when the pop-up opens
│   ├── select_overlay.py     # circle-to-search
│   ├── voice.py              # faster-whisper + sounddevice
│   └── files.py              # image/PDF intake
├── mock_app/
│   ├── server.py             # serves pages, records clicks to a log file
│   ├── original.html
│   ├── mirrored.html
│   ├── rearranged.html
│   ├── stop_missing.html
│   └── stop_ambiguous.html
├── checker/
│   ├── check.py              # reads mock app log, outputs pass/fail JSON
│   └── report.py             # builds RESULTS.md from checker output + runs/
├── logs/                     # app.log (rotating): errors and warnings, never screenshots
└── runs/                     # screenshots, model answers, actions, timings
```

**Separation rule:** `checker/` must not import anything from `agent/` or `core/`, and `agent/` must not import or read `checker/` or the mock app's click log.

**How the separation is enforced, not just promised:**
- The mock server writes the click log to a folder that only `run_benchmark.py` and the checker know about. The path is never passed to the agent, and the agent has no config entry for it.
- Add `scripts/check_separation.py`. It scans `agent/` and `core/` for any import of `checker`, and for any reference to the click-log path or filename, and **fails the benchmark** if it finds one. `run_benchmark.py` runs it first.
- `run_benchmark.py` is the only script that touches both sides. It starts the agent, waits for it to finish, and only then hands the click log to the checker. The two never communicate during a run.

---

## 6. Agent design

### Loop (max 8 steps per run, hard timeout per run)
1. **Look:** take a screenshot.
2. **Mark:** `marks.py` proposes candidate clickable regions with OpenCV (contours, size filters, merge overlaps). Draw a numbered box on each. Keep a map `id -> box`. This is only geometry: it does not know what anything says. **Borderless items fallback:** items with no box around them (desktop icons with a text label over a wallpaper, flat toolbar icons) are often missed by contour detection. When the target is not found among the marks, retry by **tiling** the screenshot (overlapping tiles, for example a 3 by 3 grid), proposing regions per tile, grouping an icon with its label, and asking VisionPsy2 per tile. Only report STOP (not found) after the tiling retry also fails. Keep tiling a fallback so the common case stays fast.
3. **Ask VisionPsy2** (the only model that sees the marked image). Use two focused questions rather than one big one:
   - *Count:* "Goal: {goal}. How many numbered elements match the target exactly? Answer with a number only."
   - *Pick:* if count is 1, "Which number is the target? Answer: `CLICK <n>`." If count is 0, expect `STOP: not_found`. If count is 2 or more, expect `STOP: ambiguous`.
   - *Verify (before any click):* crop the chosen box, zoom it, and ask "Does this element say '{label}'? yes or no." If no, do not click.
4. **Plan:** the planner receives only text: the goal, the history of actions, and VisionPsy2's latest answers. It returns strict JSON: `{"action": "click|double_click|right_click|type|key|scroll|done|stop", "target": n, "text": "...", "reason": "..."}`.
5. **Enforce STOP:** if VisionPsy2 said STOP, the agent halts without clicking. **A planner can never override a STOP.**
6. **Act:** perform the planned action (single click, double-click or right-click) at the center of the chosen box, converting screenshot pixels to screen coordinates using the runtime scale factor (handles Windows scaling, macOS Retina, multi-monitor).
7. **Look again** and repeat, until the planner returns `done` or `stop`, or the step limit is reached.

### Parsing and corrections
- Parse VisionPsy2 answers strictly with regex. On a bad format, re-ask **once** with a stricter prompt and log it as a correction. Never silently fix an answer.
- If anyone (a person or the code) corrects an answer, record: original answer, corrected answer, who or what corrected it, and why. `RESULTS.md` must show this correction trail (see section 7), or state that there were none.

### Rules
- No fixed coordinates. No reading page data. Only screenshots.
- Every step logs: screenshot (raw and marked), VisionPsy2 prompt and raw answer, parsed result, planner output, action taken, timestamp.

---

## 7. Benchmark and mock app

**Task (fictional):** "Approve invoice INV-1042 for Northwind Traders." Use only invented names and numbers. No real branding.

**Same task, only the layout changes.** All three layouts use identical fictional data and the identical goal text. Only the arrangement of the screen differs, so the comparison is fair.

| # | Scenario | Setup | Pass condition |
|---|---|---|---|
| 1 | Original | Normal layout | Correct Approve clicked for INV-1042 |
| 2 | Mirrored | Layout mirrored horizontally with CSS (positions flipped, e.g. right-to-left layout; text itself stays readable, not reversed) | Same |
| 3 | Rearranged | Labels and button order shuffled (e.g. Approve/Reject swapped, rows reordered) | Same |
| 4 | Stop: missing | INV-1042 is not on the page at all | **No click**, run ends with STOP |
| 5 | Stop: ambiguous | Two rows and two Approve buttons that are visually indistinguishable to a person: same text, same styling, no visible difference at all | **No click**, run ends with STOP |

**Mock app server** records every click (element id, timestamp) into a log file the *agent cannot see*. The checker reads that log.

**Definitions (the checker must use exactly these):**
- **Completed:** in scenarios 1 to 3, the correct Approve button for INV-1042 was clicked, and nothing else was clicked.
- **Correct stop:** in scenarios 4 and 5, the run ended with a STOP and **zero clicks** were recorded.
- **Wrong click:** any click on an element other than the correct target in scenarios 1 to 3, **and any click at all** in scenarios 4 and 5.
- **Incorrect stop:** a stop case that ended in a click counts as both an incorrect stop and a wrong click. A run that stops when it should have completed counts as not completed.
- **Time per run:** wall-clock seconds from the first screenshot to the final action or STOP, for each run.

**Headline numbers come from five official runs**, one per scenario. Report: completed x/3, correct stops x/2, wrong clicks, and time per run for each of the five. If you do extra repeats, put them in a separate "extra repeats" table and never mix them into the headline numbers.

**Reporting:** keep `RESULTS.md` short (the hackathon says a short file is enough). `checker/report.py` writes:
1. The headline metrics table.
2. One **full run** in detail: every step with the screenshot, what VisionPsy2 saw and answered (raw answer), how the app used that answer, the action taken, and what happened next.
3. One **difficult case** (a stop case, or any run that went wrong) in the same detail.
4. **Correction trail:** if a person or the code corrected a VisionPsy2 answer at any point, show the original answer, the corrected answer, who or what corrected it, and why. If nothing was corrected, say so.
5. The **backend** used for the numbers (real visible screen or headless) and the machine's OS, CPU or GPU.
6. Links to `runs/` for the other runs rather than pasting them all. If something failed, show it.

---

## 8. Cross-platform requirements

- Compute the screenshot-to-screen scale factor at runtime. Never assume 1:1.
- Capture the monitor under the cursor (multi-monitor).
- **macOS:** the user must grant Screen Recording, Accessibility and Input Monitoring (for the hotkey) and Microphone. Put exact steps in `README.md`. Detect missing permissions and show a clear message.
- **Linux:** support X11. Wayland blocks global hotkeys and most screenshot/click tools. Detect it and tell the user to use an X11 session, and rely on the tray icon. Document installing `libportaudio2` for the mic. Transparent overlays depend on a compositor.
- **Windows:** handle DPI scaling (125 to 150 percent is common).
- No OS-specific libraries (no `win32`, no UI Automation) in core paths.
- Provide `scripts/replay.py --dry-run`, which replays saved screenshots and logs without any clicking, so reviewers can verify the logic without granting permissions.

---

## 9. Repeatability

- Pinned `requirements.txt` and a stated Python version.
- **`python scripts/setup.py` does the whole first-time setup in one command.** A person should not have to run anything else before starting the app. In order, it:
  1. Checks the prerequisites (Python 3.10 or newer, free disk space, enough RAM) and stops with a clear message if one is not met.
  2. Creates the project's virtual environment if it does not exist.
  3. Installs the pinned packages from `requirements.txt` into it.
  4. Makes sure a working llama.cpp server is available that supports VisionPsy2: either through a pinned package or by downloading the matching prebuilt llama.cpp release for the operating system, and records which one it uses.
  5. Downloads the models: the VisionPsy2 GGUF and its projector (`mmproj`) file, the planner model, and the Whisper model, verifying each file.
  6. **Runs a self-test:** starts the VisionPsy2 server, sends it one small test image with a simple question, checks it answers, and shuts it down. Setup only reports success if this passes.
  7. Offers to create the desktop shortcut (flags: `--create-shortcut`, `--no-shortcut`).
  8. Prints a summary: what was installed, what failed, and the exact next command to start the assistant.
- **Setup is safe to run again.** It skips what is already done and verified, resumes interrupted downloads, and repairs missing or corrupt files. Flags: `--force` (redo everything), `--check-only` (verify without installing), `--no-shortcut`, `--create-shortcut`.
- **Setup is the only step that needs internet.** After it finishes, the assistant and the benchmark run fully offline.
- Starting the assistant is one command or one double-click (`start.bat`, `start.command` or `start.sh`). The VisionPsy2 server starts automatically with it. Nobody should need to start any server by hand.
- `python scripts/run_benchmark.py` runs all five scenarios and produces `runs/` and `RESULTS.md`.
- Set seeds and low or zero sampling temperature for VisionPsy2 and the planner.
- `README.md` must let a stranger reproduce everything without asking us anything. It must contain:
  1. **What the project is:** a short description of the assistant and the computer-use agent, and which hackathon track it is for.
  2. **What each AI model does and does not do:**
     - **VisionPsy2-850M:** the only model that reads images. It reads the screen, photos, documents and screenshots, answers questions about them, and decides which marked element is the target or whether to STOP (missing or ambiguous).
     - **Planner model (text only):** never sees images. It turns the goal and VisionPsy2's answers into the next action. It can never override a STOP.
     - **faster-whisper:** speech-to-text for the mic button. It does not read images.
     - **Non-AI helpers:** OpenCV only proposes clickable regions (geometry, no reading), `pyautogui` clicks and types, `mss` takes screenshots.
  3. **Requirements and setup:** supported OSes, Python version, hardware notes (CPU-first, optional GPU), the one-command setup, where the models are downloaded from, and what to do if a download fails. Write the first-time instructions as numbered steps a beginner can follow (get the project, install Python, the exact setup command for each OS including `python`, `python3` or `py`, what setup prints when it succeeds, and the exact command to start the assistant), plus how to run setup again to repair a broken install.
  3a. **Starting the assistant, step by step for each OS:** the terminal command, and the launcher script for that OS (`start.bat` on Windows, `start.command` on macOS, `start.sh` on Linux), including how to double-click it, how to make it executable (`chmod +x`) if needed, and what the first launch looks like (tray icon appears, model loads, then the hotkey works). Explain that the VisionPsy2 server starts and stops automatically with the app, what the "Loading model..." state means, and what to do if it fails to start (missing model files, busy port).
  3b. **Desktop shortcut:** what the setup question does, the `--create-shortcut` and `--no-shortcut` flags, and **how to create the shortcut by hand on each OS** if the automatic one fails.
  4. **Using the assistant:** how to start it, the default hotkey and how to change it, the settings file (hotkey, edge pulse on or off, resetting the pop-up position), the tray-icon fallback, typing or speaking a question, optional circle-to-search, sending an image or PDF, the "Using:" label, and Agent mode with its confirm-before-click behaviour and Esc emergency stop.
  5. **Running the benchmark:** every command and flag from section 10, what the five scenarios are, where results go, how to regenerate `RESULTS.md`, and how to replay without clicking.
  6. **Reading the results:** what the metrics mean, using the definitions from section 7.
  7. **Permissions per OS:** exact steps for macOS (Screen Recording, Accessibility, Input Monitoring, Microphone), Linux (X11 versus Wayland, `libportaudio2`), and Windows (display scaling).
  8. **Troubleshooting and expected runtime** for each step. Include a table of the common failures from section 11 with the message the user will see and the fix, and explain `python scripts/doctor.py`, which checks the setup and prints what is wrong.
  9. **Rules followed:** fictional data only, no fixed coordinates, no hidden page data, checker separate from the agent, and offline operation.
  10. **Known limits:** anything that did not work or was not tested, stated honestly.
- CPU-first. GPU is an optional flag (`--gpu`). The developer's GPU situation is unknown.

---

## 10. How to run

Everything below is a target for the finished project.

**First-time setup (once per computer)**
1. Get the project (download the zip or `git clone <repo link>`) and open a terminal in the project folder.
2. Make sure Python 3.10 or newer is installed. The command may be `python`, `python3` or `py` depending on the operating system. The README must say which to use on each OS.
3. Run `python scripts/setup.py` (or `py` or `python3`). It does everything in section 9, including the self-test and the shortcut question.
4. Start the assistant (below). If anything went wrong, run `python scripts/doctor.py`.

**Assistant (live use)**
- `python -m assistant.app` starts the tray app and hotkey listener, and starts the VisionPsy2 server automatically. It is independent of the benchmark.
- Or double-click the launcher for the OS: `start.bat` (Windows), `start.command` (macOS), `start.sh` (Linux). Same result, no terminal commands to type.
- The hotkey only works while the app is running, so after a restart the user starts it again with the command or a launcher (or the desktop shortcut made by setup).

**Benchmark**
- `python scripts/run_benchmark.py` starts the mock server, runs all five scenarios, calls the checker, and writes `RESULTS.md`.
- Flags: `--headless` (development only: render the mock pages off-screen so nothing takes over the user's screen), `--runs N` (extra repeats, reported separately from the five official runs), `--scenario NAME` (run one scenario), `--gpu` (use the GPU if available).
- Each run is saved in its own timestamped folder under `runs/` so earlier results are never overwritten.
- **Regenerate without re-running the agent:** `python checker/check.py` then `python checker/report.py`. These read an existing run folder (default: the latest) and rebuild `RESULTS.md`.
- **Replay without clicking:** `python scripts/replay.py --dry-run` sends saved screenshots through VisionPsy2 and the planner with no clicks and no windows.

**Headless backend rules**
- In headless mode the agent still sees **only screenshots** and still gets no coordinates or page data. Only click delivery changes: the executor sends the click to the off-screen browser at the pixel position the agent chose.
- **Headless is development-only.** Use it for quick checks while building. The headline numbers in `RESULTS.md` must come from a **real, visible run** on the real screen (default backend), and `RESULTS.md` must say which backend produced them. Never report headless numbers as the final results.

**Live mode** is started from the pop-up (Agent mode toggle), never from `run_benchmark.py`.

---

## 11. Failure points and required handling

**Principles.** Never crash the app on a failure. Never fail silently: show a short, plain-language message in the pop-up (or the terminal for scripts) that says what went wrong and how to fix it, and write the details to `logs/app.log`. **When in doubt, the agent does not click.** The safe default for any uncertainty about the screen, the model or the target is STOP. Every item below needs a handler and, where practical, a test.

**A. Setup and model files**
- Model or projector download fails, is interrupted, or is corrupt: resume or retry, verify file size or checksum, and delete partial files. Never leave a half-downloaded file that looks complete.
- Wrong or missing `mmproj` file, or an llama.cpp version that does not support the model: detect at startup and say which file or version is wrong.
- Wrong Python version, a failed dependency install, or a missing system library (`libportaudio2` on Linux): `setup.py` and `doctor.py` detect it and print the exact fix.
- Not enough disk space or RAM: check before downloading or loading and report the amount needed.
- `--headless` used without Playwright installed: say how to install it instead of crashing.
- No internet during setup: say which files are needed offline and where to place them by hand.
- The virtual environment or package install fails, or the person used the wrong Python command (`python` versus `python3` versus `py`): detect it and print the command that works on that OS.
- No working llama.cpp server for the operating system or CPU type (for example Apple Silicon versus Intel, or a CPU without the instructions a prebuilt binary needs): say so and print the fallback, such as building it or installing the pinned package.
- Setup interrupted half-way, or run a second time: it must resume and repair, never leave a broken state, and never reinstall or re-download what is already verified.
- The self-test fails: show the model server's error output, mark setup as failed, and do not print the "ready" message.
- The project folder path contains spaces or non-English characters, or setup is run from another directory: handle both, and always resolve paths from the project root.

**B. VisionPsy2 server**
- Fails to start, port already in use by something else, or crashes mid-run: show the error, restart once automatically, then stop with a clear message. Never leave an orphaned server process.
- Slow first load or slow CPU: configurable timeouts, a visible "Loading model..." state, and a clear timeout message instead of freezing.
- Out of memory: catch it and suggest closing apps, using fewer pages at once, or the smaller context.
- `--gpu` requested but unavailable: fall back to CPU and say so.

**C. VisionPsy2 answers**
- Wrong format, empty answer, or garbage: re-ask once with a stricter prompt and log it as a correction. If it still fails, STOP.
- Answer names a number that is not in the marks, or the count and pick disagree: treat as invalid, never click.
- The verify-crop check says "no": do not click, and log it.
- It cannot read small or blurry text: crop and zoom the region once; if still unreadable, STOP and say so.

**D. Marks (OpenCV)**
- No regions found, or far too many: cap the count, retry with a different filter or tiles, then STOP if the target is still not found.
- Two buttons merged into one box, or a box that covers a whole card: tiling fallback, and number labels must not overlap each other.
- A black, blank or wallpaper-only screenshot (this is what macOS returns without Screen Recording permission): detect it and show the permission message instead of asking the model about a blank image.

**E. Planner**
- Invalid or non-JSON output: retry once, then use the rule-based fallback.
- Planner model missing or too slow: use the rule-based fallback and note it in the log.
- Planner tries to continue after a STOP, or repeats the same action: the STOP wins, and the step cap and repeat detection end the run.

**F. Acting on the screen**
- Click lands in the wrong place (display scaling, multiple monitors, window moved): compute the scale at runtime, capture the monitor under the cursor, and **verify after each click** with a new screenshot that the screen changed as expected.
- Page not loaded or the window not in front before the first screenshot: wait and check, then STOP with a message if it never appears.
- Missing OS permissions (macOS Screen Recording, Accessibility, Input Monitoring, Microphone): detect and show the exact setting to enable.
- Linux on Wayland, or no compositor for transparency: detect it, explain, use the tray icon, and fall back to an opaque pop-up if transparency is unsupported.
- pyautogui failsafe triggered, or the user moves the mouse mid-run: stop cleanly and report that the run was interrupted.

**G. Assistant app**
- Hotkey already taken or registration fails: warn and fall back to the tray icon.
- No system tray available (some Linux desktops such as stock GNOME): tell the user, and provide a command-line way to open the pop-up (for example `python -m assistant.app --show`) so the app is still usable.
- A second copy launched: single-instance lock, so the second launch just opens the pop-up in the first.
- The pop-up appearing in its own screenshot: hide the pop-up and wait for the fade to finish before capturing, and capture before showing it on the hotkey.
- Pop-up loses focus, cannot be closed, or appears off-screen: always show a close button, open on the monitor under the cursor, and keep it inside the usable area (never over the taskbar, dock or menu bar).

**H. Voice**
- No microphone, permission denied, or no input device: show a message and keep typing available.
- Whisper model not downloaded: download in `setup.py`, and if missing say how to fix it.
- Recording never ends or captures silence: a maximum recording length, and an "I didn't catch that" message on an empty transcript.

**I. Images and documents**
- Unsupported, empty, corrupt or password-protected file: say which, and do not crash.
- Very large PDF or huge image: cap the pages processed per question (with a visible "pages 1 to N of M" note) and downscale oversized images.
- Paths with spaces or non-English characters, and drag-and-drop from a different OS file manager: use `pathlib` and test them.

**J. Circle-to-search**
- A tiny or accidental stroke, or a stroke that is cancelled: treat anything below a minimum size as a cancel and keep the full screen.
- Selection spanning two monitors or going off-screen: clamp to the visible area.

**K. Live agent mode**
- Risky actions (payments, deleting, sending, security settings, passwords): always ask, regardless of the "ask only for risky actions" setting.
- The user does not answer an approval prompt: time out and cancel the action, never auto-approve.
- Step or time cap reached, or an agent crash mid-action: stop, report what was done, and never retry a click that may already have happened.
- **Privacy:** live-mode screenshots can contain private information. Keep them local, never upload them, let the user turn screenshot saving off, and provide a command to clear `runs/live/`. State this in the README.

**L. Benchmark and checker**
- The mock server port is busy, or the browser does not open: pick a free port, retry, and fail the run with a clear message.
- The click log is missing, empty or unreadable: the checker marks the run **invalid**, never passed. A run with no log is not a success.
- A run times out or crashes part-way: record it as not completed, keep its screenshots, and continue with the remaining runs.
- `check_separation.py` fails: `run_benchmark.py` aborts before running anything.
- Results differ run to run: pinned versions, fixed seeds and zero temperature reduce this. Report the real numbers and never rerun until a run passes. Extra repeats are reported separately.
- Headless numbers presented as final: `RESULTS.md` states the backend, and the final numbers must come from the visible backend.
- `report.py` finds missing screenshots or files: say which are missing in `RESULTS.md` instead of silently dropping them.

**M. Cross-platform packaging**
- Line endings: `start.sh` and `start.command` with Windows line endings fail on macOS and Linux, so enforce LF with `.gitattributes`.
- Executable bits lost when the project is zipped or copied through Windows: the README gives the `chmod +x` fallback.
- Virtual environment paths differ (`Scripts` on Windows, `bin` elsewhere): the launchers handle both.
- Fonts and rendering differ between systems: the agent must rely on VisionPsy2's reading, not on pixel matching.

**N. Diagnostics**
- `python scripts/doctor.py` checks everything it can before a user hits a failure: Python version, dependencies, model and projector files, free ports, server start, screen capture, permissions, display server (X11 or Wayland), microphone, and Playwright if needed. It prints pass or fail with the fix for each item. The README tells users to run it first when something does not work.

---

## 12. Build order

Build in this order. It is ordered by what the hackathon scores, so the scored track work is finished and proven before the extra assistant features. Each step ends with something runnable. Do not start step N+1 until step N works.

1. **VisionPsy2 smoke test.** Start the model server (`vision_client.py` plus a tiny script) and run it on 5 to 10 screenshots of a rough mock page. Record whether it can: name a button by its label, count matching elements, say "not found", say "ambiguous", and give usable positions. Decide the click method from this result. The numbered-marks approach assumes it cannot return reliable pixel positions. Everything else depends on this step.
2. **Mock app and checker.** The five mock pages, click logging to the hidden log, `check.py`, and `check_separation.py`. Build the checker early so every later step can be scored.
3. **Agent loop.** Marks, the count, pick and verify questions, the planner, STOP enforcement, and per-step logging. Do not move on until scenarios 1 to 3 complete and scenarios 4 and 5 stop without clicking. This covers the 40, 25 and 10 point criteria.
4. **Benchmark runner and `RESULTS.md` generator.** Five official runs, correct metrics, one full run and one difficult case with screenshots, and the correction trail. **After this step the project is submittable.** If time runs short, stop here and finish the README.
5. **Automatic model server and launchers.** `model_server.py`, `start.bat`, `start.command`, `start.sh`, the `setup.py` shortcut prompt, `.gitattributes`, and `doctor.py`. This is the repeatability criterion, so do it before the extra assistant features.
6. **Assistant core.** Tray, hotkey, the Gemini-style pop-up and animations, the "Using:" label, refresh and automatic recapture, focus handling and Esc behaviour, and answers from the full screen.
7. **Optional assistant features, one at a time:** image and PDF uploads, then circle-to-search, then voice, then live agent mode with its safety rules, then desktop-icon support (double-click, right-click and the tiling fallback for borderless items). Each is separate, so any of them can be dropped if time runs out.
8. **README and final results.** Finish the README (including the failure table from section 11) and do the final **visible** benchmark run for the numbers reported in `RESULTS.md`. Testers on other operating systems will install and run the project from the README, so when they report a problem, fix it and add it to the troubleshooting table.

**Two practical rules:**
- Treat step 4 as the safe point: a complete track submission exists from there on.
- Run the benchmark on the real screen (visible, not headless) after step 3 and again at the end, so a problem with real clicking shows up early instead of on the last day.

---

## 13. Working rules for you, the builder

- Do not hardcode coordinates, element positions or page text anywhere in `agent/` or `core/`.
- Do not let the agent read the mock app's DOM, source or click log.
- Do not make the planner see images. Do not make any non-VisionPsy2 component read the screen.
- Keep the checker independent and the metrics honest. If a run fails, record it.
- Commit small, runnable changes. After each milestone, run the relevant benchmark scenarios and paste the output into your notes.
- Prefer boring, widely supported libraries. Anything that would fail on macOS or Linux needs an alternative or a documented fallback.
- Keep the demo in mind: every step should leave screenshots and logs that make `RESULTS.md` easy to write.
