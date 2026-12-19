"""Post-tool continuation reminder (2026-12-19, user-approved options 1+2).

After tool results the model must continue the same answer: the prompt rule
forbids a restart/greeting, and the loop appends a short reminder echoing the
user's request (replaced in place, never accumulated).
"""
from pathlib import Path

from llm.utils import append_continuation_reminder

ROOT = Path(__file__).resolve().parent.parent


def test_reminder_is_replaced_not_accumulated():
    msgs = [{"role": "user", "content": "notlarımı listele"}]
    append_continuation_reminder(msgs, "notlarımı listele")
    assert len(msgs) == 2
    assert msgs[-1]["content"].startswith("[System note: continue the SAME answer")
    assert "notlarımı listele" in msgs[-1]["content"]
    append_continuation_reminder(msgs, "notlarımı listele")
    assert len(msgs) == 2
    append_continuation_reminder(msgs, "yeni istek")
    assert len(msgs) == 2 and "yeni istek" in msgs[-1]["content"]


def test_both_loops_append_it_after_tools():
    for f in ("llm/stream.py", "llm/chat.py"):
        js = (ROOT / f).read_text(encoding="utf-8")
        assert "append_continuation_reminder(current_msgs, _user_request)" in js
        assert "if non_confirm_calls:" in js


def test_prompt_rule_forbids_restart():
    prompt = (ROOT / "prompt.py").read_text(encoding="utf-8")
    assert "CONTINUE the same answer" in prompt
    assert "never greet the user again" in prompt
