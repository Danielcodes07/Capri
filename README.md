# Capri

A screen assistant that runs entirely on your own computer. Press a hotkey, then ask about anything on your screen or tell it what to do, in the same box. VisionPsy2 does all the screen reading, offline.

Benchmark results: [RESULTS.md](RESULTS.md)

## Requirements

- Windows 10 or 11 (Capri is built for Windows only)
- Python 3.10 or newer
- 8 GB RAM and 4 GB free disk space
- Internet for the first setup only

## Setup

1. Download or clone the project and open a terminal in the project folder.
2. Install [Python](https://www.python.org/downloads/) if you don't have it, and tick *"Add python.exe to PATH"* in the installer.
3. Run setup:

   ```
   py scripts\setup.py
   ```

Setup creates a virtual environment, installs the packages, downloads llama.cpp and the models (about 2 GB), runs a quick self-test, and offers to create a desktop shortcut. It ends with **`Capri is ready.`**

If a download is interrupted, run setup again; it resumes and skips anything already verified. Optional flags:

| Flag | Effect |
|---|---|
| `--skip-planner` | Skip the 1.3 GB planner model. It is only used for agent requests the built-in rules can't read ("check my email", "the program I use for budgets"); without it, Capri asks you to rephrase those |
| `--skip-voice` | Skip the speech-to-text model |
| `--check-only` | Verify the install without changing anything |
| `--force` | Redo everything |
| `--create-shortcut` / `--no-shortcut` | Answer the shortcut question in advance |

## Starting Capri

Double-click the **Capri** desktop shortcut or `start.bat`, or run `.venv\Scripts\pythonw -m assistant.app --show` from the project folder.

Capri starts without a terminal window and opens its pop-up straight away; after that it waits in the tray. To make the shortcut later, run `py scripts\setup.py --create-shortcut`.

## Using Capri

Press **Ctrl+Shift+Space** and type into the one box: ask a question, or say what you want done, in everyday words. Press **Enter** to send. Capri works out which it is:

- **Questions and requests for words** ("what does this error mean?", "summarise this page", "write a reply to this email") are answered from your screen, or from the file you attached.
- **Things to do on the computer** ("open Word", "click Downloads") are carried out.

**Questions the screen can't answer.** If you ask something that needs the internet, like what a word means, what an app does or who runs a company, and Capri can't tell from the screen, it opens a Google search for it in your default browser. When the question only points at something ("what does this word mean?"), VisionPsy2 first reads which word or name you mean; circling it makes that reliable. Only the search words go online. Turn this off with `web_search_fallback` (see Settings).

**What can Capri do?** Ask "what can you do?" or "help" for a short guide with examples.

**Follow-up questions** work too ("and the second one?", "when is it due?"): Capri remembers your last few questions and answers. It forgets them after 10 minutes without a question, or when you attach a different file or area, and never saves them to disk.

Capri starts reading the screen as soon as the pop-up opens, so answers usually start right away. The text box grows as you type. Press **Esc** or the stop button to stop an answer or an action, then send something else straight away. Press **Esc**, the **✕**, or the hotkey again to close the pop-up.

**Circle to search.** Click the circle button and draw around part of the screen to ask about just that area. Click the ✕ on the "Using:" label to go back to the full screen.

**Voice.** Click the mic and speak. Recording stops when you pause, and your words appear in the input box. Capri expects English; for another language, set `voice_language` (see Settings).

**Images and PDFs.** Click **+**, drag a file onto the pop-up, or paste an image with Ctrl+V. For a PDF with selectable text, Capri reads the text of its first pages (up to about 12,000 characters); for a scanned PDF it reads the first 3 pages as images. The label shows which pages are included.

**Doing things.** Capri picks the quickest sure way: apps, folders and websites open directly, and only things that must be found on screen are looked for by VisionPsy2.

| You can say | What happens |
|---|---|
| `open Word`, `open my Downloads`, `open the Recycle Bin`, `open budget.xlsx` | Opens it directly (or switches to it if it's already open). Capri checks your installed apps, then the files and shortcuts on your desktop, by name; only if neither has it does it look on the screen, which is slower |
| `go to youtube.com`, `open github.com in Chrome` | Opens the address in your browser (http and https only) |
| `search YouTube for lo-fi music`, `google best laptops 2026`, `play bohemian rhapsody` | Opens the search results directly |
| `click Submit`, `Approve invoice INV-1042 for Northwind Traders` | Finds it on screen and clicks it |
| `press enter`, `save`, `undo`, `open a new tab`, `go back`, `refresh the page` | Presses Enter, Tab, arrow keys or an everyday shortcut |
| `scroll down`, `scroll to the bottom` | Scrolls the window you're working in |
| `close Notepad`, `minimise Chrome`, `switch to Excel`, `show the desktop` | Acts on that window |

- Steps can be chained, up to 6: `open File Explorer, then click Downloads`. Capri merges steps where it can, for example opening a site and searching it.
- Requests the rules can't read ("check my email") are split into steps by the planner model, then checked by the same rules. If there's nothing to do on the computer, Capri answers instead.
- It doesn't type text, drag, shut down the computer, or press keys that close, lock or delete things (Alt+F4, Delete, Esc). If you ask, it says so and suggests something it can do, such as clicking the box so you can type in it.
- **Asking first** (default): before each action, Capri describes it, outlines the element when it has one, and waits: **Enter** approves, **Esc** cancels. No answer within 30 seconds cancels it.
- **Full control:** turn on the **Full control** switch at the top of the pop-up (or use the tray menu). Capri then acts without asking, **except** for sign-ins, passwords, payments, sending or posting, and deleting or installing, which always ask.
- It stops instead of guessing when the target is missing, appears more than once, or an action can't be confirmed.
- **Emergency stop:** Esc, the stop button, **Ctrl+Alt+Esc**, or move the mouse into a screen corner. The text box is ready for a new request at once.

Screenshots taken while Capri acts stay on your computer in `runs/live/`. Delete them with `python scripts/clear_live.py`.

## Settings

Settings live in `config/settings.json`. Some can also be changed from the tray menu.

| Setting | Default | Meaning |
|---|---|---|
| `hotkey` | `<ctrl>+<shift>+<space>` | Opens the pop-up (also in the tray menu: *Change hotkey…*) |
| `stop_hotkey` | `<ctrl>+<alt>+<esc>` | Stops whatever Capri is doing |
| `edge_pulse` | `true` | Glow around the screen edges when the pop-up opens |
| `liquid_glass` | `true` | Pop-up background bends the screen behind it like water; `false` uses a plain dark panel |
| `web_search_fallback` | `true` | Search the web in your browser when a question needs facts the screen doesn't show |
| `voice_language` | `en` | The language you speak to the mic in, as a two-letter code (`fr`, `es`, …), or `auto` to detect it each time |
| `agent_confirm` | `every_step` | `every_step`, or `full_control` (sign-ins, passwords, payments, sending and deleting always ask) |
| `agent_save_screenshots` | `true` | Keep the screenshots taken while Capri acts, in `runs/live/` |
| `send_full_screen_with_selection` | `true` | Send the full screen along with a circled area |

Drag the pop-up by its top bar. Double-click the bar to put it back at the bottom centre.

## Permissions

Nothing extra is needed. Display scaling is handled automatically. For voice, allow desktop apps to use the microphone in *Settings → Privacy & security → Microphone*. Windows doesn't let normal apps click into windows that run as administrator; run Capri as administrator if you need that.

## Running the benchmark

The benchmark opens a browser window with a fictional invoice app and runs the agent on 5 scenarios: 3 layouts to complete, and 2 where it must stop. Don't touch the mouse or keyboard while it runs (about 4 minutes).

```
.venv\Scripts\python scripts\run_benchmark.py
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
| Blank screenshot | A protected window (video player, sign-in prompt) can hide the screen; close or move it and try again |
| Hotkey doesn't work | Another app may use it; change it from the tray menu |
