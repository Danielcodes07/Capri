import re

import pytest
from PIL import Image

from assistant import workers
from assistant.workers import AnswerWorker, AskContext
from core.about import ABOUT_CAPRI, is_about_question
from core.intent import assess
from core.route import route
from core.web_lookup import clean_term, needs_web, points_at_screen, search_query


@pytest.mark.parametrize("question, answer", [
    ("Who founded Copperleaf Logistics?", "I cannot determine who founded Copperleaf Logistics from this image."),
    ("What does this word mean?", "I can't tell which word you mean."),
    ("Can you tell me what this app does?", "It is not clear from the screen."),
    ("what is a mutex", "The screen does not explain it."),
])
def test_knowledge_questions_capri_couldnt_answer_go_to_the_web(question, answer):
    assert needs_web(question, answer)


@pytest.mark.parametrize("question, answer", [
    ("What is the user's email address?", "Not visible."),  # about the screen: the web can't know it
    ("What is the amount for INV-1038?", "Not visible."),
    ("What does CSV mean?", "CSV stands for Comma-Separated Values."),  # answered
    ("What do I do next?", "It is not clear."),
])
def test_screen_questions_and_answered_ones_dont(question, answer):
    assert not needs_web(question, answer)


def test_search_names_the_thing_the_question_points_at():
    assert points_at_screen("What does this word mean?") and not points_at_screen("What does CSV mean?")
    assert search_query("Can you tell me what this word means?", "Ephemeral") == "what Ephemeral means"
    assert search_query("Please, who founded Copperleaf Logistics?") == "who founded Copperleaf Logistics"
    assert search_query("what does it do", "Lumen") == "Lumen what does it do"


@pytest.mark.parametrize("raw, term", [('"Ephemeral".', "Ephemeral"), ("none", None), ("Not visible", None),
                                       ("the word in the top left corner of the screen near the logo", None), ("", None)])
def test_only_a_short_name_is_searched_for(raw, term):
    assert clean_term(raw) == term


class FakeClient:
    replies: list[str] = []
    sent: list[dict] = []

    def __init__(self, cancel=None):
        pass

    def stream(self, images, prompt, max_tokens=768, history=(), follow_up=None, **_):
        FakeClient.sent.append({"history": list(history), "follow_up": follow_up})
        yield FakeClient.replies.pop(0)


class Ready:
    class is_ready:
        @staticmethod
        def wait(_):
            return True


def run_worker(monkeypatch, question, replies):
    FakeClient.replies, FakeClient.sent = list(replies), []
    monkeypatch.setattr(workers, "VisionClient", FakeClient)
    worker = AnswerWorker(Ready, AskContext(kind="screen", label="", images=[Image.new("RGB", (4, 4))]), question,
                          web_fallback=True)
    worker.run()
    return worker


def test_worker_asks_visionpsy2_which_word_then_plans_the_search(monkeypatch):
    worker = run_worker(monkeypatch, "What does this word mean?", ["I can't tell from the screen.", "Ephemeral"])
    assert worker.search == "What does Ephemeral mean" and not worker.search_unclear
    assert FakeClient.sent[1]["history"][-1][1] == "I can't tell from the screen."


def test_worker_says_when_it_cant_tell_which_word(monkeypatch):
    worker = run_worker(monkeypatch, "What does this word mean?", ["I can't tell from the screen.", "none"])
    assert worker.search is None and worker.search_unclear


def test_worker_doesnt_search_when_the_screen_answered(monkeypatch):
    worker = run_worker(monkeypatch, "What does CSV mean?", ["Comma-Separated Values."])
    assert worker.search is None and len(FakeClient.sent) == 1


@pytest.mark.parametrize("message", ["what can you do?", "What are your capabilities", "Capri, what can you do",
                                     "help", "what else can you do", "who are you", "how can you help me",
                                     "what can I ask you", "what features do you have"])
def test_questions_about_capri_get_the_capabilities_answer(message):
    assert is_about_question(message) and route(message).kind == "about"


@pytest.mark.parametrize("message", ["help me understand this", "what can I do about this error?",
                                     "what does this app do?", "what is this"])
def test_questions_about_the_screen_are_not_about_capri(message):
    assert route(message).kind != "about"


def test_every_example_command_in_the_capabilities_answer_works():
    actions = ABOUT_CAPRI.split("**Do things on your computer**")[1].split("**Good to know**")[0]
    examples = re.findall(r'"([^"]+)"', actions)
    assert len(examples) >= 8
    assert all(assess(example).supported for example in examples), examples
