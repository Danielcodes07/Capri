"""Fail if the agent side can see the checker side, or the reverse.

agent/, core/ and assistant/ must not import checker, mention the click log, or
the mock app's logging endpoint. checker/ must not import agent, core or
assistant. Exit code 0 = separated, 1 = violation found.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENT_SIDE = ("agent", "core", "assistant")
CHECKER_SIDE = ("checker",)
FORBIDDEN_TEXT_ON_AGENT_SIDE = re.compile(r"clicks\.jsonl|click_log|click-log|__click|\.benchmark_private|mock_app[/\\.]server")
FORBIDDEN_IMPORTS_ON_AGENT_SIDE = {"checker", "mock_app"}
FORBIDDEN_IMPORTS_ON_CHECKER_SIDE = {"agent", "core", "assistant"}


def imported_roots(source: str) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def scan(folders: tuple[str, ...], banned_imports: set[str], banned_text: re.Pattern | None) -> list[str]:
    problems: list[str] = []
    for folder in folders:
        for path in sorted((ROOT / folder).rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            relative = path.relative_to(ROOT).as_posix()
            for name in sorted(imported_roots(source) & banned_imports):
                problems.append(f"{relative}: imports '{name}'")
            if banned_text is not None:
                for number, line in enumerate(source.splitlines(), start=1):
                    if banned_text.search(line):
                        problems.append(f"{relative}:{number}: refers to the click log or its endpoint")
    return problems


def main() -> int:
    problems = scan(AGENT_SIDE, FORBIDDEN_IMPORTS_ON_AGENT_SIDE, FORBIDDEN_TEXT_ON_AGENT_SIDE)
    problems += scan(CHECKER_SIDE, FORBIDDEN_IMPORTS_ON_CHECKER_SIDE, None)
    if problems:
        print("Separation check FAILED:")
        for problem in problems:
            print("  " + problem)
        return 1
    print("Separation check passed: agent/core/assistant and checker are independent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
