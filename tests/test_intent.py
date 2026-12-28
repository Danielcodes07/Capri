"""Agent mode reads a request before acting: everyday phrasing becomes the quickest sure steps, and anything it
won't do is named with something to try instead."""
import pytest

from core.intent import CAPABILITY, MAX_PLAN_STEPS, assess, assess_steps, parse_step, split_steps
from core.planner import command_from_plan, goal_candidates_rules


def kinds(goal):
    result = assess(goal)
    assert result.supported, (goal, result.message)
    return [(s.kind, s.target, s.text) for s in result.steps]


@pytest.mark.parametrize("goal, steps", [
    ("Approve invoice INV-1042 for Northwind Traders",
     [("click", "Approve invoice INV-1042 for Northwind Traders", "")]),
    ("Click Terms and Conditions", [("click", "Click Terms and Conditions", "")]),
    ("Click Save and Exit", [("click", "Click Save and Exit", "")]),
    ("Press OK", [("click", "Press OK", "")]),
    ("press home", [("click", "press home", "")]),       # a "Home" button, not the Home key
    ("play the video", [("click", "click Play", "")]),
    ("Open File Explorer and then click Downloads",
     [("open_app", "Open File Explorer", ""), ("click", "click Downloads", "")]),
])
def test_on_screen_targets_become_click_steps(goal, steps):
    assert kinds(goal) == steps


@pytest.mark.parametrize("goal, kind, target, text", [
    ("go to youtube.com", "open_url", "https://youtube.com", ""),
    ("visit https://example.org/a?b=1", "open_url", "https://example.org/a?b=1", ""),
    ("show me reddit", "open_url", "https://www.reddit.com", ""),
    ("search YouTube for lo-fi music", "search", "youtube", "lo-fi music"),
    ("find me a video about cats on youtube", "search", "youtube", "a video about cats"),
    ("search for restaurants in London", "search", "", "restaurants in London"),
    ("google how tall is everest", "search", "", "how tall is everest"),
    ("play bohemian rhapsody", "search", "youtube", "bohemian rhapsody"),
    ("close Notepad", "window", "Notepad", "close"),
    ("close this window", "window", "this window", "close"),
    ("minimise chrome", "window", "chrome", "minimize"),
    ("switch to Excel", "window", "Excel", "focus"),
    ("show the desktop", "window", "", "show_desktop"),
    ("close this tab", "key", "", "ctrl+w"),
    ("open a new tab", "key", "", "ctrl+t"),
    ("go back", "key", "", "alt+left"),
    ("refresh the page", "key", "", "f5"),
    ("save", "key", "", "ctrl+s"),
    ("press enter", "key", "", "enter"),
    ("press Ctrl + C", "key", "", "ctrl+c"),
    ("press the down arrow", "key", "", "down"),
    ("scroll down", "scroll", "", "down"),
    ("type hello world in the search box", "type", "search box", "hello world"),
    ("fill in the email field with sam@example.com", "type", "email field", "sam@example.com"),
])
def test_everyday_requests_use_the_quickest_route(goal, kind, target, text, monkeypatch):
    monkeypatch.setattr("core.intent.sys.platform", "win32")
    assert kinds(goal) == [(kind, target, text)]


def test_open_tries_the_names_shown_on_screen_and_keeps_the_wording_for_an_icon_search():
    step = assess("Open the word app for me.").steps[0]
    assert step.kind == "open_app" and step.names[0] == "Word"
    assert step.target == "Open the word app for me"
    assert assess("open my browser").steps[0].names[:2] == ("Google Chrome", "Microsoft Edge")
    assert assess("open the File menu").steps[0].kind == "click"   # a menu, not an app


def test_typing_keeps_quoted_text_whole_and_finds_the_window_or_box():
    step = assess('type "I came, I saw and I left" in Notepad').steps[0]
    assert (step.kind, step.text, step.window, step.target) == ("type", "I came, I saw and I left", "Notepad", "")
    step = assess("type I live in London").steps[0]
    assert step.text == "I live in London" and not step.window and not step.target
    step = assess("type youtube.com in the address bar and press enter").steps[0]
    assert step.focus_key == "ctrl+l" and step.enter and step.text == "youtube.com"


def test_steps_merge_into_fewer_surer_ones():
    steps = assess("click the search box and type cats and press enter").steps
    assert len(steps) == 1 and (steps[0].kind, steps[0].target, steps[0].text, steps[0].enter) == \
        ("type", "Search box", "cats", True)
    steps = assess("open chrome and go to github.com").steps
    assert len(steps) == 1 and (steps[0].kind, steps[0].browser) == ("open_url", "chrome")
    steps = assess("open youtube and search for cats").steps
    assert [(s.kind, s.target, s.text) for s in steps] == [("search", "youtube", "cats")]
    steps = assess("go to youtube.com and search for cats").steps
    assert [(s.kind, s.target) for s in steps] == [("search", "youtube")]
    steps = assess("click New Document and type hello").steps
    assert [s.kind for s in steps] == ["click", "type"]   # a button, not a box: typed where the cursor ends up


def test_passwords_are_masked_and_always_ask():
    for goal in ("type my password hunter2 in the password field", "enter hunter2 as my password",
                 "click the password box and type hunter2"):
        step = assess(goal).steps[0]
        assert step.kind == "type" and step.secret and step.text == "hunter2", goal
        assert step.sensitive
        assert "hunter2" not in step.said and "hunter2" not in step.describe()
        assert "7 characters" in step.describe()


def test_sensitive_requests_make_their_clicks_and_typing_ask():
    steps = assess("go to paypal.com and click Send money").steps
    assert steps[0].kind == "open_url" and not steps[0].sensitive      # opening a page is harmless
    assert steps[1].kind == "click" and steps[1].sensitive
    assert assess("click Delete").steps[0].sensitive
    assert not assess("click Downloads").steps[0].sensitive


@pytest.mark.parametrize("goal, says", [
    ("write an email to my boss", "don't write emails"),
    ("drag the file to the recycle bin", "can't drag"),
    ("scroll until you see Pricing", "can't scroll until"),
    ("scroll left", "only scroll up or down"),
    ("press alt+f4", "don't press Alt+F4"),
    ("press escape", "Esc is how you stop me"),
    ("press delete", "don't press Delete"),
    ("visit file:///etc/passwd", "only open http and https"),
    ("go to javascript:alert(1)", "only open http and https"),
    ("close all windows", "one window at a time"),
    ("shut down the computer", "shut down"),
    ("type my password", "don't know your passwords"),
    ("what is on my screen?", "question"),
    ("click it", "couldn't tell what to click"),
    ("", "Tell me what to do"),
])
def test_limits_are_named_with_something_to_try_instead(goal, says):
    result = assess(goal)
    assert not result.supported
    assert says in result.message
    assert result.suggestion
    text = result.text()
    assert CAPABILITY in text and result.suggestion in text


def test_unreadable_requests_go_to_the_planner_model():
    for goal in ("log in to my gmail", "check my email", "buy the cheapest phone on amazon"):
        result = assess(goal)
        assert not result.supported and result.needs_model, goal


def test_planner_steps_are_checked_by_the_same_rules():
    commands = [command_from_plan(item) for item in (
        {"do": "open_website", "what": "mail.google.com", "text": ""},
        {"do": "click", "what": "Sign in", "text": ""},
    )]
    result = assess_steps("log in to my gmail", commands, from_model=True)
    assert result.supported and [s.kind for s in result.steps] == ["open_url", "click"]
    assert result.steps[1].sensitive                      # a sign-in always asks
    bad = assess_steps("x", [command_from_plan({"do": "press_key", "what": "alt+f4", "text": ""})], from_model=True)
    assert not bad.supported and not bad.needs_model
    assert command_from_plan({"do": "type", "what": "search", "text": 'say "hi"'}) == "type 'say \"hi\"' in the search box"


def test_doable_part_of_a_mixed_request_is_offered():
    result = assess("open Word and drag the file to the bin")
    assert not result.supported and "can't drag" in result.message
    assert "I can do this part: `open Word`" in result.suggestion


def test_how_do_i_question_offers_to_do_it():
    result = assess("How do I open Word?")
    assert not result.supported and "`open Word`" in result.suggestion


def test_too_many_steps_suggests_the_first_ones():
    goal = " then ".join(f"click Item{i}" for i in range(MAX_PLAN_STEPS + 1))
    result = assess(goal)
    assert not result.supported and "Start with:" in result.suggestion


def test_and_inside_a_label_or_quotes_does_not_split():
    assert split_steps("Open Word, Excel and PowerPoint") == ["Open Word, Excel and PowerPoint"]
    assert split_steps('type "salt and pepper" and press enter') == ['type "salt and pepper"', "press enter"]


@pytest.mark.parametrize("goal, first_labels", [
    ("open my browser", ["Google Chrome", "Microsoft Edge"]),
    ("open the spreadsheet app", ["Excel"]),
    ("open the trash", ["Recycle Bin", "Trash"]),
    ("Open File Explorer", ["File Explorer"]),
])
def test_described_items_try_the_names_shown_on_screen(goal, first_labels):
    labels = [t.label for t in goal_candidates_rules(goal)]
    assert labels[:len(first_labels)] == first_labels


def test_parse_step_returns_none_for_unknown_wording():
    assert parse_step("do the thing with the stuff") is None
