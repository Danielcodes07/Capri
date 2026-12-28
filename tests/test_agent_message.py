"""The message shown when an agent-mode run ends: short, plain, no logs or planner reasoning."""
import os
import threading

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from assistant import live_agent  # noqa: E402
from assistant.live_agent import AgentThread, outcome_message  # noqa: E402
from core.intent import assess  # noqa: E402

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


def test_finished_steps_say_what_they_did():
    assert outcome_message({"status": "done", "label": "Downloads", "action": "click"}) == "**Clicked “Downloads”.**"
    assert outcome_message({"status": "done", "say": "Opened youtube.com."}) == "**Opened youtube.com.**"
    assert outcome_message({"status": "done", "step_index": 2, "step_total": 2,
                            "says": ["Opened File Explorer.", "Clicked “Downloads”."]}) == \
        "**Done.** Opened File Explorer. Clicked “Downloads”."


def test_cancelled_and_window_problems_are_plain():
    assert outcome_message({"status": "stop", "declined": True}) == "**Cancelled.** Nothing was done."
    message = outcome_message({"status": "stop", "say": "I couldn't find an open window called “Paint”. Open now: “A”."})
    assert message == "**I couldn't find an open window called “Paint”.** Open now: “A”."
    assert outcome_message({"status": "unsupported", "text": "**I couldn't work out steps for that.**"}) == \
        "**I couldn't work out steps for that.**"


class FakeSignal:
    def __init__(self):
        self.sent = []

    def emit(self, *values):
        self.sent.append(values[-1])  # the first value is the sending AgentThread


class FakeLive:
    def __init__(self):
        self.bridge = type("Bridge", (), {"finished": FakeSignal(), "progress": FakeSignal()})()
        ready = threading.Event()
        ready.set()
        self.assistant = type("Assistant", (), {"starter": type("S", (), {"is_ready": ready})(), "models": None,
                                                "settings": {"agent_save_screenshots": False}})()
        self.capture_without_ui = self.approve = self.launcher = self.windows = None
        self.work_window = lambda: None

    def record_window(self):
        pass

    def full_control(self):
        return False


def run_steps(monkeypatch, tmp_path, goal, statuses):
    goals = []

    def fake_run(target):
        goals.append(target)
        return {"status": statuses[len(goals) - 1], "steps": 1}

    monkeypatch.setattr(live_agent, "run_goal", lambda goal, folder, *a, **k: fake_run(goal))
    monkeypatch.setattr(live_agent, "run_direct", lambda step, desk, logger: fake_run(step.describe()))
    monkeypatch.setattr(live_agent, "RealExecutor", lambda: object())
    monkeypatch.setattr(live_agent, "STEP_PAUSE_S", 0)
    monkeypatch.setattr(live_agent.config, "RUNS_DIR", tmp_path)
    live = FakeLive()
    AgentThread(live, assess(goal).steps).run()
    return goals, live.bridge.finished.sent[-1], live.bridge.progress.sent


def test_steps_run_in_order_until_all_done(monkeypatch, tmp_path):
    goals, outcome, progress = run_steps(monkeypatch, tmp_path, "Open File Explorer and then click Downloads", ["done", "done"])
    assert goals == ["Open File Explorer", "click Downloads"]
    assert outcome["status"] == "done" and outcome["step_index"] == 2 and outcome["step_total"] == 2
    assert progress and "step 2 of 2" in progress[0]


def test_a_failed_step_stops_the_rest(monkeypatch, tmp_path):
    goals, outcome, _ = run_steps(monkeypatch, tmp_path, "click Word, then click Blank document, then click File",
                                  ["done", "stop", "done"])
    assert goals == ["click Word", "click Blank document"]
    assert outcome["status"] == "stop" and outcome["step_index"] == 2


def test_an_app_that_is_not_installed_is_looked_for_on_screen(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(live_agent.config, "RUNS_DIR", tmp_path)
    monkeypatch.setattr(live_agent, "run_direct", lambda step, desk, logger: {"status": "unresolved"})
    monkeypatch.setattr(live_agent, "run_goal", lambda goal, folder, *a, **k: calls.append(goal) or {"status": "done"})
    monkeypatch.setattr(live_agent, "RealExecutor", lambda: object())
    live = FakeLive()
    AgentThread(live, assess("open Fooapp").steps).run()
    assert calls == ["open Fooapp"]
    assert live.bridge.finished.sent[-1]["status"] == "done"


def test_a_stopped_run_reports_interrupted_and_skips_the_rest(monkeypatch, tmp_path):
    goals = []
    holder = {}

    def fake_run(target):
        goals.append(target)
        holder["thread"].stop()          # the user presses Stop during the first step
        return {"status": "done", "steps": 1}

    monkeypatch.setattr(live_agent, "run_goal", lambda goal, folder, *a, **k: fake_run(goal))
    monkeypatch.setattr(live_agent, "run_direct", lambda step, desk, logger: fake_run(step.describe()))
    monkeypatch.setattr(live_agent, "RealExecutor", lambda: object())
    monkeypatch.setattr(live_agent, "STEP_PAUSE_S", 0)
    monkeypatch.setattr(live_agent.config, "RUNS_DIR", tmp_path)
    live = FakeLive()
    holder["thread"] = thread = AgentThread(live, assess("click Word, then click File").steps)
    thread.run()
    assert goals == ["click Word"]
    assert live.bridge.finished.sent[-1]["status"] == "interrupted"


class FakePopup:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *args, **kwargs: self.calls.append(name)

    def isVisible(self):
        return True


def test_a_stopped_run_can_no_longer_change_the_pop_up():
    agent = live_agent.LiveAgent.__new__(live_agent.LiveAgent)
    agent.popup = FakePopup()
    old = AgentThread(FakeLive(), [])
    new = AgentThread(FakeLive(), [])
    old.stop()
    agent.thread = new
    agent._progress(old, "step 2 of 2")
    agent._finished(old, {"status": "done"})
    assert agent.popup.calls == []
    agent._progress(new, "step 2 of 2")
    assert "show_message" in agent.popup.calls


def test_a_request_with_nothing_to_do_on_the_computer_is_answered_instead():
    asked = []
    agent = live_agent.LiveAgent.__new__(live_agent.LiveAgent)
    agent.popup = FakePopup()
    agent.highlight = type("H", (), {"hide": lambda _s: None})()
    agent.assistant = type("A", (), {"answer": lambda _s, question: asked.append(question)})()
    thread = AgentThread(FakeLive(), None, goal="what's the weather like in this picture")
    agent.thread = thread
    agent._finished(thread, {"status": "answer_instead"})
    assert asked == ["what's the weather like in this picture"]


def test_capri_steps_out_of_the_way_before_every_click_key_or_scroll():
    events = []

    class Inner:
        name = "real"

        def perform(self, kind, capture, px, py, text=""):
            events.append(kind)

    executor = live_agent.OutOfTheWay(Inner(), lambda: events.append("hide"), lambda: events.append("show"))
    for kind in ("click", "key", "scroll"):
        executor.perform(kind, None, 1, 1)
    assert events == ["hide", "click", "show", "hide", "key", "show", "hide", "scroll", "show"]
    assert executor.name == "real"


def test_capri_comes_back_even_if_the_action_fails():
    events = []

    class Broken:
        name = "real"

        def perform(self, *args, **kwargs):
            raise RuntimeError("mouse error")

    executor = live_agent.OutOfTheWay(Broken(), lambda: events.append("hide"), lambda: events.append("show"))
    with pytest.raises(RuntimeError):
        executor.perform("click", None, 1, 1)
    assert events == ["hide", "show"]
