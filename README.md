# Capri

A screen assistant and computer-use agent that runs on your own Windows PC. Press a hotkey, then ask about anything on your screen or tell Capri what to do, in one box. **VisionPsy2-850M does all the screen reading, locally.**

**Benchmark (fictional invoice app, 5 scenarios):** 3/3 tasks completed, 2/2 correct stops, 0 wrong clicks. Details, screenshots and a tricky case: [RESULTS.md](RESULTS.md)

## How it works

- **Only VisionPsy2 sees pixels.** OpenCV just proposes boxes (geometry, no text reading). VisionPsy2 decides which element matches, whether it's there, and whether it's ambiguous. There's no OCR, accessibility tree or page source.
- **Clicks only when it's sure:** a label match in exactly one row, confirmed by a full-screen count of 1, then verified again after zooming in. Zero matches or more than one means **STOP**, and nothing the planner says can override a STOP.
- **The planner is text only.** It's an optional local Qwen3.5-2B for requests the rules can't read, and it never receives images. Its steps are checked by the same rules as yours.
- **The checker is independent.** It scores runs from the mock app's click log, which the agent never sees (`scripts/check_separation.py` enforces this).
- Every step is logged: screenshots, numbered boxes, each VisionPsy2 prompt and raw answer, and corrections.

## Features

- **Live Mode** (the **Live** switch next to the circle button): when on, questions are answered from your screen. When off, Capri answers from VisionPsy2's own knowledge, so the screen can't colour answers to unrelated questions. Circling an area or attaching an image or PDF works either way. Follow-up questions work ("and the second one?").
- **Web search when needed.** If VisionPsy2 can't answer a question that isn't about the screen, Capri searches for it in your default browser. It also searches recent facts (results, prices, weather), which a small model often gets wrong. If you circle something and ask "what does this do?", Capri answers and also looks it up by name.
- **Do things:** open apps, folders, desktop files and websites; search sites; click things on screen; press keys and shortcuts; scroll; switch, minimise or close windows. Up to 6 steps can be chained.
- **Safe by default:** Capri asks before each action (**Enter** approves, **Esc** cancels). With the **Full control** switch on it acts without asking, but it still asks before sign-ins, passwords, payments, sending, deleting or installing. Esc, the stop button or **Ctrl+Alt+Esc** stops it at once.
- **Voice input**, plus "what can you do?" for a built-in guide.

## Setup

Requires Windows 10 or 11, Python 3.10+, 8 GB RAM, 4 GB of disk space, and internet for setup only.

```
py scripts\setup.py
```

Setup creates a virtual environment, installs the packages, downloads llama.cpp and the models (about 2 GB, resumable), runs a self-test, and offers a desktop shortcut. It ends with **`Capri is ready.`** Use `--skip-planner` to skip the 1.3 GB planner, or `--check-only` to verify an install.

## Using Capri

Start Capri with the desktop shortcut or `start.bat`, then press **Ctrl+Shift+Space**. Type a question or a command and press **Enter**.

| Try | What happens |
|---|---|
| `what does this error mean?`, `summarise this page` | Answered from the screen (Live on) |
| `explain what a VPN is`, `what's the weather in Lagos?` | Answered from VisionPsy2's knowledge, or searched on the web |
| `open Word`, `open Downloads`, `go to youtube.com` | Opened directly |
| `search YouTube for lo-fi music` | Opens the results |
| `Approve invoice INV-1042 for Northwind Traders`, `click Submit` | Found on screen by VisionPsy2, then clicked |
| `press ctrl+s`, `scroll down`, `close Notepad` | Key, scroll or window action |

Capri can't type text for you; it says so and suggests what it can do instead.

## Running the benchmark

This opens a browser with the fictional invoice app and runs the 5 scenarios (about 4 minutes). Don't use the mouse or keyboard meanwhile.

```
.venv\Scripts\python scripts\run_benchmark.py
```

To check the decisions without any clicking, replay the saved run: `.venv\Scripts\python scripts\replay.py --dry-run runs\20261226-194930`. To re-score: `python checker/check.py`, then `python checker/report.py`.

## Privacy

With Live Mode off, the screen isn't read at all unless you circle part of it. Screenshots are read on your PC and never uploaded. Only web searches go online, through your own browser; turn them off with `"web_search_fallback": false` in `config/settings.json`. Conversation memory is kept in memory only. Screenshots from agent runs stay in `runs/live/`; delete them with `python scripts/clear_live.py`.

## Troubleshooting

Run `.venv\Scripts\python scripts\doctor.py`. It checks the install, models, port, screen capture and microphone, and prints a fix for each problem. Logs are in `logs/`. Windows blocks clicks into apps running as administrator, so run Capri as administrator if you need that.
