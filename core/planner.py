"""Text-only planner. It never receives pixels and can never override a STOP.

Two implementations share one interface:
  LlmPlanner        a small local text model on llama-server (JSON schema output)
  RuleBasedPlanner  deterministic fallback for short tasks, always available

The planner may only choose among the elements VisionPsy2 already chose; any
other target is rejected by `validate_action`.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Literal

import requests

from core import config

log = logging.getLogger("capri.planner")

ActionName = Literal["click", "double_click", "right_click", "type", "key", "scroll", "done", "stop"]
ACTIONS: tuple[str, ...] = ("click", "double_click", "right_click", "type", "key", "scroll", "done", "stop")
OPEN_VERBS = {"open", "launch", "start"}
CLICK_VERBS = {"click", "press", "select", "choose", "tap"}
RIGHT_CLICK_VERBS = {"right-click", "rightclick"}


@dataclass(frozen=True)
class Target:
    label: str
    context: str
    action: ActionName = "click"

    def describe(self) -> str:
        return f"the '{self.label}' element" + (f" for {self.context}" if self.context else "")


@dataclass(frozen=True)
class PlannedAction:
    action: ActionName
    target: int | None = None
    text: str = ""
    reason: str = ""
    source: str = "rules"


@dataclass
class PlannerState:
    goal: str
    target: Target
    history: list[dict] = field(default_factory=list)
    vision: dict = field(default_factory=dict)


def parse_goal_rules(goal: str) -> Target:
    words = goal.strip().rstrip(".").split(maxsplit=1)
    if not words:
        return Target(label="", context="")
    verb, rest = words[0].lower(), (words[1] if len(words) > 1 else "")
    if verb in OPEN_VERBS:
        return Target(label=rest, context="", action="double_click")
    if verb in CLICK_VERBS:
        return Target(label=rest, context="", action="click")
    if verb in RIGHT_CLICK_VERBS:
        return Target(label=rest, context="", action="right_click")
    return Target(label=words[0][:1].upper() + words[0][1:].lower(), context=rest, action="click")


def validate_action(raw: object, state: PlannerState) -> PlannedAction | None:
    if not isinstance(raw, dict) or set(raw) - {"action", "target", "text", "reason"}:
        return None
    action = raw.get("action")
    if action not in ACTIONS:
        return None
    target = raw.get("target")
    if target is not None and not isinstance(target, int):
        return None
    chosen = state.vision.get("chosen_mark")
    if action in ("click", "double_click", "right_click"):
        if state.vision.get("decision") != "found" or target != chosen:
            return None
    if state.vision.get("decision") == "after_action":
        # VisionPsy2 already judged the effect; the plan must agree with it. (In testing the 2B model
        # wrote "the click was successful" and still chose stop.)
        if action != ("done" if state.vision.get("effect_confirmed") is True else "stop"):
            return None
    text = raw.get("text") or ""
    reason = raw.get("reason") or ""
    if not isinstance(text, str) or not isinstance(reason, str):
        return None
    return PlannedAction(action=action, target=target, text=text[:200], reason=reason[:300])


class RuleBasedPlanner:
    name = "rules"

    def parse_goal(self, goal: str) -> Target:
        return parse_goal_rules(goal)

    def goal_candidates(self, goal: str) -> list[Target]:
        target = parse_goal_rules(goal)
        return [target] if target.label else []

    def next_action(self, state: PlannerState) -> PlannedAction:
        vision = state.vision
        acted = any(h.get("action") in ("click", "double_click", "right_click") for h in state.history)
        if vision.get("decision") == "stop":
            return PlannedAction("stop", reason=f"VisionPsy2 reported {vision.get('reason')}")
        if acted:
            if vision.get("effect_confirmed") is True:
                return PlannedAction("done", reason="VisionPsy2 confirmed the screen shows the expected result")
            return PlannedAction("stop", reason="the action was performed but its effect could not be confirmed; not retrying")
        if vision.get("decision") == "found" and vision.get("verified") is True:
            return PlannedAction(state.target.action, target=vision.get("chosen_mark"),
                                 reason="exactly one element matched and the zoomed check confirmed its label")
        return PlannedAction("stop", reason="no verified target")


SYSTEM_PROMPT = (
    "You are the planner of a computer-use agent. You never see the screen. "
    "A vision model reports what is on screen. Decide the next action as JSON. Rules: "
    "if the vision report says decision=stop, answer action=stop. "
    "Only click the element number given as chosen_mark, and only if verified is true. "
    "After an action (decision=after_action): if effect_confirmed is true the task is finished, answer action=done "
    "(not stop); if effect_confirmed is false answer action=stop. Never repeat an action."
)

ACTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["action", "target", "text", "reason"],
    "properties": {
        "action": {"type": "string", "enum": list(ACTIONS)},
        "target": {"type": ["integer", "null"]},
        "text": {"type": "string"},
        "reason": {"type": "string"},
    },
}

GOAL_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["label", "context", "action"],
    "properties": {
        "label": {"type": "string"},
        "context": {"type": "string"},
        "action": {"type": "string", "enum": ["click", "double_click", "right_click"]},
    },
}


class LlmPlanner:
    name = "llm"

    def __init__(self, base_url: str | None = None, timeout: float = config.PLANNER_REQUEST_TIMEOUT_S):
        self.base_url = base_url or f"http://{config.HOST}:{config.PLANNER_PORT}"
        self.timeout = timeout
        self.fallback = RuleBasedPlanner()
        self.fallbacks_used: list[str] = []

    def _complete(self, user: str, schema: dict) -> object:
        response = requests.post(
            f"{self.base_url}/v1/chat/completions",
            json={
                "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}],
                "temperature": config.TEMPERATURE,
                "seed": config.SEED,
                "max_tokens": 200,
                "response_format": {"type": "json_schema", "json_schema": {"name": "out", "schema": schema, "strict": True}},
                "chat_template_kwargs": {"enable_thinking": False},
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        return json.loads(response.json()["choices"][0]["message"]["content"])

    def parse_goal(self, goal: str) -> Target:
        prompt = (
            "Split this computer task into the visible label of the element to click (label), the item it belongs to "
            f"(context, empty if none) and the click type. Task: {goal!r}. "
            "Example: 'Approve invoice INV-7 for Acme' -> label 'Approve', context 'invoice INV-7 for Acme'."
        )
        try:
            raw = self._complete(prompt, GOAL_SCHEMA)
            if isinstance(raw, dict) and raw.get("label") and raw.get("label").lower() in goal.lower():
                return Target(label=raw["label"].strip(), context=str(raw.get("context", "")).strip(), action=raw["action"])
        except (requests.RequestException, ValueError, KeyError, TypeError) as error:
            log.warning("planner goal parse failed: %s", error)
        self.fallbacks_used.append("parse_goal")
        return self.fallback.parse_goal(goal)

    def goal_candidates(self, goal: str) -> list[Target]:
        """Rules first, then the model's split if it names a different label.

        The 2B model split 'Approve invoice INV-1042 for Northwind Traders' into the label
        'Approve invoice', which no button shows. So its split is only a second candidate: the
        agent tries it when VisionPsy2 finds no element with the rule-based label.
        """
        candidates = RuleBasedPlanner().goal_candidates(goal)
        model_target = self.parse_goal(goal)
        if model_target.label and all(model_target.label.lower() != c.label.lower() for c in candidates):
            candidates.append(model_target)
        return candidates

    def next_action(self, state: PlannerState) -> PlannedAction:
        user = json.dumps({"goal": state.goal, "history": state.history, "vision_report": state.vision})
        for _attempt in range(2):
            try:
                planned = validate_action(self._complete(user, ACTION_SCHEMA), state)
            except (requests.RequestException, ValueError, KeyError, TypeError) as error:
                log.warning("planner call failed: %s", error)
                planned = None
            if planned is not None:
                return PlannedAction(planned.action, planned.target, planned.text, planned.reason, source="llm")
        self.fallbacks_used.append("next_action")
        fallback = self.fallback.next_action(state)
        return PlannedAction(fallback.action, fallback.target, fallback.text, fallback.reason, source="rules_fallback")


def enforce_stop(vision: dict, planned: PlannedAction) -> PlannedAction:
    """A VisionPsy2 STOP always wins over the planner."""
    if vision.get("decision") == "stop" and planned.action != "stop":
        return PlannedAction("stop", reason=f"VisionPsy2 STOP ({vision.get('reason')}) overrides planner '{planned.action}'",
                             source=planned.source + "+stop_enforced")
    return planned
