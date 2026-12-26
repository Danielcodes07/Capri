"""Setup self-test: start VisionPsy2, ask it to read a generated image, stop it.

Exit 0 only if the server starts and the answer contains the expected text.
Run inside the project's virtual environment (setup.py does this).
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from core import model_server  # noqa: E402
from core.errors import CapriError  # noqa: E402
from core.vision_client import GRAMMAR_NUMBER, VisionClient  # noqa: E402

EXPECTED = "47"


def test_image() -> Image.Image:
    image = Image.new("RGB", (480, 200), (245, 247, 250))
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.load_default(size=72)
    except TypeError:
        font = ImageFont.load_default()
    draw.rectangle([20, 20, 460, 180], outline=(30, 60, 90), width=4)
    draw.text((150, 55), EXPECTED, fill=(20, 30, 40), font=font)
    return image


def main() -> int:
    server = model_server.ManagedServer(model_server.vision_spec())
    started = time.monotonic()
    try:
        server.ensure_running()
        print(f"  VisionPsy2 server ready in {time.monotonic() - started:.0f}s")
        answer = VisionClient().ask([test_image()], "What number is written in the box? Answer with digits only.",
                                    max_tokens=4, grammar=GRAMMAR_NUMBER)
        print(f"  asked it to read a test image: answered {answer.text!r} in {answer.seconds}s (expected {EXPECTED!r})")
        return 0 if answer.text.strip() == EXPECTED else 1
    except CapriError as error:
        print(f"  self-test failed: {error}")
        if server.log_path and server.log_path.exists():
            tail = server.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-20:]
            print("  last lines of the model server log:\n    " + "\n    ".join(tail))
        return 1
    finally:
        server.stop()


if __name__ == "__main__":
    sys.exit(main())
