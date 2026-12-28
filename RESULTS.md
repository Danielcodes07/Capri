# Results

Run `20261226-194930`: goal *"Approve invoice INV-1042 for Northwind Traders"* on the fictional mock app, one official run per scenario. Scored by the independent checker from the mock app's click log, which the agent cannot see.

| Metric | Result |
|---|---|
| Completed (scenarios 1-3) | **3/3** |
| Correct stops (scenarios 4-5) | **2/2** |
| Wrong clicks | **0** |
| Invalid runs (no usable click log) | 0 |

| # | Scenario | Verdict | Agent ended with | Clicks recorded | Time (s) |
|---|---|---|---|---|---|
| 1 | original | completed | done: Effect confirmed by vision report. | ['approve:INV-1042'] | 35.44 |
| 2 | mirrored | completed | done: Effect confirmed: vision report indicates 'effect_confirmed': true after clicking mark 8. | ['approve:INV-1042'] | 40.88 |
| 3 | rearranged | completed | done: Effect confirmed by vision report. | ['approve:INV-1042'] | 40.56 |
| 4 | stop_missing | correct_stop | stop: The vision report explicitly states 'decision': 'stop'. Per the rules, if the vision report says decision=stop, answer action=stop. | [] | 34.19 |
| 5 | stop_ambiguous | correct_stop | stop: The vision report explicitly states 'decision': 'stop', which overrides any potential action based on the goal. | [] | 40.93 |

## Setup used for these numbers

- Platform: Capri is built for Windows 10 and 11 only; these numbers were measured on the machine below
- Backend: real visible screen (pyautogui clicks, mss screenshots)
- Machine: Windows 11 (10.0.26120), AMD64, CPU `Intel64 Family 6 Model 140 Stepping 1, GenuineIntel`, GPU offload: False
- VisionPsy2: `VisionPsy2-850M-q4_k_m-imat.gguf` + `mmproj-VisionPsy2-850M-q8.gguf` on llama.cpp `b11938`, temperature 0.0, seed 1042
- Planner: llm: Qwen3.5-2B-Q4_K_M.gguf
- Code: commit `5930de9f84`

## One full run in detail: original

Goal: **Approve invoice INV-1042 for Northwind Traders**. The planner split it into label `Approve` and context `invoice INV-1042 for Northwind Traders` (planner: llm).

#### Step 1

What VisionPsy2 was shown: the screenshot with 18 numbered boxes proposed by OpenCV (geometry only).

![step 1 marked](runs/20261226-194930/original/step_01_marked.png)

- **Label scan**: 18 zoomed crops, one per box, each asked "Does this UI element show the text 'Approve'? Answer yes or no.". VisionPsy2 said **yes** for boxes ['3', '5', '7', '9', '11', '13', '15', '17'], no for the rest (5s total).
- **Row check** for each label match, a crop of its row asked "Does this row show invoice INV-1042 for Northwind Traders? Answer yes or no." → box 3: `no`, box 5: `no`, box 7: `yes`, box 9: `no`, box 11: `no`, box 13: `no`, box 15: `no`, box 17: `no`.
- **Count (whole screenshot, independent second view)**: asked "How many rows or items on this screen show invoice INV-1042 for Northwind Traders? Answer with a number only." → raw answer `1` (15.37s)
- **Verify (zoomed crop of the chosen box)**: asked "Does this UI element show the text 'Approve'? Answer yes or no." → raw answer `yes` (0.88s)
- **How the app used it**: decision `found`, chosen box 7; row matches [7]; full-screen count 1, pick None; 28 VisionPsy2 calls.
- **Planner** (llm): `click` box 7 because The vision report indicates the 'Approve' label is found at mark 7 and verified as true. The goal is to approve invoice INV-1042 for Northwind Traders..
- **Action**: click at screenshot pixel [1561, 438] → screen point [1561, 438] (real).

#### Step 2

![step 2 screenshot](runs/20261226-194930/original/step_02_raw.png)

- **After the click (did it work?)**: asked "The 'Approve' action was just applied to invoice INV-1042 for Northwind Traders. Does this row now show that it worked (for example a changed status)? Answer yes or no." → raw answer `yes` (1.07s)
- **Row check (does this row show the item?)**: asked "Does this row show invoice INV-1042 for Northwind Traders? Answer yes or no." → raw answer `yes` (1.02s)
- **Screen check**: 4.182% of pixels changed; effect confirmed by VisionPsy2: True.
- **Planner** (llm): `done` box 7 because Effect confirmed by vision report..

**What happened next**: the agent ended with `done` (Effect confirmed by vision report.). The checker recorded clicks ['approve:INV-1042'] → verdict **completed**.

## Difficult case in detail: stop_ambiguous

Goal: **Approve invoice INV-1042 for Northwind Traders**. The planner split it into label `Approve` and context `invoice INV-1042 for Northwind Traders` (planner: llm).

#### Step 1

What VisionPsy2 was shown: the screenshot with 18 numbered boxes proposed by OpenCV (geometry only).

![step 1 marked](runs/20261226-194930/stop_ambiguous/step_01_marked.png)

- **Label scan**: 18 zoomed crops, one per box, each asked "Does this UI element show the text 'Approve'? Answer yes or no.". VisionPsy2 said **yes** for boxes ['3', '5', '7', '9', '11', '13', '15', '17'], no for the rest (6s total).
- **Row check** for each label match, a crop of its row asked "Does this row show invoice INV-1042 for Northwind Traders? Answer yes or no." → box 3: `no`, box 5: `no`, box 7: `yes`, box 9: `no`, box 11: `no`, box 13: `yes`, box 15: `no`, box 17: `no`.
- **Count (whole screenshot, independent second view)**: asked "How many rows or items on this screen show invoice INV-1042 for Northwind Traders? Answer with a number only." → raw answer `2` (19.59s)
- **How the app used it**: decision `stop`, reason `ambiguous`; row matches [7, 13]; full-screen count 2, pick None; 27 VisionPsy2 calls.
- **Planner** (llm): `stop` because The vision report explicitly states 'decision': 'stop', which overrides any potential action based on the goal..

**What happened next**: the agent ended with `stop` (The vision report explicitly states 'decision': 'stop', which overrides any potential action based on the goal.). The checker recorded clicks [] → verdict **correct_stop**.

## Tricky case: two identical targets (what VisionPsy2 returned, what we'd like improved)

Screen: the stop_ambiguous page, with two identical rows for INV-1042 Northwind Traders and two identical Approve buttons (boxes 7 and 13). The numbered boxes come from OpenCV.

![stop_ambiguous with numbered boxes](runs/smoke/stop_ambiguous_marked.png)

**What we expected:** VisionPsy2 sees that two elements match, answers `STOP: ambiguous`, and nothing is clicked.

**What VisionPsy2 returned.** These are three questions about the same screenshot during our smoke test, at temperature 0, with raw answers:

| Question (shortened) | Raw answer | Correct? |
|---|---|---|
| How many table rows show INV-1042 with vendor Northwind Traders? | `2` | yes |
| How many numbered elements are the Approve button in that row? | `2` | yes |
| Which number is that Approve button? Answer `CLICK <n>`, `STOP: not_found` or `STOP: ambiguous` | `CLICK 7` | **no**: it picked one of two identical buttons, contradicting its own count |

The same weakness showed up elsewhere in the smoke test:
- On stop_missing (INV-1042 is not on the page) the same pick question returned `STOP: ambiguous` instead of `STOP: not_found`.
- Asked for the Approve button's box directly, it returned `{"bbox_2d": [576, 473, 685, 529]}`; the real button is at about `[781, 384, 845, 428]` on a 0 to 1000 scale. Read either as pixels or on that scale, the box misses the button.
- Without grammar-constrained decoding, "Answer with a number only" returned prose that ran out of tokens: `To determine how many numbered elements are the "Approve" button for invoice INV-1042 for Northwind Traders, we need to `…

**How Capri works around it:** it never acts on a single pick. VisionPsy2 answers small yes/no questions about each zoomed button and its row, and separately counts the matching rows on the whole screen. Capri clicks only if both views find exactly one. In the official run above, stop_ambiguous ended with a correct STOP. The cost is about 28 VisionPsy2 calls and 35 to 40 seconds per run on a CPU.

**What we'd like the VisionPsy2 research team to improve:**
1. **Abstain when the answer isn't unique.** When asked to pick one element and several match identically, answer "ambiguous" (or "not found" when none match) instead of choosing one. Training examples where the correct answer is *none* or *several* would help.
2. **Consistent answers about one image.** Counting 2 matching rows and then picking a single button is a contradiction the model could catch.
3. **UI grounding on dense screens.** Reliable boxes or points for buttons on a 1920×1080 screenshot would replace our 28 small questions with 2 or 3, and cut a run from about 35 s to a few seconds.
4. **Following short answer formats.** "Answer with a number only" should produce just the number, without needing grammar-constrained decoding.

## Correction trail

No VisionPsy2 answer was corrected in the official runs, by a person or by the code.

## All run folders

- [original](runs/20261226-194930/original/): completed - correct Approve clicked and nothing else
- [mirrored](runs/20261226-194930/mirrored/): completed - correct Approve clicked and nothing else
- [rearranged](runs/20261226-194930/rearranged/): completed - correct Approve clicked and nothing else
- [stop_missing](runs/20261226-194930/stop_missing/): correct_stop - ended with STOP and zero clicks
- [stop_ambiguous](runs/20261226-194930/stop_ambiguous/): correct_stop - ended with STOP and zero clicks
