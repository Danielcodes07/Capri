"""The message shown when an agent-mode run ends: short, plain, no logs or planner reasoning."""
import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from assistant import live_agent  # noqa: E402
from assistant.live_agent import AgentThread, outcome_message  # noqa: E402

PLANNER_TEXT = "The vision report explicitly states 'decision': 'stop'. According to the rules, answer action=stop."


def test_not_found_names_the_label_and_says_what_to_try():
    outcome = {"status": "stop", "reason": PLANNER_TEXT, "steps": 1, "folder": "runs/live/x", "label": "Word",
               "vision": {"decision": "stop", "reason": "not_found"}}
    message = outcome_message(outcome)
    assert message.startswith("**I couldn't find “Word” on the screen.** Nothing was clicked.")
    assert "exact text" in message
    assert "vision" not in message and "Log" not in message and "runs/" not in message


def test_not_found_without_a_short_label_says_that():
    message = outcome_message({"status": "stop", "steps": 1, "vision": {"decision": "stop", "reason": "not_found"}})
    assert message.startswith("**I couldn't find that on the screen.**")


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


def test_multi_step_stop_says_how_far_it_got():
    message = outcome_message({"status": "stop", "steps": 1, "label": "Downloads", "step_index": 2, "step_total": 2,
                               "vision": {"decision": "stop", "reason": "not_found"}})
    assert message.startswith("Finished 1 of 2 steps. **I couldn't find “Downloads” on the screen.**")
    assert "Nothing was clicked" not in message
    assert outcome_message({"status": "done", "step_index": 2, "step_total": 2}) == "**Done.**"


class FakeSignal:
    def __init__(self):
        self.sent = []

    def emit(self, value):
        self.sent.append(value)


class FakeLive:
    def __init__(self):
        self.stop_flag = threading.Event()
        self.bridge = type("Bridge", (), {"finished": FakeSignal(), "progress": FakeSignal()})()
        ready = threading.Event()
        ready.set()
        self.assistant = type("Assistant", (), {"starter": type("S", (), {"is_ready": ready})(), "models": None,
                                                "settings": {"agent_save_screenshots": False}})()
        self.capture_without_ui = self.approve = None


def run_steps(monkeypatch, steps, statuses):
    goals = []

    def fake_run_goal(goal, folder, *args, **kwargs):
        goals.append(goal)
        return {"status": statuses[len(goals) - 1], "steps": 1}

    monkeypatch.setattr(live_agent, "run_goal", fake_run_goal)
    monkeypatch.setattr(live_agent, "RealExecutor", lambda: object())
    monkeypatch.setattr(live_agent, "STEP_PAUSE_S", 0)
    live = FakeLive()
    AgentThread(live, steps).run()
    return goals, live.bridge.finished.sent[-1], live.bridge.progress.sent


def test_steps_run_in_order_until_all_done(monkeypatch):
    goals, outcome, progress = run_steps(monkeypatch, ["Open File Explorer", "click Downloads"], ["done", "done"])
    assert goals == ["Open File Explorer", "click Downloads"]
    assert outcome["status"] == "done" and outcome["step_index"] == 2 and outcome["step_total"] == 2
    assert progress and "step 2 of 2" in progress[0]


def test_a_failed_step_stops_the_rest(monkeypatch):
    goals, outcome, _ = run_steps(monkeypatch, ["Open Word", "click Blank document", "click File"],
                                  ["done", "stop", "done"])
    assert goals == ["Open Word", "click Blank document"]
    assert outcome["status"] == "stop" and outcome["step_index"] == 2
