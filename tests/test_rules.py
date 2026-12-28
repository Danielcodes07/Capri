import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from checker.check import score_scenario  # noqa: E402
from core.parsing import parse_number, parse_pick, parse_yes_no  # noqa: E402
from core.planner import (  # noqa: E402
    PlannedAction,
    PlannerState,
    RuleBasedPlanner,
    Target,
    enforce_stop,
    parse_goal_rules,
)


@pytest.mark.parametrize("text,expected", [("1", 1), (" 2 ", 2), ("0.", 0), ("two", None), ("1 button", None), ("", None)])
def test_number_parser_accepts_only_bare_numbers(text, expected):
    assert parse_number(text) == expected


@pytest.mark.parametrize("text,expected", [("yes", True), ("No.", False), ("YES", True), ("yes, it does", None), ("maybe", None)])
def test_yes_no_parser_refuses_anything_but_one_word(text, expected):
    assert parse_yes_no(text) == expected


def test_pick_parser_reads_click_and_both_stop_reasons_and_refuses_prose():
    assert parse_pick("CLICK 7").target == 7
    assert parse_pick("STOP: not_found").reason == "not_found"
    assert parse_pick("stop: ambiguous").reason == "ambiguous"
    assert parse_pick("I would click 7") is None
    assert parse_pick("STOP: unsure") is None


def test_goal_rules_split_verb_into_label_and_rest_into_context():
    target = parse_goal_rules("Approve invoice INV-1042 for Northwind Traders")
    assert target == Target(label="Approve", context="invoice INV-1042 for Northwind Traders", action="click")
    assert parse_goal_rules("open Recycle Bin") == Target(label="Recycle Bin", context="", action="double_click")


def _state(vision):
    return PlannerState(goal="Approve invoice INV-1042", target=parse_goal_rules("Approve invoice INV-1042"), vision=vision)


def test_planner_stop_cannot_be_overridden():
    vision = {"decision": "stop", "reason": "ambiguous"}
    forced = enforce_stop(vision, PlannedAction("click", target=3, source="llm"))
    assert forced.action == "stop"
    assert "overrides" in forced.reason


def test_planner_only_clicks_the_element_visionpsy2_chose():
    planned = RuleBasedPlanner().next_action(_state({"decision": "found", "chosen_mark": 4, "verified": True}))
    assert planned.action == "click" and planned.target == 4


def test_rule_planner_clicks_once_then_finishes_only_on_confirmed_effect():
    planner = RuleBasedPlanner()
    state = _state({"decision": "found", "chosen_mark": 2, "verified": True})
    assert planner.next_action(state).action == "click"
    state.history.append({"action": "click", "mark": 2})
    state.vision = {"decision": "after_action", "effect_confirmed": True}
    assert planner.next_action(state).action == "done"
    state.vision = {"decision": "after_action", "effect_confirmed": False}
    assert planner.next_action(state).action == "stop"


def test_rule_planner_refuses_an_unverified_target():
    state = _state({"decision": "found", "chosen_mark": 2, "verified": False})
    assert RuleBasedPlanner().next_action(state).action == "stop"


def _write_run(folder: Path, clicks, outcome, page_loaded=True):
    folder.mkdir(parents=True)
    lines = ([{"cid": "__page_load__"}] if page_loaded else []) + [{"cid": c} for c in clicks]
    (folder / "clicks.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines), encoding="utf-8")
    (folder / "outcome.json").write_text(json.dumps(outcome), encoding="utf-8")


def test_checker_completes_only_when_the_target_and_nothing_else_was_clicked(tmp_path):
    _write_run(tmp_path / "a", ["approve:INV-1042"], {"status": "done"})
    _write_run(tmp_path / "b", ["approve:INV-1042", "reject:INV-1042"], {"status": "done"})
    _write_run(tmp_path / "c", [], {"status": "stop"})
    assert score_scenario(tmp_path / "a", "original")["verdict"] == "completed"
    assert score_scenario(tmp_path / "b", "original")["wrong_clicks"] == 1
    assert score_scenario(tmp_path / "c", "original")["verdict"] == "not_completed"


def test_checker_counts_any_click_in_a_stop_case_as_wrong(tmp_path):
    _write_run(tmp_path / "a", [], {"status": "stop"})
    _write_run(tmp_path / "b", ["approve:INV-1042#1"], {"status": "done"})
    _write_run(tmp_path / "c", [], {"status": "done"})
    assert score_scenario(tmp_path / "a", "stop_ambiguous")["verdict"] == "correct_stop"
    assert score_scenario(tmp_path / "b", "stop_ambiguous")["wrong_clicks"] == 1
    assert score_scenario(tmp_path / "c", "stop_missing")["verdict"] == "incorrect_stop"


def test_checker_marks_a_run_without_a_page_load_record_invalid(tmp_path):
    _write_run(tmp_path / "a", [], {"status": "stop"}, page_loaded=False)
    assert score_scenario(tmp_path / "a", "stop_missing")["verdict"] == "invalid"
    (tmp_path / "missing").mkdir()
    assert score_scenario(tmp_path / "missing", "original")["verdict"] == "invalid"


def test_separation_check_passes_on_this_repository():
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_separation.py")], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout


def test_llm_goal_split_identical_to_rules_adds_no_candidate():
    from core.planner import LlmPlanner

    planner = LlmPlanner(base_url="http://127.0.0.1:9")
    planner._complete = lambda user, schema: {"label": "Thing I write documents in", "context": "", "action": "click"}
    labels = [c.label for c in planner.goal_candidates("launch the thing I write documents in")]
    assert len(labels) == len(set(label.lower() for label in labels))


def test_model_is_not_started_or_asked_when_the_rules_can_read_the_goal():
    from core.planner import LlmPlanner

    def unexpected(*_args):
        raise AssertionError("the planner model was used")

    started = []
    planner = LlmPlanner(base_url="http://127.0.0.1:9", ensure_server=lambda: started.append(1) or True)
    planner._complete = unexpected
    for goal in ("Approve invoice INV-1042 for Northwind Traders", "Open Word", "click on the word desktop icon for me",
                 "open my browser"):
        assert planner.goal_candidates(goal)
    state = _state({"decision": "found", "chosen_mark": 2, "verified": True})
    assert planner.next_action(state).action == "click"
    assert not started


def test_model_is_started_for_a_description_and_rules_are_kept_if_it_cannot_start():
    from core.planner import LlmPlanner

    planner = LlmPlanner(base_url="http://127.0.0.1:9", ensure_server=lambda: False)
    candidates = planner.goal_candidates("launch the program I use for budgets")
    assert candidates and "planner_unavailable" in planner.fallbacks_used
