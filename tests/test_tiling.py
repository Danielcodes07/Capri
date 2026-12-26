"""Tiling fallback for borderless items: geometry on a synthetic desktop, and the decision wiring with a
scripted stand-in for VisionPsy2 (it answers from the crop's pixels, so no model is needed)."""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from core import marks
from core.logging_utils import RunLogger
from core.perception import Perceiver
from core.planner import Target
from core.vision_client import VisionAnswer

TARGET_RGB = (220, 30, 30)
ICON_COLORS = [(40, 120, 220), TARGET_RGB, (40, 170, 90), (230, 160, 40)]


def desktop() -> tuple[Image.Image, list[marks.Box]]:
    """Gradient wallpaper with four borderless icons, each a round glyph with a text label below."""
    w, h = 1280, 720
    ramp = np.linspace(30, 90, w, dtype=np.uint8)
    wallpaper = np.stack([np.tile(ramp, (h, 1))] * 3, axis=-1)
    image = Image.fromarray(wallpaper)
    draw = ImageDraw.Draw(image)
    truth = []
    for i, color in enumerate(ICON_COLORS):
        x, y = 40, 40 + i * 120
        draw.ellipse([x + 10, y, x + 58, y + 48], fill=color)
        draw.text((x, y + 56), f"Item {i}", fill=(255, 255, 255))
        truth.append(marks.Box(x + 10, y, 48, 70))
    return image, truth


def test_borderless_icons_are_proposed_with_their_labels():
    image, truth = desktop()
    region = marks.Box(0, 0, image.width // 2, image.height)
    found = marks.merge_items(marks.propose_items(image, region))
    for icon in truth:
        assert any(box.contains(marks.Box(icon.x + 2, icon.y + 2, icon.w - 4, 40)) and box.y + box.h >= icon.y + 60
                   for box in found), f"no candidate covers icon and label at {icon}"


def test_outline_proposer_misses_borderless_icons():
    image, _ = desktop()
    assert marks.propose_boxes(image) == []


class ScriptedVision:
    """Says yes when the image contains the target icon's red; counts 1 if it is on screen, else 0."""

    def ask(self, images, prompt, max_tokens=16, grammar=None, max_side=None):
        pixels = np.asarray(images[0].convert("RGB")).reshape(-1, 3)
        has_red = bool(((pixels[:, 0] > 200) & (pixels[:, 1] < 60) & (pixels[:, 2] < 60)).any())
        if prompt.startswith("How many"):
            text = "1" if has_red else "0"
        elif prompt.startswith("Does this part of the screen"):
            text = "yes" if has_red else "no"
        else:  # label scan / verify on a candidate crop
            text = "yes" if has_red and images[0].width < 600 else "no"
        return VisionAnswer(text=text, seconds=0.0, prompt_tokens=None, completion_tokens=None)


def test_tiling_fallback_finds_the_borderless_target(tmp_path: Path):
    image, truth = desktop()
    perceiver = Perceiver(ScriptedVision(), RunLogger(tmp_path, save_images=False))
    decision = perceiver.locate(image, Target(label="Item 1", context="", action="double_click"), step=1)
    assert decision.used_tiling
    assert decision.decision == "found"
    cx, cy = decision.box.center
    target = truth[1]
    assert target.x <= cx <= target.x + target.w and target.y <= cy <= target.y + target.h


def test_tiling_fallback_still_stops_when_no_tile_shows_the_label(tmp_path: Path):
    image, _ = desktop()
    ImageDraw.Draw(image).ellipse([50, 160, 98, 208], fill=(90, 90, 90))  # repaint the red icon grey
    perceiver = Perceiver(ScriptedVision(), RunLogger(tmp_path, save_images=False))
    decision = perceiver.locate(image, Target(label="Item 1", context="", action="double_click"), step=1)
    assert decision.used_tiling
    assert decision.decision == "stop" and decision.reason == "not_found"


class OnlyLabel(ScriptedVision):
    """Like ScriptedVision, but only recognises one label; other labels are never seen."""

    def __init__(self, label: str):
        self.label = label

    def ask(self, images, prompt, **kwargs):
        if f"'{self.label}'" not in prompt:
            return VisionAnswer(text="0" if prompt.startswith("How many") else "no", seconds=0.0,
                                prompt_tokens=None, completion_tokens=None)
        return super().ask(images, prompt, **kwargs)


def test_tiling_fallback_tries_every_candidate_label(tmp_path: Path):
    image, truth = desktop()
    perceiver = Perceiver(OnlyLabel("Item 1"), RunLogger(tmp_path, save_images=False))
    wordy = Target(label="Item 1 desktop icon", context="", action="double_click")
    right = Target(label="Item 1", context="", action="double_click")
    decision = perceiver.locate(image, wordy, step=1, alternatives=[right])
    assert decision.used_tiling and decision.decision == "found"
    assert decision.target == right
    cx, cy = decision.box.center
    assert truth[1].x <= cx <= truth[1].x + truth[1].w and truth[1].y <= cy <= truth[1].y + truth[1].h


def test_alternative_label_is_tried_before_tiling(tmp_path: Path):
    image = Image.new("RGB", (1280, 720), (245, 245, 245))
    draw = ImageDraw.Draw(image)
    for i, fill in enumerate([(200, 200, 200), TARGET_RGB, (200, 200, 200)]):  # outlined buttons, one red
        x = 100 + i * 200
        draw.rectangle([x, 300, x + 140, 350], fill=fill, outline=(40, 40, 40), width=2)
    assert len(marks.propose_boxes(image)) == 3
    perceiver = Perceiver(ScriptedVision(), RunLogger(tmp_path, save_images=False))
    wrong = Target(label="Nothing", context="", action="double_click")
    right = Target(label="Item 1", context="", action="double_click")

    class OnlyRightLabel(ScriptedVision):
        def ask(self, images, prompt, **kwargs):
            if "'Nothing'" in prompt:
                return VisionAnswer(text="no" if not prompt.startswith("How many") else "0", seconds=0.0,
                                    prompt_tokens=None, completion_tokens=None)
            return super().ask(images, prompt, **kwargs)

    perceiver.client = OnlyRightLabel()
    decision = perceiver.locate(image, wrong, step=1, alternatives=[right])
    assert decision.target == right
    assert decision.decision == "found" and not decision.used_tiling
