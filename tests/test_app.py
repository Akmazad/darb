"""End-to-end UI tests with a fake model (no network, no keys)."""

from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from core import coach, llm
from core.scenes import BY_ID, scenes_for

ROOT = Path(__file__).resolve().parents[1]
ENTRY = str(ROOT / "streamlit_app.py")

FAKE_CHAIN = [llm.Provider("Groq", llm.GROQ_BASE, "test", ["openai/gpt-oss-120b"])]


def _turn(n: int) -> coach.Turn:
    return coach.Turn.model_validate({
        "reply": f"أَهْلًا، كَيْفَ أُسَاعِدُكَ؟ {n}", "reply_translation": "Hello, how can I help?",
        "reply_transliteration": "ahlan", "feedback": {"ok": n % 2 == 0, "corrected": "أُرِيدُ أَنْ أَحْذِفَ مُقَرَّرًا",
                                                        "note": "Use أريد for 'I want'." if n else ""},
        "completed_missions": list(range(1, min(n, 3) + 1)),
        "suggestions": [{"arabic": "شُكْرًا", "translation": "Thanks"}, {"arabic": "مِنْ فَضْلِكَ", "translation": "Please"}],
        "new_words": [{"arabic": "مُقَرَّر", "meaning": "course"}], "scene_finished": n >= 3,
    })


@pytest.fixture
def fake(monkeypatch):
    state = {"n": 0, "fail": None}
    monkeypatch.chdir(ROOT)
    st.cache_data.clear()
    monkeypatch.setattr(llm, "providers", lambda g="", m="": FAKE_CHAIN)

    def chat_json(chain, system, messages, schema, timeout=45.0):
        if state["fail"]:
            raise llm.ServiceError(state["fail"])
        if schema is coach.Debrief:
            return coach.Debrief.model_validate({
                "summary": "You handled the desk well.", "task_completion": 100, "accuracy": 72, "vocabulary": 64,
                "fluency": 58, "strengths": ["Clear greeting"], "to_practise": ["Verb أَحْذِفُ"],
                "keep_phrases": [{"arabic": "أُرِيدُ أَنْ أَحْذِفَ مُقَرَّرًا", "translation": "I want to drop a course"}],
            }), "Groq · fake"
        turn = _turn(state["n"])
        state["n"] += 1
        return turn, "Groq · fake"

    monkeypatch.setattr(llm, "chat_json", chat_json)
    monkeypatch.setattr(llm, "speak", lambda *a, **k: (_ for _ in ()).throw(llm.ServiceError("tts_failed")))
    monkeypatch.setattr(llm, "transcribe", lambda *a, **k: "أُرِيدُ مُقَرَّرًا")
    return state


def ok(at: AppTest) -> None:
    assert not at.exception, [e.value for e in at.exception]


def home(role: str = "student") -> AppTest:
    at = AppTest.from_file(ENTRY, default_timeout=30).run()
    ok(at)
    at.button(key=f"role_{role}").click().run()
    ok(at)
    return at


def start_keys(at: AppTest) -> set[str]:
    return {b.key.removeprefix("start_") for b in at.button if b.key and b.key.startswith("start_")}


def test_welcome_asks_who_is_practising(fake):
    at = AppTest.from_file(ENTRY, default_timeout=30).run()
    ok(at)
    assert not start_keys(at)
    assert at.button(key="role_student") and at.button(key="role_faculty")


def test_each_role_sees_its_own_situations(fake):
    at = home("student")
    assert start_keys(at) == {s.id for s in scenes_for("student")}
    assert "registrar" in start_keys(at) and "first_lecture" not in start_keys(at)
    at.button(key="switch_role").click().run()
    at.button(key="role_faculty").click().run()
    ok(at)
    keys = start_keys(at)
    assert {"first_lecture", "leave", "appointment", "pharmacy"} <= keys and "registrar" not in keys


def test_filter_and_search(fake):
    at = home("faculty")
    at.pills(key="cat").set_value("health").run()
    ok(at)
    assert start_keys(at) and all(BY_ID[k].category == "health" for k in start_keys(at))
    at.pills(key="cat").set_value(None).run()
    at.text_input(key="q").input("leave").run()
    ok(at)
    assert "leave" in start_keys(at) and "parking" not in start_keys(at)
    at.text_input(key="q").input("zzzz").run()
    ok(at)
    assert not start_keys(at)


def test_no_key_disables_start(monkeypatch):
    monkeypatch.chdir(ROOT)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    st.cache_data.clear()
    at = AppTest.from_file(ENTRY, default_timeout=30).run()
    at.button(key="role_student").click().run()
    ok(at)
    assert at.button(key="start_registrar").disabled


def test_full_conversation_flow(fake):
    at = home("student")
    at.segmented_control(key="p_gender").set_value("f").run()
    at.button(key="start_registrar").click().run()
    ok(at)
    s = at.session_state["session"]
    assert len(s.lines) == 1 and s.lines[0].speaker == "them"

    at.chat_input(key="composer").set_value("اريد احذف مقرر").run()
    ok(at)
    s = at.session_state["session"]
    assert [ln.speaker for ln in s.lines] == ["them", "you", "them"]
    assert s.lines[1].feedback is not None
    assert s.done == {1}

    # a suggestion pill sends a message too
    pill_key = f"sugg_{len(s.lines)}"
    at.pills(key=pill_key).set_value("شُكْرًا").run()
    ok(at)
    at.chat_input(key="composer").set_value("شكرا جزيلا").run()
    ok(at)
    s = at.session_state["session"]
    assert s.finished and s.done == {1, 2, 3}

    at.button(key="finish").click().run()
    ok(at)
    assert at.session_state["view"] == "debrief"
    assert at.session_state["debrief"].accuracy == 72
    at.button(key="other").click().run()
    ok(at)
    assert at.session_state["view"] == "home"
    assert at.session_state["progress"]["registrar"] == round((100 + 72 + 64 + 58) / 4)
    assert at.button(key="start_registrar").label == "Practise again"


def test_error_keeps_message_for_retry(fake):
    at = home("student")
    at.button(key="start_clinic").click().run()
    fake["fail"] = "rate_limited"
    at.chat_input(key="composer").set_value("عندي صداع").run()
    ok(at)
    s = at.session_state["session"]
    assert [ln.speaker for ln in s.lines] == ["them"]
    assert at.session_state["error"]["text"] == "عندي صداع"
    fake["fail"] = None
    at.button(key="retry").click().run()
    ok(at)
    assert at.session_state["session"].lines[-2].arabic == "عندي صداع"


def test_display_toggles(fake):
    at = home("student")
    at.button(key="start_library").click().run()
    for key in ("show_tr", "show_tl", "harakat"):
        at.toggle(key=key).set_value(not at.toggle(key=key).value).run()
        ok(at)


def test_faculty_scene_runs(fake):
    at = home("faculty")
    at.button(key="start_first_lecture").click().run()
    ok(at)
    s = at.session_state["session"]
    assert s.scene_id == "first_lecture" and s.lines[0].speaker == "them"
    at.chat_input(key="composer").set_value("أنا الدكتور سام وسأدرسكم هذا المقرر").run()
    ok(at)
    assert at.session_state["session"].student_turns == 1
