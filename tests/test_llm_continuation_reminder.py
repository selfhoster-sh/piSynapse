"""Post-tool continuation reminder (2026-12-19, user-approved options 1+2).

After tool results the model must continue the same answer: the prompt rule
forbids a restart/greeting, and the loop appends a short reminder echoing the
user's request (replaced in place, never accumulated).
"""
from pathlib import Path

from llm.utils import append_continuation_reminder, detect_language_name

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


def test_detects_common_input_languages():
    cases = {
        "Bugün hava nasıl?": "Turkish",
        "What is the weather like today?": "English",
        "Wie ist das Wetter heute?": "German",
        "Quel temps fait-il aujourd hui ?": "French",
        "¿Qué tiempo hace hoy?": "Spanish",
        "Che tempo fa oggi?": "Italian",
        "Como está o tempo hoje?": "Portuguese",
        "Hoe is het weer vandaag?": "Dutch",
        "Jaka jest dzisiaj pogoda?": "Polish",
        "Bagaimana cuaca hari ini?": "Indonesian",
        "Какая сегодня погода?": "Russian",
        "Яка сьогодні погода?": "Ukrainian",
        "كيف الطقس اليوم؟": "Arabic",
        "今天天气怎么样？": "Chinese",
        "今日の天気はどうですか？": "Japanese",
        "오늘 날씨가 어때요?": "Korean",
        "आज मौसम कैसा है?": "Hindi",
    }
    for text, expected in cases.items():
        assert detect_language_name(text) == expected, text
    assert detect_language_name("😊") is None
    assert detect_language_name("") is None


def test_reminder_anchors_input_language_after_tool_result():
    # Regression (2026-12-28): a Turkish tool result ("İzmir: 9.1°C, Kapalı,
    # feels like 7.9°C") made English/Italian/Hindi turns answer in Turkish.
    # The post-tool reminder must name the detected input language.
    for text, name in [
        ("What is the weather like today?", "English"),
        ("Che tempo fa oggi?", "Italian"),
        ("आज मौसम कैसा है?", "Hindi"),
        ("Bugün hava nasıl?", "Turkish"),
    ]:
        msgs = []
        append_continuation_reminder(msgs, text)
        content = msgs[-1]["content"]
        assert content.startswith("[System note: continue the SAME answer")
        assert content.endswith("(" + name + ").")
        assert text in content


def test_reminder_without_detectable_language_uses_generic_anchor():
    msgs = []
    append_continuation_reminder(msgs, "😊")
    content = msgs[-1]["content"]
    assert "Reply only in the language of the user's request above" in content
    assert "tool results may use another language" in content


def test_prompt_carries_general_evidence_standard():
    import prompt as pm

    main = pm.get_system_prompt()
    group = pm.get_tool_system_prompt("weather")
    for text in (main, group):
        assert "EVIDENCE STANDARD:" in text
        assert "A recorded attribute does not imply an unrecorded one" in text
        assert "Present inferences as inferences" in text
        assert "Be honest" not in text
        assert "If you don't know" not in text
