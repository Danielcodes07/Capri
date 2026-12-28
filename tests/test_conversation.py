from PIL import Image

from assistant.workers import (MEMORY_ANSWER_CHARS, MEMORY_IDLE_S, MEMORY_TURNS, AskContext, Conversation,
                               question_message)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def screen():
    return AskContext(kind="screen", label="", images=[Image.new("RGB", (4, 4))])


def test_keeps_only_the_last_few_turns():
    chat = Conversation(Clock())
    chat.fresh_for(screen())
    for n in range(MEMORY_TURNS + 2):
        chat.add(f"q{n}", f"a{n}")
    assert [q for q, _ in chat.turns()] == [f"q{n}" for n in range(2, MEMORY_TURNS + 2)]


def test_long_answers_are_cut_and_empty_ones_skipped():
    chat = Conversation(Clock())
    chat.add("q", "x" * (MEMORY_ANSWER_CHARS + 50))
    chat.add("stopped", "   ")
    turns = chat.turns()
    assert len(turns) == 1 and len(turns[0][1]) == MEMORY_ANSWER_CHARS + 1 and turns[0][1].endswith("…")


def test_a_new_screenshot_keeps_the_conversation():
    chat = Conversation(Clock())
    chat.fresh_for(screen())
    chat.add("q", "a")
    chat.fresh_for(screen())
    chat.fresh_for(None)
    assert chat.turns() == [("q", "a")]


def test_attaching_something_new_starts_over():
    chat = Conversation(Clock())
    chat.fresh_for(screen())
    chat.add("q", "a")
    chat.fresh_for(AskContext(kind="file", label="report.pdf", text="hi"))
    assert chat.turns() == []
    chat.add("q2", "a2")
    chat.fresh_for(AskContext(kind="file", label="other.pdf", text="hi"))
    assert chat.turns() == []


def test_forgets_after_being_idle():
    clock = Clock()
    chat = Conversation(clock)
    chat.fresh_for(screen())
    chat.add("q", "a")
    clock.now += MEMORY_IDLE_S - 1
    chat.fresh_for(screen())
    assert chat.turns() == [("q", "a")]
    clock.now += MEMORY_IDLE_S + 1
    chat.fresh_for(screen())
    assert chat.turns() == []


def test_question_message_says_to_trust_the_screen_only_when_there_is_history():
    assert question_message("why?", False) == "Question: why?"
    with_history = question_message("why?", True)
    assert with_history.endswith("Question: why?") and "trust what is shown now" in with_history


def test_switching_live_mode_keeps_the_conversation():
    chat = Conversation(Clock())
    chat.fresh_for(screen())
    chat.add("q", "a")
    chat.fresh_for(AskContext(kind="knowledge", label=""))
    assert chat.turns() == [("q", "a")]
