"""End-to-end UI tests with a fake model (no network, no keys)."""

from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from core import coach, llm
from core.scenes import BY_ID, make_scene, scenes_for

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


@pytest.fixture(autouse=True)
def fresh_db(monkeypatch, tmp_path):
    monkeypatch.setenv("DARB_DB", str(tmp_path / "test.db"))
    st.cache_resource.clear()
    yield
    st.cache_resource.clear()


@pytest.fixture
def fake(monkeypatch):
    state = {"n": 0, "fail": None}
    monkeypatch.chdir(ROOT)
    st.cache_data.clear()
    monkeypatch.setattr(llm, "providers", lambda g="", m="": FAKE_CHAIN)

    def chat_json(chain, system, messages, schema, timeout=45.0, max_wait=llm.MAX_WAIT, effort="low"):
        if state["fail"]:
            raise llm.ServiceError(state["fail"])
        if schema is coach.RoleCheck:  # everything is the learner's, unless a test says which items are not
            n = len(messages[-1]["content"].splitlines())
            other = state.get("other", set())
            return coach.RoleCheck.model_validate({"items": [
                {"n": i, "whose": "other" if any(o in ln for o in other) else "learner"}
                for i, ln in enumerate(messages[-1]["content"].splitlines(), 1)]}), "Groq · fake"
        if schema is coach.LearnerSide:
            state["repairs"] = state.get("repairs", 0) + 1
            return coach.LearnerSide.model_validate({"missions": ["Ask why it was late", "Agree a new deadline"],
                                                     "phrases": [{"arabic": "لِمَاذَا تَأَخَّرْتَ؟", "translation": "Why were you late?"},
                                                                 {"arabic": "سَلِّمْهُ يَوْمَ الأَحَدِ", "translation": "Hand it in on Sunday"}]}), "Groq · fake"
        if schema is coach.NextLines:
            state["suggest_calls"] = state.get("suggest_calls", 0) + 1
            return coach.NextLines.model_validate({"learner_is": "the learner", "suggestions": [
                {"arabic": "شُكْرًا", "translation": "Thanks"}, {"arabic": "مِنْ فَضْلِكَ", "translation": "Please"}]}), "Groq · fake"
        if schema is coach.CustomScene:
            return coach.CustomScene.model_validate({
                "title": "Ask for a travel grant", "title_ar": "مِنْحَةُ سَفَرٍ", "place": "Dean's office",
                "role": "dean's secretary", "situation": "You want funding to present at a conference.",
                "missions": ["Say which conference", "Ask what is covered", "Ask how to apply", "extra"],
                "phrases": [{"arabic": "أُرِيدُ دَعْمًا لِلسَّفَرِ", "translation": "I'd like travel support"}],
                "category": "offices", "level": 7, "formal_title": "teacher",
                "character_brief": "You are the dean's secretary. A lecturer has come to ask about travel funding.",
            }), "Groq · fake"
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
    at.button(key="guest").click().run()
    ok(at)
    at.button(key=f"role_{role}").click().run()
    ok(at)
    return at


def start_keys(at: AppTest) -> set[str]:
    return {b.key.removeprefix("start_") for b in at.button if b.key and b.key.startswith("start_")}


def test_welcome_asks_who_is_practising(fake):
    at = AppTest.from_file(ENTRY, default_timeout=30).run()
    ok(at)
    assert at.button(key="guest") and not start_keys(at)
    at.button(key="guest").click().run()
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
    at.button(key="guest").click().run()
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
    at.pills(key="sugg").set_value("شُكْرًا").run()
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
    a = at.session_state["attempts"][-1]
    assert a["scene_id"] == "registrar" and a["overall"] == round((100 + 72 + 64 + 58) / 4) and a["points"] > 0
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


def sign_up(at: AppTest, user="amina", pw="secret1", name="Amina") -> None:
    at.segmented_control(key="auth_mode").set_value("up").run()
    at.text_input(key="su_name").input(name)
    at.text_input(key="su_user").input(user)
    at.text_input(key="su_pw").input(pw)
    at.button(key="do_signup").click().run()
    ok(at)


def sign_in(at: AppTest, user="amina", pw="secret1") -> None:
    at.text_input(key="si_user").input(user)
    at.text_input(key="si_pw").input(pw)
    at.button(key="do_signin").click().run()
    ok(at)


def test_account_keeps_profile_points_and_situations(fake):
    at = AppTest.from_file(ENTRY, default_timeout=30).run()
    sign_up(at)
    assert at.session_state["user"]["username"] == "amina"
    at.button(key="role_faculty").click().run()
    at.segmented_control(key="p_gender").set_value("f").run()
    ok(at)

    # a situation of my own
    at.text_input(key="c_desc").input("Ask the dean's office to fund my trip to a conference")
    at.button(key="build").click().run()
    ok(at)
    s = at.session_state["session"]
    assert s.scene_id.startswith("custom_") and at.session_state["view"] == "scene"
    sc = at.session_state["custom"][s.scene_id]
    assert len(sc.missions) == 3 and sc.level == 3 and sc.role == "the dean's secretary"

    for text in ("أريد دعما للسفر", "مؤتمر في دبي", "كيف أقدم؟"):
        at.chat_input(key="composer").set_value(text).run()
        ok(at)
    at.button(key="finish").click().run()
    ok(at)
    pts = at.session_state["attempts"][-1]["points"]
    assert pts >= 30
    at.button(key="other").click().run()
    at.button(key="open_journey").click().run()
    ok(at)
    assert at.session_state["view"] == "journey"

    at.button(key="sign_out").click().run()
    ok(at)
    assert at.session_state["user"] is None
    sign_in(at, pw="wrong-one")
    assert at.session_state["user"] is None and at.session_state["auth_error"]
    sign_in(at)
    user = at.session_state["user"]
    assert user and user["username"] == "amina"
    assert at.session_state["profile"].role == "faculty" and at.session_state["profile"].gender == "f"
    assert len(at.session_state["attempts"]) == 1 and at.session_state["attempts"][0]["points"] == pts
    assert s.scene_id in start_keys(at)


def test_sign_up_rejects_bad_input(fake):
    at = AppTest.from_file(ENTRY, default_timeout=30).run()
    sign_up(at, user="x")
    assert at.session_state["user"] is None and "3–24" in at.session_state["auth_error"]
    sign_up(at, user="sam", pw="123")
    assert at.session_state["user"] is None and "6 to 128 characters" in at.session_state["auth_error"]
    sign_up(at, user="sam")
    assert at.session_state["user"]["username"] == "sam"
    at.button(key="sign_out").click().run()
    sign_up(at, user="sam")
    assert at.session_state["user"] is None and "taken" in at.session_state["auth_error"]


def test_failed_suggestion_is_not_resent_on_every_rerun(fake):
    at = home("student")
    at.button(key="start_registrar").click().run()
    calls = fake["n"]
    fake["fail"] = "rate_limited"
    at.pills(key="sugg").set_value("شُكْرًا").run()
    ok(at)
    assert at.session_state["error"]["code"] == "rate_limited"
    fake["fail"] = None
    at.run()  # an ordinary rerun must not send the same suggestion again
    ok(at)
    assert fake["n"] == calls and at.session_state["session"].student_turns == 0
    at.button(key="retry").click().run()
    ok(at)
    assert at.session_state["session"].student_turns == 1


def test_failed_opening_can_be_retried(fake):
    at = home("student")
    fake["fail"] = "network"
    at.button(key="start_clinic").click().run()
    ok(at)
    assert at.session_state["session"].lines == [] and at.session_state["error"]["opening"]
    fake["fail"] = None
    at.button(key="retry_open").click().run()
    ok(at)
    assert at.session_state["session"].lines[0].speaker == "them" and at.session_state["error"] is None


def test_empty_model_reply_is_treated_as_an_error(fake, monkeypatch):
    at = home("student")
    at.button(key="start_library").click().run()
    blank = coach.Turn.model_validate({**_turn(1).model_dump(), "reply": "  "})
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: (blank, "Groq · fake"))
    at.chat_input(key="composer").set_value("مرحبا").run()
    ok(at)
    assert at.session_state["error"]["code"] == "bad_response"
    assert [ln.speaker for ln in at.session_state["session"].lines] == ["them"]


def test_voice_terms_are_explained_once_and_not_retried(fake, monkeypatch):
    tries = []

    def refuse(*a, **k):
        tries.append(1)
        raise llm.ServiceError("tts_terms", llm.TERMS_URL)

    monkeypatch.setattr(llm, "speak", refuse)
    at = home("student")
    at.button(key="start_registrar").click().run()
    ok(at)
    assert any("accepts the model's terms" in c.value for c in at.caption)
    at.chat_input(key="composer").set_value("اريد احذف مقرر").run()
    ok(at)
    assert len(tries) == 1 and at.session_state["audio"]["code"] == "tts_terms"


def test_damaged_saved_data_still_signs_in(fake):
    import json as _json

    from core import store
    at = AppTest.from_file(ENTRY, default_timeout=30).run()
    sign_up(at)
    db = store.open_store()
    db.update_user("amina", profile=_json.dumps({"level": "expert", "gender": "x", "native": "Klingon", "role": "dean"}),
                   custom=_json.dumps({"bad": {"id": "bad"}, "worse": 5}))
    at.button(key="sign_out").click().run() if at.button(key="sign_out") else None
    at = AppTest.from_file(ENTRY, default_timeout=30).run()
    sign_in(at)
    ok(at)
    p = at.session_state["profile"]
    assert (p.level, p.gender, p.native, p.role) == ("starter", "m", "English", "")
    assert at.session_state["custom"] == {}


def test_suggestions_come_from_their_own_request_and_failing_it_keeps_the_turn(fake, monkeypatch):
    at = home("student")
    at.button(key="start_clinic").click().run()
    ok(at)
    assert fake["suggest_calls"] == 1 and len(at.session_state["session"].suggestions) == 2
    real = llm.chat_json

    def no_suggestions(chain, system, messages, schema, **kw):
        if schema is coach.NextLines:
            raise llm.ServiceError("rate_limited", "20")
        return real(chain, system, messages, schema, **kw)

    monkeypatch.setattr(llm, "chat_json", no_suggestions)
    at.chat_input(key="composer").set_value("مرحبا").run()
    ok(at)
    session = at.session_state["session"]
    assert [ln.speaker for ln in session.lines] == ["them", "you", "them"] and session.suggestions == []
    assert at.session_state["error"] is None


def test_old_custom_situation_is_checked_when_it_opens(fake):
    """A situation saved before the check existed (like the lecturer's late-project one) is repaired on opening."""
    at = home("faculty")
    late = make_scene("custom_old", "faculty", title="Discuss late project", title_ar="t", place="Office",
                      role="a student in your course", situation="A student's project is late.",
                      missions=["Explain the project is late", "Ask for a short extension", "Agree on the new deadline"],
                      phrases=[("هل يمكنني تسليمه غدا؟", "Can I submit it tomorrow?")], category="teaching", level=2,
                      formal_title="none")
    at.session_state["custom"] = {"custom_old": late}
    fake["other"] = {"extension", "tomorrow"}
    at.run()
    at.button(key="start_custom_old").click().run()
    ok(at)
    fixed = at.session_state["custom"]["custom_old"]
    assert fixed.checked and "Ask for a short extension" not in fixed.missions and fake["repairs"] == 1
    at.chat_input(key="composer").set_value("مرحبا").run()
    ok(at)
    assert fake["repairs"] == 1  # checked once, not on every turn


def test_built_situation_is_checked(fake):
    at = home("faculty")
    at.text_input(key="c_desc").input("A student of mine handed in his project two weeks late").run()
    at.button(key="build").click().run()
    ok(at)
    assert all(sc.checked for sc in at.session_state["custom"].values())
