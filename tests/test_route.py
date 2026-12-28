"""One box for everything: each message is answered from the screen, done on the computer, split into steps by the
planner model, or explained as something Capri can't do."""
import pytest

from core.route import route


@pytest.mark.parametrize("message", [
    "What is the main heading on this screen?", "summarise this page", "explain this error",
    "translate this to French", "give me a summary", "help me understand this graph",
    "list the items in this table", "compare these two products", "proofread this paragraph",
    "write a caption for this photo", "write an email to my boss", "draft a reply to this message",
    "How do I open Word?", "what should I click to export this?", "hello", "thanks",
])
def test_questions_and_requests_for_words_are_answered(message):
    assert route(message).kind == "answer"


@pytest.mark.parametrize("message", [
    "open Word", "click Downloads", "go to youtube.com", "search YouTube for lofi music", "close Notepad",
    "scroll down", "press enter", "Approve invoice INV-1042 for Northwind Traders",
    "open File Explorer, then click Downloads",
])
def test_things_to_do_on_the_computer_are_acted_on(message):
    result = route(message)
    assert result.kind == "act" and result.assessment.supported


def test_requests_the_rules_cant_read_go_to_the_planner_model_if_it_is_installed():
    assert route("check my email").kind == "plan"
    assert route("the program I use for budgets").kind == "plan"
    assert route("check my email", can_plan=False).kind == "answer"


@pytest.mark.parametrize("message, says", [
    ("type hello in the search box", "I can't type text."),
    ("write hello in notepad", "I can't type text."),
    ("drag the file to the bin", "can't drag"),
    ("press alt+f4", "Alt+F4"),
])
def test_actions_capri_cant_do_are_explained(message, says):
    result = route(message)
    assert result.kind == "limit" and says in result.assessment.text()


def test_with_a_file_attached_searches_and_vague_requests_are_about_the_file():
    assert route("find the price of the blue shoes", attached=True).kind == "answer"
    assert route("check my email", attached=True).kind == "answer"
    assert route("open Word", attached=True).kind == "act"


@pytest.mark.parametrize("message", ["and the second one?", "more detail", "shorter please", "the first one",
                                     "and in French?", "that one"])
def test_short_follow_ups_are_answered_during_a_conversation(message):
    assert route(message, in_conversation=True).kind == "answer"
    assert route(message).kind == "plan"


@pytest.mark.parametrize("message, kind", [("open word", "act"), ("and open word", "act"),
                                           ("check my email", "plan"), ("and type hello", "limit")])
def test_a_conversation_doesnt_change_requests_to_act(message, kind):
    assert route(message, in_conversation=True).kind == kind
