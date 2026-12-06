"""CLI tests: every module must at least import, and the approval prompt must work.

(This file exists because a syntax error in __main__.py once slipped past
all the other tests, which never imported it.)
"""

import importlib
import pkgutil

import atlas
import evals
from atlas.__main__ import ask_approval
from atlas.providers import ToolCall


def test_every_module_imports():
    for package in (atlas, evals):
        for mod in pkgutil.walk_packages(package.__path__, package.__name__ + "."):
            importlib.import_module(mod.name)


def test_approval_prompt_yes_and_no_with_feedback(monkeypatch, capsys):
    call = ToolCall("1", "save_reply_draft", {"to": "hamza@example.edu", "subject": "Re: hi", "body": "Sure."})

    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    assert ask_approval(call) == (True, "")
    assert "To: hamza@example.edu" in capsys.readouterr().out

    answers = iter(["n", "more formal please"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert ask_approval(call) == (False, "more formal please")


def test_approval_prompt_asks_again_on_anything_but_yes_or_no(monkeypatch, capsys):
    call = ToolCall("1", "save_plan", {"week_start": "2026-12-07", "plan": "..."})
    answers = iter(["draft a reply to Hamza", "", "maybe", "y"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert ask_approval(call) == (True, "")
    assert capsys.readouterr().out.count("Please type y") == 3
