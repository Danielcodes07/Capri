"""Agent mode checks a request before acting: split it into click steps, or say why not and what to try."""
import pytest

from core.intent import CAPABILITY, MAX_PLAN_STEPS, assess, split_steps
from core.planner import goal_candidates_rules


@pytest.mark.parametrize("goal, steps", [
    ("Approve invoice INV-1042 for Northwind Traders", ["Approve invoice INV-1042 for Northwind Traders"]),
    ("Open the word app for me.", ["Open the word app for me"]),
    ("Open File Explorer and then click Downloads", ["Open File Explorer", "click Downloads"]),
    ("Can you please open Chrome, then click the profile icon", ["Can you please open Chrome", "click the profile icon"]),
    ("Click Terms and Conditions", ["Click Terms and Conditions"]),
    ("Click Read more", ["Click Read more"]),
    ("Press OK", ["Press OK"]),
])
def test_doable_requests_become_click_steps(goal, steps):
    result = assess(goal)
    assert result.supported and result.steps == steps


@pytest.mark.parametrize("goal, says", [
    ("type hello world", "can't type"),
    ("search for cats", "can't type"),
    ("scroll down", "can't scroll"),
    ("drag the file to the recycle bin", "can't drag"),
    ("press enter", "keyboard keys"),
    ("press ctrl+c", "keyboard keys"),
    ("go to youtube.com", "web addresses"),
    ("shut down the computer", "shut down"),
    ("close Word", "close or resize"),
    ("what is on my screen?", "question"),
    ("click it", "couldn't tell what to click"),
    ("", "Tell me what to click"),
])
def test_limits_are_named_with_something_to_try_instead(goal, says):
    result = assess(goal)
    assert not result.supported
    assert says in result.message
    assert result.suggestion
    text = result.text()
    assert CAPABILITY in text and result.suggestion in text


def test_doable_part_of_a_mixed_request_is_offered():
    result = assess("open Word and type a letter to my boss")
    assert not result.supported and "can't type" in result.message
    assert "I can do this part: `open Word`" in result.suggestion


def test_how_do_i_question_offers_to_do_it():
    result = assess("How do I open Word?")
    assert not result.supported and "`open Word`" in result.suggestion


def test_too_many_steps_suggests_the_first_ones():
    goal = " then ".join(f"click Item{i}" for i in range(MAX_PLAN_STEPS + 1))
    result = assess(goal)
    assert not result.supported and "Start with:" in result.suggestion


def test_and_inside_a_label_does_not_split():
    assert split_steps("Open Word, Excel and PowerPoint") == ["Open Word, Excel and PowerPoint"]


@pytest.mark.parametrize("goal, first_labels", [
    ("open my browser", ["Google Chrome", "Microsoft Edge"]),
    ("open the spreadsheet app", ["Excel"]),
    ("open the trash", ["Recycle Bin", "Trash"]),
    ("Open File Explorer", ["File Explorer"]),
])
def test_described_items_try_the_names_shown_on_screen(goal, first_labels):
    labels = [t.label for t in goal_candidates_rules(goal)]
    assert labels[:len(first_labels)] == first_labels
