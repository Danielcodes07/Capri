"""Pop-up layout across its states (standby, thinking, answer, error) and the copy button."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from assistant import placement, popup  # noqa: E402

LONG = "\n\n".join(f"{i}. " + "A long paragraph about the screen. " * 6 for i in range(1, 30))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def pop(app):
    p = popup.Popup(translucent=True, animate=False)
    p.setAttribute(Qt.WA_DontShowOnScreen)
    p.set_context("Using: full screen", None, False)
    p.show()
    yield p
    p.close()


def answer(p, text):
    p.start_answer()
    p.set_thinking(True)
    p.append_answer(text)
    p.set_thinking(False)


def fits(p):
    QApplication.processEvents()  # let Qt apply the queued layout requests, as the running app does
    return p.layout().minimumSize().height() <= p.height()


def test_every_state_fits_inside_the_popup(pop):
    assert fits(pop)
    pop.start_answer()
    pop.set_thinking(True)
    assert fits(pop) and "Thinking" in pop.answer.toPlainText()
    pop.append_answer(LONG)
    pop.set_thinking(False)
    assert fits(pop)
    pop.set_status("Could not answer", error=True)
    pop.show_message("**Error.** Something went wrong.")
    assert fits(pop)


def test_long_answer_with_file_and_multiline_question_fits_a_small_screen(pop):
    pop._screen_rects = lambda: (placement.Rect(0, 0, 1093, 566), 1093)
    thumb = QPixmap(120, 80)
    thumb.fill(QColor(200, 210, 220))
    pop.set_context("Using: report.pdf (pages 1 to 4 of 12)", thumb, True)
    pop.input.setPlainText("one\ntwo\nthree\nfour\nfive")
    answer(pop, LONG)
    assert pop.height() <= placement.max_height(pop._screen_rects()[0])
    assert fits(pop)
    assert pop.answer.verticalScrollBar().maximum() > 0  # the answer scrolls instead of squashing the layout


def test_copy_button_only_after_a_finished_answer(pop):
    assert not pop.copy_btn.isVisibleTo(pop)
    pop.start_answer()
    pop.set_thinking(True)
    pop.append_answer("Partial")
    assert not pop.copy_btn.isVisibleTo(pop)
    pop.set_thinking(False)
    assert pop.copy_btn.isVisibleTo(pop)
    pop.start_answer()
    assert not pop.copy_btn.isVisibleTo(pop)


def test_no_copy_button_for_errors_or_empty_answers(pop):
    pop.start_answer()
    pop.set_thinking(True)
    pop.set_thinking(False)
    assert not pop.copy_btn.isVisibleTo(pop)
    assert pop.answer.toPlainText() == ""
    answer(pop, "An answer")
    pop.show_message("**Error.** Could not answer.")
    pop.set_thinking(False)
    assert not pop.copy_btn.isVisibleTo(pop)


def test_copy_puts_plain_answer_text_on_the_clipboard(pop, app):
    answer(pop, "The heading is **Invoices awaiting approval**.")
    pop._copy_answer()
    assert app.clipboard().text() == "The heading is Invoices awaiting approval."
    assert pop.copy_btn.icon == "check"
    pop._reset_copy()
    assert pop.copy_btn.icon == "copy" and pop.copy_btn.hint == "Copy the answer"
