"""VisionPsy2 decisions about the screen: which element, found or not, ambiguous or not.

OpenCV only proposes boxes. Every judgement below is a question to VisionPsy2:
  1. Label scan   for each numbered box, a zoomed crop: "does it show '<label>'?"
  2. Row check    for each label match, its row: "does this row show <context>?"
  3. Full count   the whole screenshot: "how many rows show <context>?"
  4. Verify       the chosen box, zoomed again: "does it show '<label>'?"
The pick is the scan's single match. It clicks only when the scan finds exactly
one match AND the independent full-screen count is 1. Zero and zero is STOP
not_found; two or more on either side is STOP ambiguous; any other mismatch,
or an answer that fails to parse after one stricter re-ask, is a STOP.

Answers are grammar-constrained (yes/no, digits) so the model decides but
cannot ramble; the smoke test showed unconstrained answers drift into prose.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal, TypeVar

from PIL import Image

from core import marks as marks_mod
from core.logging_utils import RunLogger
from core.parsing import Pick, parse_number, parse_yes_no
from core.planner import Target
from core.vision_client import GRAMMAR_NUMBER, GRAMMAR_YES_NO, VisionClient

T = TypeVar("T")
LABEL_CROP_PAD = 4
LABEL_CROP_ZOOM = 160
VERIFY_CROP_PAD = 6
VERIFY_CROP_ZOOM = 240
TILE_GRID = 3
StopReason = Literal["not_found", "ambiguous", "unreadable", "disagreement", "invalid_answer"]


@dataclass
class Decision:
    decision: Literal["found", "stop"]
    reason: StopReason | None = None
    chosen_mark: int | None = None
    box: marks_mod.Box | None = None
    verified: bool | None = None
    marks: list[marks_mod.Mark] = field(default_factory=list)
    label_matches: list[int] = field(default_factory=list)
    context_matches: list[int] = field(default_factory=list)
    full_count: int | None = None
    full_pick: str | None = None
    vision_calls: int = 0
    used_tiling: bool = False
    target: Target | None = None

    def report(self) -> dict:
        return {
            "label_used": self.target.label if self.target else None,
            "decision": self.decision,
            "reason": self.reason,
            "chosen_mark": self.chosen_mark,
            "verified": self.verified,
            "label_matches": self.label_matches,
            "context_matches": self.context_matches,
            "full_screen_count": self.full_count,
            "full_screen_pick": self.full_pick,
            "marks_proposed": len(self.marks),
            "vision_calls": self.vision_calls,
            "used_tiling": self.used_tiling,
        }


class Perceiver:
    def __init__(self, client: VisionClient, logger: RunLogger):
        self.client = client
        self.log = logger
        self.calls = 0

    def ask(self, purpose: str, images: list[Image.Image], prompt: str, strict_prompt: str,
            parser: Callable[[str], T | None], step: int, max_tokens: int = 16, grammar: str | None = None) -> T | None:
        answer = self.client.ask(images, prompt, max_tokens=max_tokens, grammar=grammar)
        self.calls += 1
        parsed = parser(answer.text)
        self.log.event("vision", step=step, purpose=purpose, prompt=prompt, raw_answer=answer.text,
                       parsed=_jsonable(parsed), seconds=answer.seconds, prompt_tokens=answer.prompt_tokens)
        if parsed is not None:
            return parsed
        retry = self.client.ask(images, strict_prompt, max_tokens=max_tokens, grammar=grammar)
        self.calls += 1
        reparsed = parser(retry.text)
        self.log.event("vision", step=step, purpose=purpose + ":strict_reask", prompt=strict_prompt,
                       raw_answer=retry.text, parsed=_jsonable(reparsed), seconds=retry.seconds)
        self.log.correction(
            original=answer.text, corrected=retry.text, by="code: one stricter re-ask (core/perception.py)",
            why=f"{purpose}: first answer did not match the required format"
            + ("" if reparsed is not None else "; re-ask also failed, treated as STOP"),
            step=step,
        )
        return reparsed

    def says_label(self, image: Image.Image, box: marks_mod.Box, label: str, step: int, purpose: str, zoom: int, pad: int) -> bool | None:
        piece = marks_mod.crop(image, box, pad=pad, zoom_to=zoom)
        self.log.crop_image(purpose, piece)
        return self.ask(
            purpose, [piece],
            f"Does this UI element show the text '{label}'? Answer yes or no.",
            f"Look at the text on this element. Is it exactly '{label}'? Reply with one word: yes or no.",
            parse_yes_no, step, max_tokens=2, grammar=GRAMMAR_YES_NO,
        )

    def shows_context(self, image: Image.Image, box: marks_mod.Box, context: str, step: int) -> bool | None:
        strip = marks_mod.crop(image, marks_mod.row_strip(image, box))
        self.log.crop_image("row", strip)
        return self.ask(
            "context_check", [strip],
            f"Does this row show {context}? Answer yes or no.",
            f"Read the row. Does it match {context} exactly? Reply with one word: yes or no.",
            parse_yes_no, step, max_tokens=2, grammar=GRAMMAR_YES_NO,
        )

    def locate(self, image: Image.Image, target: Target, step: int, alternatives: Sequence[Target] = ()) -> Decision:
        """Find the target. `alternatives` are other readings of the goal (the planner model's split),
        tried in order only if no box shows the first label; the tiling fallback comes after them."""
        self.calls = 0
        boxes = marks_mod.propose_boxes(image)
        numbered = marks_mod.number_boxes(boxes)
        marked = marks_mod.draw_marks(image, numbered)
        self.log.image(f"step_{step:02d}_marked.png", marked)
        self.log.event("marks", step=step, count=len(numbered), boxes={m.id: m.box.as_tuple() for m in numbered})
        primary = target
        decision = self._scan(image, numbered, target, step)
        for alternative in alternatives:
            if not (decision.reason == "not_found" and not decision.label_matches):
                break
            self.log.event("try_alternative_label", step=step, label=alternative.label, context=alternative.context)
            candidate = self._scan(image, numbered, alternative, step)
            if candidate.label_matches or candidate.reason == "invalid_answer":
                decision, target = candidate, alternative
        if decision.reason == "not_found" and not decision.label_matches:
            target = primary
            decision = self._tiled_scan(image, numbered, target, step)
        if decision.reason != "invalid_answer":
            decision = self._cross_check(image, decision, target, step)
        if decision.decision == "found" and decision.box is not None:
            verified = self.says_label(image, decision.box, target.label, step, "verify", VERIFY_CROP_ZOOM, VERIFY_CROP_PAD)
            decision.verified = verified is True
            if not decision.verified:
                decision = Decision("stop", reason="unreadable" if verified is None else "not_found",
                                    marks=numbered, label_matches=decision.label_matches,
                                    context_matches=decision.context_matches, full_count=decision.full_count,
                                    full_pick=decision.full_pick, used_tiling=decision.used_tiling)
        decision.vision_calls = self.calls
        decision.target = target
        self.log.event("decision", step=step, **decision.report())
        return decision

    def _scan(self, image: Image.Image, numbered: list[marks_mod.Mark], target: Target, step: int) -> Decision:
        label_matches: list[int] = []
        for mark in numbered:
            answer = self.says_label(image, mark.box, target.label, step, f"label_m{mark.id}", LABEL_CROP_ZOOM, LABEL_CROP_PAD)
            if answer is None:
                return Decision("stop", reason="invalid_answer", marks=numbered)
            if answer:
                label_matches.append(mark.id)
        by_id = {m.id: m for m in numbered}
        if not target.context:
            matches = label_matches
        else:
            matches = []
            for mark_id in label_matches:
                answer = self.shows_context(image, by_id[mark_id].box, target.context, step)
                if answer is None:
                    return Decision("stop", reason="invalid_answer", marks=numbered, label_matches=label_matches)
                if answer:
                    matches.append(mark_id)
        common = {"marks": numbered, "label_matches": label_matches, "context_matches": matches}
        if len(matches) == 0:
            return Decision("stop", reason="not_found", **common)
        if len(matches) > 1:
            return Decision("stop", reason="ambiguous", **common)
        return Decision("found", chosen_mark=matches[0], box=by_id[matches[0]].box, **common)

    def _tiled_scan(self, image: Image.Image, outlined: list[marks_mod.Mark], target: Target, step: int) -> Decision:
        """Fallback for borderless items (desktop icons, flat toolbar icons) that no outline box caught.

        VisionPsy2 first says which overlapping tiles show the label at all; only inside those does
        OpenCV propose borderless blobs, which then go through the same label scan as normal marks.
        STOP not_found is reported only if this retry also finds nothing.
        """
        hits: list[marks_mod.Box] = []
        for index, tile in enumerate(marks_mod.tiles(image.width, image.height, grid=TILE_GRID)):
            piece = marks_mod.crop(image, tile)
            self.log.crop_image(f"tile{index}", piece)
            answer = self.ask(
                f"tile_{index}", [piece],
                f"Does this part of the screen show an item labelled '{target.label}'? Answer yes or no.",
                f"Is the text '{target.label}' visible in this image? Reply with one word: yes or no.",
                parse_yes_no, step, max_tokens=2, grammar=GRAMMAR_YES_NO,
            )
            if answer is None:
                return Decision("stop", reason="invalid_answer", marks=outlined, used_tiling=True)
            if answer:
                hits.append(tile)
        self.log.event("tiling", step=step, tiles_with_label=[t.as_tuple() for t in hits])
        if not hits:
            return Decision("stop", reason="not_found", marks=outlined, used_tiling=True)
        candidates = marks_mod.merge_items([b for tile in hits for b in marks_mod.propose_items(image, tile)])
        first_id = len(outlined) + 1
        items = [marks_mod.Mark(id=first_id + i, box=box) for i, box in enumerate(candidates)]
        self.log.image(f"step_{step:02d}_tiled_marks.png", marks_mod.draw_marks(image, items))
        self.log.event("marks", step=step, source="tiling", count=len(items),
                       boxes={m.id: m.box.as_tuple() for m in items})
        decision = self._scan(image, items, target, step)
        decision.marks = outlined + items
        decision.used_tiling = True
        return decision

    def _cross_check(self, image: Image.Image, scan: Decision, target: Target, step: int) -> Decision:
        """Second, independent VisionPsy2 view: count the matching items on the whole screenshot.

        The smoke test (runs/smoke/) showed this count is reliable while a pick on the
        marked screenshot is not (it chose a button in the ambiguous layout).
        """
        if target.context:
            prompt = f"How many rows or items on this screen show {target.context}? Answer with a number only."
            strict = f"Count the rows that show {target.context}. Reply with digits only, for example 0, 1 or 2."
        else:
            prompt = f"How many elements on this screen show the text '{target.label}'? Answer with a number only."
            strict = f"Count the elements labelled '{target.label}'. Reply with digits only, for example 0, 1 or 2."
        count = self.ask("full_count", [image], prompt, strict, parse_number, step, max_tokens=3, grammar=GRAMMAR_NUMBER)
        scan.full_count = count
        found = len(scan.context_matches if target.context else scan.label_matches)
        common = {"marks": scan.marks, "label_matches": scan.label_matches, "context_matches": scan.context_matches,
                  "full_count": count, "used_tiling": scan.used_tiling}
        if count is None:
            return Decision("stop", reason="invalid_answer", **common)
        if found >= 2 or count >= 2:
            return Decision("stop", reason="ambiguous", **common)
        if found == 0 and count == 0:
            return Decision("stop", reason="not_found", **common)
        if found == 1 and count == 1 and scan.decision == "found":
            return scan
        self.log.event("disagreement", step=step, scan_matches=found, full_count=count)
        return Decision("stop", reason="disagreement", **common)

    def effect_confirmed(self, image: Image.Image, box: marks_mod.Box, target: Target, step: int) -> bool | None:
        strip = marks_mod.crop(image, marks_mod.row_strip(image, box, pad_y=14))
        self.log.crop_image("effect", strip)
        subject = target.context or f"the '{target.label}' element"
        return self.ask(
            "effect_check", [strip],
            f"The '{target.label}' action was just applied to {subject}. Does this row now show that it worked "
            "(for example a changed status)? Answer yes or no.",
            "Does the row show a completed status? Reply with one word: yes or no.",
            parse_yes_no, step, max_tokens=2, grammar=GRAMMAR_YES_NO,
        )


    def opened_confirmed(self, image: Image.Image, target: Target, step: int) -> bool | None:
        """After a double-click (open) or right-click (menu), ask about the whole new screen."""
        if target.action == "right_click":
            prompt = "Is a context menu (a small list of options) open on this screen? Answer yes or no."
            strict = "Is a pop-up menu of options visible? Reply with one word: yes or no."
        else:
            prompt = f"Does this screen show '{target.label}' opened (its window or contents)? Answer yes or no."
            strict = f"Is '{target.label}' open now? Reply with one word: yes or no."
        return self.ask("opened_check", [image], prompt, strict, parse_yes_no, step, max_tokens=2, grammar=GRAMMAR_YES_NO)


def _jsonable(value: object) -> object:
    if isinstance(value, Pick):
        return {"kind": value.kind, "target": value.target, "reason": value.reason}
    return value
