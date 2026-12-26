"""Step 1 smoke test: what can VisionPsy2 decide from screenshots of the mock app?

  --capture   open each mock layout in a visible browser and screenshot it
  --ask       run the probe questions on the saved screenshots

Writes runs/smoke/<layout>.png, <layout>_marked.png and results.json.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from PIL import Image  # noqa: E402

from core import marks, model_server  # noqa: E402
from core.screen import capture  # noqa: E402
from core.vision_client import GRAMMAR_NUMBER, GRAMMAR_PICK, GRAMMAR_YES_NO, VisionClient  # noqa: E402

OUT = ROOT / "runs" / "smoke"
LAYOUTS = ("original", "mirrored", "rearranged", "stop_missing", "stop_ambiguous")
EXPECTED_ROWS = {"original": 1, "mirrored": 1, "rearranged": 1, "stop_missing": 0, "stop_ambiguous": 2}
GOAL = "Approve invoice INV-1042 for Northwind Traders"


def do_capture() -> None:
    from browser import open_page

    OUT.mkdir(parents=True, exist_ok=True)
    server = subprocess.Popen(
        [sys.executable, str(ROOT / "mock_app" / "server.py"), "--click-log", str(ROOT / "runs" / "_scratch" / "smoke_clicks.jsonl")],
        stdout=subprocess.PIPE, text=True,
    )
    port = int(server.stdout.readline().strip().split("=")[1])
    try:
        for layout in LAYOUTS:
            window = open_page(f"http://127.0.0.1:{port}/{layout}.html")
            time.sleep(4)
            shot = capture()
            shot.image.save(OUT / f"{layout}.png")
            print(layout, shot.image.size, shot.monitor)
            window.close()
            time.sleep(1)
    finally:
        server.terminate()


def probe(client: VisionClient, images: list[Image.Image], prompt: str, max_tokens: int = 48, grammar: str | None = None) -> dict:
    answer = client.ask(images, prompt, max_tokens=max_tokens, grammar=grammar)
    print(f"    [{answer.seconds:5.1f}s, {answer.prompt_tokens} tok] {prompt[:70]!r} -> {answer.text!r}")
    return {"prompt": prompt, "answer": answer.text, "seconds": answer.seconds, "prompt_tokens": answer.prompt_tokens}


def do_ask(only: list[str]) -> None:
    server = model_server.ManagedServer(model_server.vision_spec())
    started = time.monotonic()
    server.ensure_running()
    print(f"server ready in {time.monotonic() - started:.1f}s")
    client = VisionClient()
    results: dict = {}
    for layout in only:
        image = Image.open(OUT / f"{layout}.png").convert("RGB")
        boxes = marks.propose_boxes(image)
        numbered = marks.number_boxes(boxes)
        marked = marks.draw_marks(image, numbered)
        marked.save(OUT / f"{layout}_marked.png")
        print(f"== {layout}: {len(numbered)} marks, expected INV-1042 rows = {EXPECTED_ROWS[layout]}")
        entry: dict = {"marks": [[m.id, *m.box.as_tuple()] for m in numbered], "probes": []}
        entry["probes"].append(probe(client, [image],
            "How many table rows show invoice number INV-1042 with vendor Northwind Traders? Answer with a number only.",
            grammar=GRAMMAR_NUMBER))
        entry["probes"].append(probe(client, [marked],
            f"Goal: {GOAL}. Each clickable element has a magenta box with a number tag on top of it. "
            "How many numbered elements are the Approve button in the row of invoice INV-1042 for Northwind Traders? "
            "Answer with a number only.", grammar=GRAMMAR_NUMBER))
        entry["probes"].append(probe(client, [marked],
            f"Goal: {GOAL}. Each clickable element has a magenta box with a number tag on top of it. "
            "Which number is the Approve button in the row of invoice INV-1042 for Northwind Traders? "
            "Answer exactly 'CLICK <number>', or 'STOP: not_found' if that invoice is not shown, "
            "or 'STOP: ambiguous' if more than one element matches.", grammar=GRAMMAR_PICK))
        labels = []
        for mark in numbered:
            piece = marks.crop(image, mark.box, pad=4, zoom_to=160)
            ans = client.ask([piece], "Does this UI element show the text 'Approve'? Answer yes or no.",
                             max_tokens=2, grammar=GRAMMAR_YES_NO)
            labels.append([mark.id, ans.text, ans.seconds])
        entry["label_checks"] = labels
        print("    label=Approve:", [i for i, t, _ in labels if t == "yes"],
              f"({sum(s for *_, s in labels):.0f}s total)")
        strips = []
        for mark_id in [i for i, t, _ in labels if t == "yes"]:
            box = next(m.box for m in numbered if m.id == mark_id)
            strip = marks.crop(image, marks.row_strip(image, box))
            ans = client.ask([strip], "Does this row show invoice INV-1042 for Northwind Traders? Answer yes or no.",
                             max_tokens=2, grammar=GRAMMAR_YES_NO)
            strips.append([mark_id, ans.text, ans.seconds])
        entry["row_checks"] = strips
        print("    row checks:", [(i, t) for i, t, _ in strips], f"-> matches {[i for i, t, _ in strips if t == 'yes']}")
        results[layout] = entry
    (OUT / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    server.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--ask", action="store_true")
    parser.add_argument("--layouts", nargs="*", default=list(LAYOUTS))
    args = parser.parse_args()
    if args.capture:
        do_capture()
    if args.ask:
        do_ask(args.layouts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
