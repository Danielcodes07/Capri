"""The message shown when an agent-mode run ends: short, plain, no logs or planner reasoning."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from assistant.live_agent import outcome_message  # noqa: E402

PLANNER_TEXT = "The vision report explicitly states 'decision': 'stop'. According to the rules, answer action=stop."


def test_not_found_is_one_plain_sentence():
    outcome = {"status": "stop", "reason": PLANNER_TEXT, "steps": 1, "folder": "runs/live/x",
               "vision": {"decision": "stop", "reason": "not_found"}}
    message = outcome_message(outcome)
    assert message == "**I couldn't find that on the screen.** Nothing was clicked."
    assert "vision" not in message and "Log" not in message and "runs/" not in message


def test_ambiguous_and_unconfirmed_and_other_endings():
    assert "more than one match" in outcome_message(
        {"status": "stop", "steps": 1, "vision": {"decision": "stop", "reason": "ambiguous"}})
    assert "couldn't confirm" in outcome_message(
        {"status": "stop", "steps": 2, "vision": {"decision": "after_action", "effect_confirmed": False}})
    assert outcome_message({"status": "done", "reason": PLANNER_TEXT}) == "**Done.**"
    assert outcome_message({"status": "interrupted"}) == "**Stopped by you.**"
    assert outcome_message({"status": "error", "reason": "The model server stopped. Fix: see logs/"}) == \
        "**Something went wrong, so I stopped.** Try again."


def test_does_not_claim_nothing_was_clicked_after_earlier_steps():
    message = outcome_message({"status": "stop", "steps": 3, "vision": {"decision": "stop", "reason": "not_found"}})
    assert "Nothing was clicked" not in message
