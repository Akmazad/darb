import io
import json
import wave

import pytest

from core import coach, llm
from core.scenes import BY_ID, CATEGORIES, SCENES, phrase, scenes_for


# ---------------------------------------------------------------- helpers


class FakeResponse:
    def __init__(self, status=200, payload=None, content=b""):
        self.status_code = status
        self._payload = payload
        self.content = content
        self.text = json.dumps(payload) if payload is not None else ""

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(str(self.status_code))


def chat_payload(obj) -> dict:
    return {"choices": [{"message": {"content": json.dumps(obj, ensure_ascii=False)}}]}


def wav_bytes(frames: int = 800) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * frames)
    return buf.getvalue()


TURN = {
    "reply": "أَهْلًا وَسَهْلًا", "reply_translation": "Welcome", "reply_transliteration": "ahlan wa sahlan",
    "feedback": {"ok": True, "corrected": "", "note": ""}, "completed_missions": [1],
    "suggestions": [{"arabic": "شُكْرًا", "translation": "Thanks"}], "new_words": [], "scene_finished": False,
}
CHAIN = [llm.Provider("Groq", llm.GROQ_BASE, "k", ["m1", "m2"])]


# ---------------------------------------------------------------- llm


def test_strict_schema_is_strict_and_flat():
    s = llm._strict_schema(coach.Turn)
    assert s["additionalProperties"] is False
    assert set(s["required"]) == set(coach.Turn.model_fields)
    assert "$ref" not in json.dumps(s) and "$defs" not in s
    fb = s["properties"]["feedback"]
    assert fb["additionalProperties"] is False and set(fb["required"]) == {"ok", "corrected", "note"}


def test_chat_json_strict_success(monkeypatch):
    calls = []

    def post(url, headers=None, json=None, timeout=None, **kw):
        calls.append(json)
        return FakeResponse(payload=chat_payload(TURN))

    monkeypatch.setattr(llm.requests, "post", post)
    turn, engine = llm.chat_json(CHAIN, "sys", [{"role": "user", "content": "hi"}], coach.Turn)
    assert turn.reply == TURN["reply"] and engine == "Groq · m1"
    assert calls[0]["response_format"]["type"] == "json_schema"


def test_chat_json_falls_back_to_json_mode_then_next_model(monkeypatch):
    seen = []

    def post(url, headers=None, json=None, timeout=None, **kw):
        seen.append((json["model"], json["response_format"]["type"]))
        if json["model"] == "m1":
            return FakeResponse(status=429, payload={})
        if json["response_format"]["type"] == "json_schema":
            return FakeResponse(status=400, payload={"error": "schema unsupported"})
        return FakeResponse(payload={"choices": [{"message": {"content": "```json\n" + __import__("json").dumps(TURN) + "\n```"}}]})

    monkeypatch.setattr(llm.requests, "post", post)
    turn, engine = llm.chat_json(CHAIN, "sys", [], coach.Turn)
    assert engine == "Groq · m2"
    assert seen == [("m1", "json_schema"), ("m2", "json_schema"), ("m2", "json_object")]


def test_chat_json_bad_key_and_no_key(monkeypatch):
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: FakeResponse(status=401, payload={}))
    with pytest.raises(llm.ServiceError, match="bad_key"):
        llm.chat_json(CHAIN, "sys", [], coach.Turn)
    with pytest.raises(llm.ServiceError, match="no_key"):
        llm.chat_json([], "sys", [], coach.Turn)


def test_chat_json_garbage_is_reported(monkeypatch):
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: FakeResponse(payload={"choices": [{"message": {"content": "nope"}}]}))
    with pytest.raises(llm.ServiceError, match="bad_response"):
        llm.chat_json(CHAIN, "sys", [], coach.Turn)


def test_network_error_moves_to_next_provider(monkeypatch):
    import requests

    chain = [llm.Provider("Groq", llm.GROQ_BASE, "k", ["m1"]), llm.Provider("Gemini", llm.GEMINI_BASE, "g", ["gm"])]

    def post(url, headers=None, json=None, timeout=None, **kw):
        if "groq" in url:
            raise requests.ConnectionError("down")
        return FakeResponse(payload=chat_payload(TURN))

    monkeypatch.setattr(llm.requests, "post", post)
    _, engine = llm.chat_json(chain, "sys", [], coach.Turn)
    assert engine == "Gemini · gm"


def test_tts_chunking_and_join(monkeypatch):
    text = "مرحبا بك في الجامعة. " * 30
    chunks = llm.chunk_for_tts(text)
    assert all(len(c) <= llm.TTS_MAX_CHARS for c in chunks)
    assert "".join(chunks).replace(" ", "") == text.replace(" ", "")
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: FakeResponse(content=wav_bytes()))
    out = llm.speak(CHAIN, text, "Noura")
    with wave.open(io.BytesIO(out)) as w:
        assert w.getnframes() == 800 * len(chunks)


def test_tts_failure_raises(monkeypatch):
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: FakeResponse(status=403, payload={}))
    with pytest.raises(llm.ServiceError):
        llm.speak(CHAIN, "مرحبا", "Noura")


def test_transcribe(monkeypatch):
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: FakeResponse(payload={"text": " أريد أن أحذف مقررا "}))
    assert llm.transcribe(CHAIN, wav_bytes()) == "أريد أن أحذف مقررا"
    with pytest.raises(llm.ServiceError):
        llm.transcribe([], b"")


def test_model_picking():
    assert llm.pick_groq_models(["qwen/qwen3.8-27b", "openai/gpt-oss-20b", "x"]) == ["qwen/qwen3.8-27b"]
    assert "openai/gpt-oss-20b" not in llm.GROQ_CHAT_MODELS
    assert llm.pick_groq_models([]) == llm.GROQ_CHAT_MODELS
    picked = llm.pick_gemini_models(["models/gemini-2.5-flash", "models/gemini-3.6-flash", "models/gemini-3.6-flash-lite",
                                     "models/gemini-3.6-flash-image"])
    assert picked[0] == "gemini-3.6-flash"


# ---------------------------------------------------------------- coach & scenes


def test_apply_turn_merges_state():
    scene = BY_ID["registrar"]
    s = coach.Session("registrar")
    coach.add_student_line(s, "السلام عليكم")
    turn = coach.Turn.model_validate({**TURN, "completed_missions": [1, 9],
                                      "feedback": {"ok": False, "corrected": "السَّلَامُ عَلَيْكُمْ", "note": "Good!"},
                                      "new_words": [{"arabic": "مُقَرَّر", "meaning": "course"}]})
    coach.apply_turn(s, turn, scene)
    assert s.done == {1}
    assert s.lines[0].feedback.note == "Good!"
    assert s.words == {"مُقَرَّر": "course"}
    assert not s.finished
    coach.apply_turn(s, coach.Turn.model_validate({**TURN, "completed_missions": [2, 3]}), scene)
    assert s.finished


def test_drop_last_student_line():
    s = coach.Session("library")
    coach.add_student_line(s, "مرحبا")
    coach.drop_last_student_line(s)
    assert s.lines == [] and s.history == []


def test_prompt_respects_gender_and_language():
    p = coach.Profile(name="Amina", native="Français", level="starter", gender="f")
    prompt = coach.system_prompt(BY_ID["clinic"], p)
    assert "feminine" in prompt and "Français" in prompt and "عَائِشَة" in prompt and "الدُّكْتُورَة" in prompt
    assert "1. Describe what is wrong" in prompt


def test_phrases_render_gender_forms():
    sc = BY_ID["classmate"]
    assert phrase("مَا تَخَصُّصُ{k}؟", "f", sc).endswith("كِ؟")
    assert phrase("مَا تَخَصُّصُ{k}؟", "m", sc).endswith("كَ؟")
    assert phrase("أَعْتَذِرُ يَا {dr}", "f", BY_ID["professor"]) == "أَعْتَذِرُ يَا دُكْتُورَة"
    for sc in SCENES:
        for ar, _ in sc.phrases:
            assert "{" not in phrase(ar, "m", sc)
        assert len(sc.missions) == 3


def test_strip_harakat():
    assert coach.strip_harakat("أَهْلًا وَسَهْلًا") == "أهلا وسهلا"


def test_catalogue_is_well_formed():
    voices = {"Abdullah", "Fahad", "Sultan", "Lulwa", "Noura", "Aisha"}
    assert len(BY_ID) == len(SCENES)
    for sc in SCENES:
        assert sc.audience in ("student", "faculty", "all") and sc.category in CATEGORIES and sc.level in (1, 2, 3)
        assert sc.male.voice in voices and sc.female.voice in voices
        assert len(sc.phrases) == 4
    assert len(scenes_for("student")) >= 15 and len(scenes_for("faculty")) >= 20
    assert scenes_for("") == scenes_for("student")
    assert scenes_for("faculty")[0].audience == "faculty" and scenes_for("faculty")[-1].audience == "all"


def test_gender_choices_in_phrases():
    sc = BY_ID["grade"]
    assert phrase(sc.phrases[0][0], "m", sc) == "أَيُّ سُؤَالٍ تَقْصِدُ؟"
    assert phrase(sc.phrases[0][0], "f", sc) == "أَيُّ سُؤَالٍ تَقْصِدِينَ؟"
    assert "|" not in "".join(phrase(a, g, s) for s in SCENES for a, _ in s.phrases for g in "mf")


def test_faculty_prompt_uses_title_and_role():
    p = coach.Profile(name="Sam", native="English", level="getting_by", gender="m", role="faculty")
    prompt = coach.system_prompt(BY_ID["first_lecture"], p)
    assert "faculty member" in prompt and "دُكْتُور Sam" in prompt and "class representative" in prompt
    student = coach.system_prompt(BY_ID["registrar"], coach.Profile(name="Amina"))
    assert "international student" in student and "دُكْتُور" not in student


def test_characters_who_come_to_the_learner_know_it():
    """The grade dispute once opened with the student asking the lecturer "how can I help you?"."""
    from core.scenes import BY_ID
    from core import coach
    faculty = coach.Profile(name="Sam", role="faculty")
    grade = coach.system_prompt(BY_ID["grade"], faculty)
    assert "You are the student" in grade and "never offer them help" in grade
    assert "never with a preposition" in grade and "يَا دُكْتُور" in grade
    for sid in ("first_lecture", "phone_exam", "colleague", "classmate", "group"):
        assert BY_ID[sid].stance, sid
    registrar = coach.system_prompt(BY_ID["registrar"], coach.Profile(role="student"))
    assert coach.SERVING in registrar
    assert "If you came to them" in coach.OPENING_CUE


def test_custom_scene_keeps_its_stance():
    from core.scenes import make_scene
    sc = make_scene("custom_x", "faculty", title="t", title_ar="ت", place="p", role="a student", situation="s",
                    missions=["m"], phrases=[], category="teaching", level=2, formal_title="none",
                    stance="You are a student who came to ask for an extension.")
    assert sc.stance.startswith("You are a student")


def test_old_custom_scenes_do_not_assume_the_character_serves():
    from core.scenes import make_scene
    old = make_scene("custom_20261201120000", "faculty", title="Late project", title_ar="مشروع متأخر", place="Your office",
                     role="a student in your course", situation="You tell a student their project is late.",
                     missions=["Say it is late"], phrases=[], category="teaching", level=2, formal_title="none")
    prompt = coach.system_prompt(old, coach.Profile(role="faculty", gender="f"))
    assert coach.WORK_IT_OUT in prompt and coach.SERVING not in prompt
    system, _ = coach.custom_scene_prompt(coach.Profile(gender="f", role="faculty"), "Tell a student their project is late")
    assert "feminine forms when the phrase addresses them" in system and "character_brief" in system


def test_short_rate_limit_waits_for_the_best_model(monkeypatch):
    calls, slept = [], []

    def post(p, model, messages, schema, strict, timeout):
        calls.append(model)
        if len(calls) == 1:
            raise llm.ServiceError("rate_limited", "2.5")
        return '{"reply": "x"}'

    class Out(coach.BaseModel):
        reply: str

    monkeypatch.setattr(llm, "_post_chat", post)
    monkeypatch.setattr(llm.time, "sleep", slept.append)
    out, engine = llm.chat_json([llm.Provider("Groq", llm.GROQ_BASE, "k", ["best", "weaker"])], "s", [], Out)
    assert calls == ["best", "best"] and slept == [2.8] and engine.endswith("best")


def test_long_rate_limit_moves_on(monkeypatch):
    calls = []

    def post(p, model, messages, schema, strict, timeout):
        calls.append(model)
        if model == "best":
            raise llm.ServiceError("rate_limited", "45")
        return '{"reply": "x"}'

    class Out(coach.BaseModel):
        reply: str

    monkeypatch.setattr(llm, "_post_chat", post)
    monkeypatch.setattr(llm.time, "sleep", lambda s: (_ for _ in ()).throw(AssertionError("should not wait")))
    _, engine = llm.chat_json([llm.Provider("Groq", llm.GROQ_BASE, "k", ["best", "weaker"])], "s", [], Out)
    assert calls == ["best", "weaker"] and engine.endswith("weaker")


def test_prompt_rules_from_live_testing():
    p = coach.Profile(name="Lina", role="faculty", gender="f")
    prompt = coach.system_prompt(BY_ID["phone_exam"], p)
    assert "Arabic letters" in prompt and "never yours" in prompt and "feminine singular" in prompt
    assert "a visitor, a student or a peer never says them" in prompt


def test_learner_lines_are_labelled_for_the_model():
    s = coach.Session("grade")
    s.history.append({"role": "user", "content": coach.OPENING_CUE})
    s.history.append({"role": "assistant", "content": "مرحبا"})
    coach.add_student_line(s, "أي سؤال تقصد؟")
    msgs = coach.model_messages(s, profile=coach.Profile(name="Sam", role="faculty"))
    assert msgs[0]["content"] == coach.OPENING_CUE
    assert msgs[2]["content"] == "(Sam, the faculty member learning Arabic, says to you:) أي سؤال تقصد؟"
    assert s.history[2]["content"] == "أي سؤال تقصد؟" and s.lines[-1].arabic == "أي سؤال تقصد؟"  # only the model sees it


def test_students_never_get_a_title():
    from core.scenes import NONE, make_scene
    sc = make_scene("custom_t", "faculty", title="t", title_ar="ت", place="p", role="a student in your course",
                    situation="s", missions=["m"], phrases=[], category="teaching", level=2, formal_title="teacher")
    assert sc.title_prefix == NONE
    sc = make_scene("custom_u", "faculty", title="t", title_ar="ت", place="p", role="the dean's secretary",
                    situation="s", missions=["m"], phrases=[], category="offices", level=2, formal_title="teacher")
    assert sc.title_prefix != NONE


def test_builder_reply_without_english_title_still_parses():
    data = coach.CustomScene.model_validate_json('{"title_ar": "اطلب الهدوء", "missions": ["Greet her"]}')
    assert data.title == "" and data.level == 2 and not coach.english_fields_in_arabic(data)
    assert "Fill in title" in coach.builder_problems(data)
    arabic = coach.CustomScene.model_validate({"missions": ["ابدئي بالتحية"], "role": "جارتك"})
    assert coach.english_fields_in_arabic(arabic)


def test_builder_asks_for_missing_diacritics_only_when_none():
    bare = coach.CustomScene.model_validate({"title": "Noise", "missions": ["Greet her"],
                                             "phrases": [{"arabic": "مساء الخير", "translation": "Good evening"}]})
    assert "diacritics" in coach.builder_problems(bare)
    ok = coach.CustomScene.model_validate({"title": "Noise", "missions": ["Greet her"],
                                           "phrases": [{"arabic": "مَسَاءُ الخَيْرِ", "translation": "Good evening"}]})
    assert coach.builder_problems(ok) == ""


def test_schema_keeps_a_field_called_title():
    """The builder's English title was silently dropped from the schema the model saw."""
    schema = llm._strict_schema(coach.CustomScene)
    assert "title" in schema["properties"] and "title" in schema["required"]
    assert "title" not in schema["properties"]["title"]  # the keyword is still stripped
    assert schema["additionalProperties"] is False


def test_echo_of_the_learners_question_is_caught():
    # The exact exchange from a screenshot: the student asked the lecturer's question back.
    learner = "أَيُّ سُؤَالٍ تَقْصِدُهُ فِي الدَّرَجَةِ؟"
    assert coach.is_echo("يَا دُكْتُور، أَيُّ سُؤَالٍ فِي الامْتِحَانِ تَقْصِدُهُ؟", learner)
    assert not coach.is_echo("أَقْصِدُ السُّؤَالَ الرَّابِعَ يَا دُكْتُور، عَنْ أَسْبَابِ الحَرْبِ.", learner)
    assert not coach.is_echo("أَهْلًا", None)


def test_echo_triggers_one_corrected_retry(monkeypatch):
    scene, prof = BY_ID["grade"], coach.Profile(name="Sam", role="faculty")
    s = coach.Session("grade")
    s.history.append({"role": "user", "content": coach.OPENING_CUE})
    s.history.append({"role": "assistant", "content": "جِئْتُ بِخُصُوصِ دَرَجَتِي"})
    coach.add_student_line(s, "أي سؤال تقصد؟")
    systems = []

    def fake(chain, system, messages, schema, timeout=45.0):
        systems.append(system)
        reply = "يَا دُكْتُور، أَيُّ سُؤَالٍ تَقْصِدُ؟" if len(systems) == 1 else "أَقْصِدُ السُّؤَالَ الرَّابِعَ."
        return schema.model_validate({"reply": reply, "reply_translation": "", "reply_transliteration": "",
                                      "feedback": {"ok": True, "corrected": "", "note": ""}, "completed_missions": [1],
                                      "suggestions": [], "new_words": [], "scene_finished": False}), "fake"

    monkeypatch.setattr(llm, "chat_json", fake)
    turn, _ = coach.generate_turn([], scene, prof, s)
    assert turn.reply == "أَقْصِدُ السُّؤَالَ الرَّابِعَ." and len(systems) == 2 and "CORRECTION" in systems[1]


def test_prompt_states_who_is_who():
    prompt = coach.system_prompt(BY_ID["grade"], coach.Profile(name="Sam", role="faculty"))
    assert prompt.startswith("WHO IS WHO") and "The LEARNER is Dr Sam, your lecturer, whose office you came to" in prompt
    schema = llm._strict_schema(coach.Turn)
    assert list(schema["properties"])[:3] == ["you_are", "learner_is", "reply"]
