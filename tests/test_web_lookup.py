import re

import pytest
from PIL import Image

from assistant import workers
from assistant.workers import AnswerWorker, AskContext
from core.about import ABOUT_CAPRI, is_about_question
from core.intent import assess
from core.route import route
from core.web_lookup import about_screen, clean_term, could_not_answer, points_at_screen, search_query


@pytest.mark.parametrize("answer", ["I cannot answer this question based on the image provided.",
                                    "I cannot determine the weather in Lagos today from this image.", "Not visible.",
                                    "That is not in the document.", ""])
def test_recognises_when_visionpsy2_couldnt_answer(answer):
    assert could_not_answer(answer)


def test_a_real_answer_counts_as_answered():
    assert not could_not_answer("CSV stands for Comma-Separated Values.")


@pytest.mark.parametrize("question", ["What is the amount for INV-9999?", "What is the user's email address?",
                                      "which vendor appears twice", "what error is shown", "what is my balance",
                                      "summarise this page"])
def test_screen_questions_are_recognised_so_they_are_never_searched(question):
    assert about_screen(question)


@pytest.mark.parametrize("question", ["Who won the 2022 World Cup?", "What's the weather in Lagos today?",
                                      "How do I make jollof rice?", "is bitcoin going up"])
def test_general_questions_have_no_screen_clues(question):
    assert not about_screen(question) and not points_at_screen(question)


@pytest.mark.parametrize("question", ["What does this do?", "what does this mean", "What is this?", "explain this",
                                      "What does this button do?", "Can you tell me what this word means?"])
def test_questions_pointing_at_something_on_screen(question):
    assert points_at_screen(question)


def test_search_names_the_thing_the_question_points_at():
    assert search_query("Can you tell me what this word means?", "Ephemeral") == "what Ephemeral means"
    assert search_query("What does this do?", "Export CSV") == "What does Export CSV do"
    assert search_query("Please, who won the 2022 World Cup?") == "who won the 2022 World Cup"


@pytest.mark.parametrize("raw, term", [('"Ephemeral".', "Ephemeral"), ("none", None), ("Not visible", None),
                                       ("the word in the top left corner of the screen near the logo", None), ("", None)])
def test_only_a_short_name_is_searched_for(raw, term):
    assert clean_term(raw) == term


class FakeClient:
    replies: list[str] = []
    sent: list[dict] = []
    needs_screen = "no"

    def __init__(self, cancel=None):
        pass

    def stream(self, images, prompt, max_tokens=768, history=(), follow_up=None, **_):
        FakeClient.sent.append({"history": list(history), "follow_up": follow_up})
        yield FakeClient.replies.pop(0)

    def ask(self, images, prompt, max_tokens=64, grammar=None, **_):
        FakeClient.sent.append({"check": prompt, "images": list(images)})
        return type("Reply", (), {"text": FakeClient.needs_screen})()


class Ready:
    class is_ready:
        @staticmethod
        def wait(_):
            return True


def run_worker(monkeypatch, question, replies, kind="screen", needs_screen="no"):
    FakeClient.replies, FakeClient.sent, FakeClient.needs_screen = list(replies), [], needs_screen
    monkeypatch.setattr(workers, "VisionClient", FakeClient)
    worker = AnswerWorker(Ready, AskContext(kind=kind, label="", images=[Image.new("RGB", (4, 4))]), question,
                          web_fallback=True)
    worker.run()
    return worker


def test_worker_asks_visionpsy2_which_word_then_plans_the_search(monkeypatch):
    worker = run_worker(monkeypatch, "What does this word mean?", ["I can't tell from the screen.", "Ephemeral"])
    assert worker.search == "What does Ephemeral mean" and not worker.search_unclear and not worker.answered
    assert FakeClient.sent[1]["history"][-1][1] == "I can't tell from the screen."


def test_worker_says_when_it_cant_tell_which_word(monkeypatch):
    worker = run_worker(monkeypatch, "What does this word mean?", ["I can't tell from the screen.", "none"])
    assert worker.search is None and worker.search_unclear


def test_worker_doesnt_search_when_the_screen_answered(monkeypatch):
    worker = run_worker(monkeypatch, "What does CSV mean?", ["Comma-Separated Values."])
    assert worker.search is None and len(FakeClient.sent) == 1


def test_unanswered_general_question_is_searched_after_visionpsy2_says_it_needs_no_screen(monkeypatch):
    worker = run_worker(monkeypatch, "Who won the 2022 World Cup?", ["I cannot answer this from the image."])
    assert worker.search == "Who won the 2022 World Cup" and not worker.answered
    assert FakeClient.sent[-1]["images"] == []  # the check never sees the screen


def test_no_search_when_visionpsy2_says_the_question_needs_the_screen(monkeypatch):
    worker = run_worker(monkeypatch, "how do i fix this", ["I cannot tell."], needs_screen="yes")
    assert worker.search is None


def test_screen_questions_are_never_searched_or_checked(monkeypatch):
    worker = run_worker(monkeypatch, "What is the amount for INV-9999?", ["Not visible."])
    assert worker.search is None and len(FakeClient.sent) == 1


def test_a_circled_thing_is_looked_up_even_when_answered(monkeypatch):
    worker = run_worker(monkeypatch, "What does this do?", ["It exports the data.", "Export CSV"], kind="selection")
    assert worker.search == "What does Export CSV do" and worker.answered


def test_on_the_full_screen_an_answered_pointer_question_isnt_searched(monkeypatch):
    worker = run_worker(monkeypatch, "What does this do?", ["It exports the data."])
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


def knowledge_worker(monkeypatch, question, reply, needs_screen="no"):
    FakeClient.replies, FakeClient.sent, FakeClient.needs_screen = [reply], [], needs_screen
    monkeypatch.setattr(workers, "VisionClient", FakeClient)
    worker = AnswerWorker(Ready, AskContext(kind="knowledge", label=""), question, web_fallback=True)
    worker.run()
    return worker


def test_live_mode_off_answers_without_any_image(monkeypatch):
    worker = knowledge_worker(monkeypatch, "What is the capital of Australia?", "Canberra.")
    assert worker.search is None and not worker.needs_live
    assert "own knowledge" in workers.context_prompt(worker.context)


def test_live_mode_off_searches_what_it_doesnt_know(monkeypatch):
    worker = knowledge_worker(monkeypatch, "Who won the 2022 World Cup?", "I don't know.")
    assert worker.search == "Who won the 2022 World Cup" and not worker.needs_live


@pytest.mark.parametrize("question, needs_screen", [("What does this button do?", "no"),
                                                    ("What is the amount for INV-1042?", "no"),
                                                    ("how do i fix this", "yes")])
def test_live_mode_off_suggests_turning_it_on_for_screen_questions(monkeypatch, question, needs_screen):
    worker = knowledge_worker(monkeypatch, question, "I can't see your screen.", needs_screen)
    assert worker.needs_live and worker.search is None


def test_live_mode_off_checks_recent_facts_on_the_web_even_when_answered(monkeypatch):
    worker = knowledge_worker(monkeypatch, "Who won the 2022 World Cup?", "Qatar won.")
    assert worker.search == "Who won the 2022 World Cup" and worker.answered


def test_live_mode_off_never_guesses_what_this_points_at(monkeypatch):
    worker = knowledge_worker(monkeypatch, "What does this button do?", "It does nothing.")
    assert worker.needs_live and worker.search is None
