"""VisionPsy2 decisions about the screen: which element, found or not, ambiguous or not.

OpenCV only proposes boxes. Every judgement below is a question to VisionPsy2:
  1. Label scan   for each numbered box, a zoomed crop: "does it show '<label>'?" With many boxes (desktop icons,
                  busy pages) a numbered grid of crops first narrows them down; if the scan then finds fewer
                  matches than the full count (3), every box is checked one by one after all.
  2. Row check    for each label match, its row: "does this row show <context>?"
  3. Full count   the whole screenshot: "how many rows show <context>?"
  4. Verify       the chosen box, zoomed again: "does it show '<label>'?"
It clicks only when the scan finds exactly one match AND the full-screen count
is 1. Zero and zero is STOP not_found; two or more on either side is STOP
ambiguous; any other mismatch or unparseable answer is a STOP.
Answers are grammar-constrained (yes/no, digits).
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal, TypeVar

from PIL import Image

from core import marks as marks_mod
from core.logging_utils import RunLogger
from core.parsing import Pick, parse_number, parse_number_list, parse_yes_no
from core.planner import Target
from core.vision_client import GRAMMAR_NUMBER, GRAMMAR_NUMBER_LIST, GRAMMAR_YES_NO, VisionClient

T = TypeVar("T")
LABEL_CROP_PAD = 4
LABEL_CROP_ZOOM = 160
VERIFY_CROP_PAD = 6
VERIFY_CROP_ZOOM = 240
TILE_GRID = 3
SHEET_SIZE = 12               # boxes per grid question
MIN_OUTLINED_FOR_SHEET = 24   # outlined buttons are quick to check one by one; the grid only pays on busy pages
MIN_ITEMS_FOR_SHEET = 4       # borderless items (desktop icons) are slow to check one by one
TYPED_SIDE_PAD = 300          # a box's label may sit beside the input, so look either side of it
TYPED_CHECK_CHARS = 30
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
        self.use_sheets = True
        self.shortlisted = False

    def ask(self, purpose: str, images: list[Image.Image], prompt: str, strict_prompt: str,
            parser: Callable[[str], T | None], step: int, max_tokens: int = 16, grammar: str | None = None) -> T | None:
        answer = self.client.ask(images, prompt, max_tokens=max_tokens, grammar=grammar)
        self.calls += 1
        parsed = parser(answer.text)
        self.log.event("vision", step=step, purpose=purpose, prompt=prompt, raw_answer=answer.text,
                       parsed=_jsonable(parsed), seconds=answer.seconds, prompt_tokens=answer.prompt_tokens,
                       remembered=answer.remembered)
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
        """Find the target. `alternatives` are backup readings of the goal, tried in order if no box shows the
        first label; the tiling fallback comes last."""
        self.calls = 0
        boxes = marks_mod.propose_boxes(image)
        numbered = marks_mod.number_boxes(boxes)
        marked = marks_mod.draw_marks(image, numbered)
        self.log.image(f"step_{step:02d}_marked.png", marked)
        self.log.event("marks", step=step, count=len(numbered), boxes={m.id: m.box.as_tuple() for m in numbered})
        self.use_sheets, self.shortlisted = True, False
        first = target
        decision, target = self._find(image, numbered, first, alternatives, step)
        found = len(decision.context_matches if target.context else decision.label_matches)
        if (decision.reason == "disagreement" and self.shortlisted and decision.full_count is not None
                and found < decision.full_count):
            # The grid may have missed it: check every box one by one, as without the grid.
            self.log.event("rescan_without_sheets", step=step, found=found, full_count=decision.full_count)
            self.use_sheets = False
            decision, target = self._find(image, numbered, first, alternatives, step)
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

    def _find(self, image: Image.Image, numbered: list[marks_mod.Mark], target: Target,
              alternatives: Sequence[Target], step: int) -> tuple[Decision, Target]:
        candidates = [target, *alternatives]
        decision = self._scan(image, numbered, target, step)
        for alternative in alternatives:
            if not (decision.reason == "not_found" and not decision.label_matches):
                break
            self.log.event("try_alternative_label", step=step, label=alternative.label, context=alternative.context)
            candidate = self._scan(image, numbered, alternative, step)
            if candidate.label_matches or candidate.reason == "invalid_answer":
                decision, target = candidate, alternative
        if decision.reason == "not_found" and not decision.label_matches:
            decision, target = self._tiled_scan(image, numbered, candidates, step)
        if decision.reason != "invalid_answer":
            decision = self._cross_check(image, decision, target, step)
        return decision, target

    def _shortlist(self, image: Image.Image, numbered: list[marks_mod.Mark], label: str, step: int) -> list[marks_mod.Mark] | None:
        """Boxes worth a single check: one grid question per SHEET_SIZE boxes. None if an answer was unreadable."""
        kept: list[marks_mod.Mark] = []
        for start in range(0, len(numbered), SHEET_SIZE):
            group = numbered[start:start + SHEET_SIZE]
            pieces = [marks_mod.crop(image, m.box, pad=LABEL_CROP_PAD, zoom_to=LABEL_CROP_ZOOM) for m in group]
            sheet = marks_mod.contact_sheet(pieces)
            self.log.crop_image(f"sheet{start // SHEET_SIZE + 1}", sheet)
            picked = self.ask(
                f"shortlist_{start // SHEET_SIZE + 1}", [sheet],
                f"Each numbered cell shows one screen element. Which cells show the text '{label}'? "
                "Answer with the cell numbers separated by spaces, or none.",
                f"List the numbers of the cells whose text is '{label}', separated by spaces. If no cell shows it, "
                "reply none.",
                lambda text, n=len(group): parse_number_list(text, n), step, max_tokens=24, grammar=GRAMMAR_NUMBER_LIST,
            )
            if picked is None:
                return None
            kept.extend(group[i - 1] for i in picked)
        self.log.event("shortlist", step=step, label=label, boxes=len(numbered), kept=[m.id for m in kept])
        return kept

    def _scan(self, image: Image.Image, numbered: list[marks_mod.Mark], target: Target, step: int,
              sheet_from: int | None = None) -> Decision:
        label_matches: list[int] = []
        to_check = numbered
        if self.use_sheets and len(numbered) >= (MIN_OUTLINED_FOR_SHEET if sheet_from is None else sheet_from):
            shortlisted = self._shortlist(image, numbered, target.label, step)
            if shortlisted is not None:
                to_check = shortlisted
                self.shortlisted = True
        for mark in to_check:
            answer = self.says_label(image, mark.box, target.label, step, f"label_m{mark.id}", LABEL_CROP_ZOOM, LABEL_CROP_PAD)
            if answer is None:
                return Decision("stop", reason="invalid_answer", marks=numbered)
            if answer:
                label_matches.append(mark.id)
        by_id = {m.id: m for m in numbered}
        label_matches = distinct_elements(label_matches, by_id)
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

    def _tiled_scan(self, image: Image.Image, outlined: list[marks_mod.Mark], targets: Sequence[Target],
                    step: int) -> tuple[Decision, Target]:
        """Fallback for borderless items: scan only the tiles VisionPsy2 says show one of the labels."""
        primary = targets[0]
        labels = list(dict.fromkeys(t.label for t in targets))
        named = " or ".join(f"'{label}'" for label in labels)
        hits: list[marks_mod.Box] = []
        items_in: dict[marks_mod.Box, list[marks_mod.Box]] = {}
        skipped: list[int] = []
        for index, tile in enumerate(marks_mod.tiles(image.width, image.height, grid=TILE_GRID)):
            items_in[tile] = marks_mod.propose_items(image, tile)
            if not items_in[tile]:
                skipped.append(index)  # plain background: nothing that could be an item
                continue
            piece = marks_mod.crop(image, tile)
            self.log.crop_image(f"tile{index}", piece)
            answer = self.ask(
                f"tile_{index}", [piece],
                f"Does this part of the screen show an item labelled {named}? Answer yes or no.",
                f"Is the text {named} visible in this image? Reply with one word: yes or no.",
                parse_yes_no, step, max_tokens=2, grammar=GRAMMAR_YES_NO,
            )
            if answer is None:
                return Decision("stop", reason="invalid_answer", marks=outlined, used_tiling=True), primary
            if answer:
                hits.append(tile)
        self.log.event("tiling", step=step, labels=labels, tiles_with_label=[t.as_tuple() for t in hits],
                       tiles_skipped_empty=skipped)
        if not hits:
            return Decision("stop", reason="not_found", marks=outlined, used_tiling=True), primary
        boxes = marks_mod.merge_items([b for tile in hits for b in items_in[tile]])
        first_id = len(outlined) + 1
        items = [marks_mod.Mark(id=first_id + i, box=box) for i, box in enumerate(boxes)]
        self.log.image(f"step_{step:02d}_tiled_marks.png", marks_mod.draw_marks(image, items))
        self.log.event("marks", step=step, source="tiling", count=len(items),
                       boxes={m.id: m.box.as_tuple() for m in items})
        decision, used = None, primary
        for target in targets:
            if decision is not None:
                self.log.event("try_alternative_label", step=step, label=target.label, context=target.context,
                               source="tiling")
            scan = self._scan(image, items, target, step, sheet_from=MIN_ITEMS_FOR_SHEET)
            if decision is None or scan.label_matches or scan.reason == "invalid_answer":
                decision, used = scan, target
            if scan.label_matches or scan.reason == "invalid_answer":
                break
        decision.marks = outlined + items
        decision.used_tiling = True
        return decision, used

    def _cross_check(self, image: Image.Image, scan: Decision, target: Target, step: int) -> Decision:
        """Second, independent VisionPsy2 view: count the matching items on the whole screenshot."""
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


    def typed_confirmed(self, image: Image.Image, box: marks_mod.Box, text: str, step: int) -> bool | None:
        """After typing into a box: is the text there? Looks at the box and some space either side of it."""
        x0, y0 = max(0, box.x - TYPED_SIDE_PAD), max(0, box.y - 12)
        x1, y1 = min(image.width, box.x + box.w + TYPED_SIDE_PAD), min(image.height, box.y + box.h + 12)
        piece = marks_mod.crop(image, marks_mod.Box(x0, y0, x1 - x0, y1 - y0), zoom_to=VERIFY_CROP_ZOOM)
        self.log.crop_image("typed", piece)
        shown = text if len(text) <= TYPED_CHECK_CHARS else text[:TYPED_CHECK_CHARS]
        return self.ask(
            "typed_check", [piece],
            f"Does this text box show the text '{shown}'? Answer yes or no.",
            f"Is '{shown}' written in this box? Reply with one word: yes or no.",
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


SAME_ELEMENT_OVERLAP = 0.5


def distinct_elements(mark_ids: list[int], by_id: dict[int, marks_mod.Mark]) -> list[int]:
    """Collapse matches that are parts of one element (e.g. two boxes on one icon) into its largest box."""
    kept: list[int] = []
    for mark_id in sorted(mark_ids, key=lambda i: by_id[i].box.area, reverse=True):
        box = by_id[mark_id].box
        if any(_overlap_of_smaller(box, by_id[k].box) >= SAME_ELEMENT_OVERLAP for k in kept):
            continue
        kept.append(mark_id)
    return sorted(kept)


def _overlap_of_smaller(a: marks_mod.Box, b: marks_mod.Box) -> float:
    ix = max(0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x))
    iy = max(0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))
    smaller = min(a.area, b.area)
    return ix * iy / smaller if smaller else 0.0


def _jsonable(value: object) -> object:
    if isinstance(value, Pick):
        return {"kind": value.kind, "target": value.target, "reason": value.reason}
    return value
