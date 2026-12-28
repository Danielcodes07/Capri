"""Everyday requests become the on-screen label, and the agent opens items the way a person would."""
from pathlib import Path

import pytest
from PIL import Image

from agent import loop as loop_mod
from agent.loop import AgentConfig, AgentRun
from core.actions import DryRunExecutor
from core.logging_utils import RunLogger
from core.marks import Box, Mark
from core.perception import Decision, distinct_elements
from core.planner import LlmPlanner, RuleBasedPlanner, Target, goal_candidates_rules
from core.screen import Capture, Monitor


def labels(goal):
    return [(t.label, t.context, t.action) for t in goal_candidates_rules(goal)]


@pytest.mark.parametrize("goal,first", [
    ("Approve invoice INV-1042 for Northwind Traders", ("Approve", "invoice INV-1042 for Northwind Traders", "click")),
    ("Open the word app for me.", ("Word", "", "double_click")),
    ("click on the word desktop icon for me", ("Word", "", "double_click")),
    ("Can you please open Google Chrome?", ("Google Chrome", "", "double_click")),
    ("Double click the Recycle Bin icon on the desktop", ("Recycle Bin", "", "double_click")),
    ("right click This PC", ("This PC", "", "right_click")),
    ("Click the Submit button", ("Submit", "", "click")),
    ("click the settings icon", ("Settings", "", "click")),
    ("click Copy link", ("Copy link", "", "click")),
    ("Click New tab", ("New tab", "", "click")),
    ("Open File Explorer from the taskbar", ("File Explorer", "", "double_click")),
    ('Click "Save as"', ("Save as", "", "click")),
    ("I'd like you to click 'Word'", ("Word", "", "click")),
    ("Open the icon for Visual Studio Code", ("Visual Studio Code", "", "double_click")),
    ("Could you tap on WhatsApp for me please", ("WhatsApp", "", "click")),
    ("Press OK", ("OK", "", "click")),
    ("click no on that vlc media player pop up on my  screen", ("No", "", "click")),
    ("click OK in the message box", ("OK", "", "click")),
    ("click Yes in the dialog box", ("Yes", "", "click")),
    ("click Save in the Notepad window", ("Save", "", "click")),
    ("Click Now", ("Now", "", "click")),
    ("select the Desktop", ("Desktop", "", "click")),
    ("open Recycle Bin", ("Recycle Bin", "", "double_click")),
])
def test_requests_become_the_on_screen_label(goal, first):
    assert labels(goal)[0] == first


def test_less_cleaned_wording_is_kept_as_a_backup_candidate():
    assert [t[0] for t in labels("Click the Submit button")] == ["Submit", "Submit button"]
    assert labels("Click Approve for INV-1042")[1] == ("Approve", "INV-1042", "click")


def test_requests_without_a_target_give_no_candidates():
    assert labels("click it") == []
    assert labels("please") == []


def test_planner_split_that_restates_the_task_loses_its_context_and_keeps_the_verb():
    planner = LlmPlanner(base_url="http://127.0.0.1:9")
    planner._complete = lambda user, schema: {"label": "Word", "context": "Open the word app", "action": "click"}
    candidates = planner.goal_candidates("Open the word app for me.")
    assert candidates[0] == Target("Word", "", "double_click")
    assert all(c.context == "" for c in candidates)


def test_planner_split_naming_only_a_kind_of_item_is_ignored():
    planner = LlmPlanner(base_url="http://127.0.0.1:9")
    planner._complete = lambda user, schema: {"label": "desktop icon", "context": "", "action": "click"}
    assert [c.label for c in planner.goal_candidates("click on the word desktop icon for me")] == \
        ["Word", "Word desktop icon"]


def test_planner_guess_at_the_on_screen_name_is_tried_last():
    planner = LlmPlanner(base_url="http://127.0.0.1:9")
    planner._complete = lambda user, schema: {"label": "Open", "context": "spreadsheet program", "action": "click",
                                              "screen_name": "Excel app"}
    labels = [c.label for c in planner.goal_candidates("launch the program I use for budgets")]
    assert labels[-1] == "Excel"
    assert "Open" not in labels  # a verb is never a label


def test_planner_guess_is_not_used_for_task_style_goals():
    planner = LlmPlanner(base_url="http://127.0.0.1:9")
    planner._complete = lambda user, schema: {"label": "Approve", "context": "invoice INV-1042 for Northwind Traders",
                                              "action": "click", "screen_name": "Invoice Approval Form"}
    labels = [c.label for c in planner.goal_candidates("Approve invoice INV-1042 for Northwind Traders")]
    assert "Invoice Approval Form" not in labels


def test_two_boxes_on_one_icon_count_as_one_element():
    by_id = {1: Mark(1, Box(120, 270, 46, 30)), 2: Mark(2, Box(118, 262, 50, 62)), 3: Mark(3, Box(600, 300, 50, 60))}
    assert distinct_elements([1, 2], by_id) == [2]
    assert distinct_elements([1, 2, 3], by_id) == [2, 3]  # a separate element elsewhere is still a second match


class FoundOnce:
    """Stand-in perceiver: finds the target at `box`, then reports that opening it worked."""

    def __init__(self, box):
        self.box = box

    def locate(self, image, target, step, alternatives=()):
        return Decision("found", chosen_mark=1, box=self.box, verified=True, label_matches=[1], full_count=1,
                        target=target)

    def opened_confirmed(self, image, target, step):
        return True


def run_open(tmp_path: Path, box: Box, screens: list[Image.Image]) -> DryRunExecutor:
    monitor = Monitor(0, 0, 1920, 1080)
    shots = iter(screens)
    last = {"image": screens[0]}

    def capture():
        last["image"] = next(shots, last["image"])
        return Capture(last["image"], monitor)

    executor = DryRunExecutor()
    run = AgentRun(goal="Open Word", perceiver=FoundOnce(box), planner=RuleBasedPlanner(), executor=executor,
                   logger=RunLogger(tmp_path, save_images=False), capture_screen=capture, settings=AgentConfig())
    outcome = run.run()
    assert outcome["status"] == "done", outcome
    return executor


def test_open_double_clicks_a_desktop_icon_and_waits_for_the_window(tmp_path, monkeypatch):
    monkeypatch.setattr(loop_mod.time, "sleep", lambda s: None)
    desktop = Image.new("RGB", (1920, 1080), (20, 30, 60))
    loading = desktop.copy()
    opened = Image.new("RGB", (1920, 1080), (240, 240, 240))
    screens = [desktop, desktop, loading, loading, opened, opened]
    executor = run_open(tmp_path, Box(118, 262, 50, 90), screens)
    assert [p["kind"] for p in executor.performed] == ["double_click"]


def test_open_uses_a_single_click_on_the_taskbar(tmp_path, monkeypatch):
    monkeypatch.setattr(loop_mod.time, "sleep", lambda s: None)
    desktop = Image.new("RGB", (1920, 1080), (20, 30, 60))
    opened = Image.new("RGB", (1920, 1080), (240, 240, 240))
    executor = run_open(tmp_path, Box(1160, 1036, 40, 36), [desktop, desktop, opened, opened])
    assert [p["kind"] for p in executor.performed] == ["click"]
