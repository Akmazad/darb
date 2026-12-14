import io
import json
import wave

import pytest

from core import coach, llm
from core.scenes import BY_ID, CATEGORIES, SCENES, make_scene, phrase, scenes_for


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
@pytest.fixture(autouse=True)
def no_cooldowns(monkeypatch):
    monkeypatch.setattr(llm, "_cooling", {})  # one test's "overloaded" model must not leak into the next


CHAIN = [llm.Provider("Groq", llm.GROQ_BASE, "k", ["m1", "m2"])]


# ---------------------------------------------------------------- llm


def test_strict_schema_is_strict_and_flat():
    s = llm._strict_schema(coach.Turn)
    assert s["additionalProperties"] is False
    assert set(s["required"]) == set(coach.Turn.model_fields)
    assert "$ref" not in json.dumps(s) and "$defs" not in s
    fb = s["properties"]["feedback"]
    assert fb["additionalProperties"] is False and set(fb["required"]) == {"literal", "ok", "corrected", "note"}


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
    assert picked == ["gemini-3.6-flash", "gemini-2.5-flash", "gemini-3.6-flash-lite"]  # Lite only as the last resort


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

    def post(p, model, messages, schema, strict, timeout, effort="low"):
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

    def post(p, model, messages, schema, strict, timeout, effort="low"):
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
    assert "Arabic letters" in prompt and "suggestions" not in prompt  # the character no longer writes the learner's lines
    sp, _ = coach.suggest_prompt(BY_ID["phone_exam"], p, coach.Session("phone_exam"))
    assert "Arabic letters" in sp and "Feminine singular" in sp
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

    def fake(chain, system, messages, schema, timeout=45.0, **kw):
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
    assert list(schema["properties"])[:4] == ["you_are", "learner_is", "feedback", "reply"]


# ---------------------------------------------------------------- the learner's suggested lines

def all_learner(messages):
    lines = messages[-1]["content"].splitlines()
    return coach.RoleCheck.model_validate({"items": [{"n": i, "whose": "learner"} for i in range(1, len(lines) + 1)]})


SCREENSHOT_SUGGESTIONS = [  # offered to the lecturer in "A student disputes a mark": all three were the student's lines
    "يَا دُكْتُور، هَلْ يُمْكِنُكَ شَرْحُ كَيْفِيَّةِ تَصْنِيفِ إِجَابَتِي لِهَذَا السُّؤَالِ؟",
    "يَا دُكْتُور، مَا هِيَ النِّقَاطُ الَّتِي فَقَدْتُهَا فِي هَذَا السُّؤَالِ؟",
    "يَا دُكْتُور، هَلْ يُمْكِنُنَا إِجْرَاءُ مُنَاقَشَةٍ لِلتَّصْحِيحِ وَتَحْسِينِ الدَّرَجَةِ؟",
]


def _grade_session():
    s = coach.Session("grade")
    s.lines.append(coach.Line("them", "سَلَامٌ عَلَيْكُمْ يَا دُكْتُور، جِئْتُ لِأُعْلِنَ أَنِّي غَيْرُ رَاضٍ عَنِ الدَّرَجَةِ."))
    s.lines.append(coach.Line("you", "ما هو السؤال الذي لم تكن راضيا عن درجته؟"))
    s.lines.append(coach.Line("them", "السُّؤَالُ الرَّابِعُ فِي وَرَقَةِ الامْتِحَانِ هُوَ الَّذِي لَمْ أَرْضَ عَنِ الدَّرَجَةِ."))
    return s


def test_character_turn_no_longer_writes_suggestions():
    assert "suggestions" not in coach.Turn.model_fields


def test_screenshot_suggestions_are_caught_as_the_students_lines():
    scene, prof, s = BY_ID["grade"], coach.Profile(name="Sam", role="faculty"), _grade_session()
    assert all(coach.wrong_side(x, scene, prof, s) for x in SCREENSHOT_SUGGESTIONS)
    for fine in ["أَيُّ سُؤَالٍ تَقْصِدُ؟", "الإِجَابَةُ نَاقِصَةٌ هُنَا", "سَأُرَاجِعُ الوَرَقَةَ مَرَّةً أُخْرَى",
                 "أَنَا الدُّكْتُورُ سَام، تَفَضَّلْ بِالجُلُوسِ"]:
        assert not coach.wrong_side(fine, scene, prof, s), fine
    # repeating the other person's own line is theirs, not the learner's
    assert coach.wrong_side("السُّؤَالُ الرَّابِعُ فِي وَرَقَةِ الامْتِحَانِ لَمْ أَرْضَ عَنِ الدَّرَجَةِ", scene, prof, s)
    # a doctor colleague may be called doctor
    doc = make_scene("custom_x", "faculty", title="t", title_ar="t", place="p", role="a colleague", situation="s",
                     missions=["a"], phrases=[], category="people", level=2, formal_title="doctor")
    assert not coach.wrong_side("يَا دُكْتُور، أَهْلًا بِكَ", doc, prof, coach.Session("custom_x"))


def test_suggestion_prompt_is_from_the_learners_side_in_every_situation():
    custom = make_scene("custom_y", "student", title="Ask a neighbour to be quiet", title_ar="t", place="Dorm",
                        role="your neighbour", situation="Your neighbour plays loud music at night.",
                        missions=["Greet", "Ask for quiet", "Agree a time"], phrases=[], category="people", level=2,
                        formal_title="none", stance="You are the neighbour. The learner knocks on your door.",
                        learner_role="your neighbour from the next room")
    for scene in [*SCENES, custom]:
        for role in ("student", "faculty"):
            if not (scene.for_role(role) or scene is custom):
                continue
            for g in ("m", "f"):
                prof = coach.Profile(name="Sam", role=role, gender=g)
                other = scene.person(g).name_en
                system, msgs = coach.suggest_prompt(scene, prof, coach.Session(scene.id))
                assert system.startswith("You help a learner") and "You do not play anyone" in system
                assert f"never write {other}'s lines" in system and scene.situation in system
                assert coach.learner_self(prof) in system and scene.role in system
                assert ("Dr Sam" in system) == (role == "faculty")
                assert f"What could the learner say next to {other}?" in msgs[0]["content"]


def test_suggest_retries_once_and_drops_the_other_persons_lines(monkeypatch):
    scene, prof, s = BY_ID["grade"], coach.Profile(name="Sam", role="faculty"), _grade_session()
    calls = []

    def fake(chain, system, messages, schema, timeout=45.0, max_wait=llm.MAX_WAIT, effort="low"):
        if schema is coach.RoleCheck:
            return all_learner(messages), "f"
        calls.append((system, max_wait))
        lines = SCREENSHOT_SUGGESTIONS if len(calls) == 1 else [SCREENSHOT_SUGGESTIONS[0], "أَيْنَ الخَطَأُ فِي رَأْيِكَ؟",
                                                                 "سَأُرَاجِعُ الوَرَقَةَ مَرَّةً أُخْرَى"]
        return schema.model_validate({"learner_is": "Dr Sam", "suggestions": [{"arabic": a, "translation": "x"} for a in lines]}), "f"

    monkeypatch.setattr(llm, "chat_json", fake)
    out = coach.suggest([], scene, prof, s)
    assert [x.arabic for x in out] == ["أَيْنَ الخَطَأُ فِي رَأْيِكَ؟", "سَأُرَاجِعُ الوَرَقَةَ مَرَّةً أُخْرَى"]
    assert len(calls) == 2 and "CORRECTION" in calls[1][0] and SCREENSHOT_SUGGESTIONS[1] in calls[1][0]
    assert calls[0][1] == 0  # never holds up the conversation waiting out a rate limit


def test_debrief_phrases_are_the_learners():
    system, msgs = coach.debrief_prompt(BY_ID["grade"], coach.Profile(name="Sam", role="faculty"), _grade_session())
    assert "LEARNER would say in their own role" in system and "Dr Sam" in msgs[0]["content"]


def test_feedback_reads_the_literal_meaning_first():
    """Live: "أَلْفُظْ هَذَا الهَاتِفَ" ("I pronounce this phone") passed as correct, and the student spelled the word out."""
    schema = llm._strict_schema(coach.Turn)
    assert list(schema["properties"]["feedback"]["properties"])[0] == "literal"
    prompt = coach.system_prompt(BY_ID["phone_exam"], coach.Profile(name="Sam", role="faculty"))
    assert "real dictionary meaning" in prompt and "word-choice mistake" in prompt and "never spell words out" in prompt
    assert "Never invent a mistake" in prompt and "change only what was wrong" in prompt


def test_the_learners_actions_stay_the_learners():
    prompt = coach.system_prompt(BY_ID["phone_exam"], coach.Profile(name="Sam", role="faculty"))
    assert "Everything the learner's role does is theirs alone" in prompt
    assert "one message usually achieves one mission" in prompt


def test_turns_and_suggestions_ask_for_more_reasoning(monkeypatch):
    seen = []

    def fake(chain, system, messages, schema, **kw):
        if schema is coach.RoleCheck:
            return all_learner(messages), "f"
        seen.append((schema, kw.get("effort")))
        if schema is coach.NextLines:
            return schema.model_validate({"suggestions": [{"arabic": "شُكْرًا", "translation": "x"}]}), "f"
        return schema.model_validate({"reply": "أَهْلًا", "reply_translation": "", "reply_transliteration": "",
                                      "feedback": {"ok": True, "corrected": "", "note": ""}, "completed_missions": [],
                                      "new_words": [], "scene_finished": False}), "f"

    monkeypatch.setattr(llm, "chat_json", fake)
    scene, prof, s = BY_ID["grade"], coach.Profile(role="faculty"), _grade_session()
    coach.generate_turn([], scene, prof, s)
    coach.suggest([], scene, prof, s)
    assert seen == [(coach.Turn, "medium"), (coach.NextLines, "medium")]


def test_suggestions_fit_the_learners_level_and_get_diacritics(monkeypatch):
    s = _grade_session()
    for level, words in [("starter", "2 to 6 words"), ("getting_by", "at most 12 words"), ("confident", "at most 25 words")]:
        system, _ = coach.suggest_prompt(BY_ID["grade"], coach.Profile(role="faculty", level=level), s)
        assert words in system
    calls = []

    def fake(chain, system, messages, schema, **kw):
        if schema is coach.RoleCheck:
            return all_learner(messages), "f"
        calls.append(system)
        a = ["أي سؤال تقصد", "سأراجع الورقة"] if len(calls) == 1 else ["أَيُّ سُؤَالٍ تَقْصِدُ؟", "سَأُرَاجِعُ الوَرَقَةَ"]
        return schema.model_validate({"suggestions": [{"arabic": x, "translation": "x"} for x in a]}), "f"

    monkeypatch.setattr(llm, "chat_json", fake)
    out = coach.suggest([], BY_ID["grade"], coach.Profile(role="faculty"), s)
    assert len(calls) == 2 and "no diacritics" in calls[1] and out[0].arabic == "أَيُّ سُؤَالٍ تَقْصِدُ؟"


def test_reasoning_effort_reaches_the_request(monkeypatch):
    sent = []
    monkeypatch.setattr(llm.requests, "post", lambda url, headers, json, timeout: sent.append(json) or FakeResponse(
        payload={"choices": [{"message": {"content": '{"arabic": "x", "translation": "y"}'}}]}))
    llm.chat_json([llm.Provider("Groq", llm.GROQ_BASE, "k", ["openai/gpt-oss-120b"])], "sys", [], coach.Suggestion, effort="medium")
    assert sent[0]["reasoning_effort"] == "medium" and sent[0]["temperature"] == 0.4


# ---------------------------------------------------------------- whose part is it? (learner-built situations)

LATE = dict(title="Discuss late project", title_ar="t", place="Lecturer's office", role="a student in your course",
            situation="You are in your office, and a student is standing in front of you. You need to tell him his project "
                      "is late and discuss what happens next.",
            missions=["Explain the project is late.", "Ask for a short extension.", "Agree on the new deadline."],
            phrases=[("المشروع متأخر.", "The project is late."), ("هل يمكنني تسليمه غداً؟", "Can I submit it tomorrow?"),
                     ("متى الموعد النهائي الجديد؟", "When is the new deadline?"), ("شكراً لفهمك.", "Thank you for your understanding.")],
            category="teaching", level=2, formal_title="none", stance="You are a student.", learner_role="your lecturer")
STUDENT_SIDE = ("extension", "submit it tomorrow", "more time", "another day")


def role_fake(calls):
    def fake(chain, system, messages, schema, **kw):
        calls.append(schema)
        if schema is coach.RoleCheck:
            lines = messages[-1]["content"].splitlines()
            return coach.RoleCheck.model_validate({"items": [
                {"n": i, "whose": "other" if any(w in ln for w in STUDENT_SIDE) else "learner"}
                for i, ln in enumerate(lines, 1)]}), "f"
        if schema is coach.LearnerSide:
            return schema.model_validate({"missions": ["Tell him the project is late", "Ask why it was late",
                                                       "Agree on the new deadline"],
                                          "phrases": [{"arabic": "لِمَاذَا تَأَخَّرْتَ؟", "translation": "Why were you late?"},
                                                      {"arabic": "سَلِّمْهُ يَوْمَ الأَحَدِ", "translation": "Hand it in on Sunday"},
                                                      {"arabic": "المَشْرُوعُ مُتَأَخِّرٌ", "translation": "The project is late"}]}), "f"
        if schema is coach.NextLines:  # the screenshot: the student's lines, offered to the lecturer
            n = sum(1 for c in calls if c is coach.NextLines)
            lines = [("أَنَا أُرِيدُ زَمَنًا أَكْثَرَ", "I want more time"), ("أَنَا أُرِيدُ يَوْمًا آخَرَ", "I want another day")] \
                if n == 1 else [("لِمَاذَا تَأَخَّرْتَ؟", "Why were you late?"), ("سَلِّمْهُ يَوْمَ الأَحَدِ", "Hand it in on Sunday")]
            return schema.model_validate({"suggestions": [{"arabic": a, "translation": t} for a, t in lines]}), "f"
        raise AssertionError(schema)
    return fake


def test_the_screenshot_situation_is_repaired(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat_json", role_fake(calls))
    prof = coach.Profile(name="Sam", role="faculty")
    scene = make_scene("custom_late", "faculty", **LATE)
    assert not scene.checked
    fixed = coach.repair_scene([], scene, prof)
    assert fixed.checked and "Ask for a short extension." not in fixed.missions and "Ask why it was late" in fixed.missions
    assert all("tomorrow" not in e for _, e in fixed.phrases) and len(fixed.phrases) == 3
    assert calls == [coach.RoleCheck, coach.LearnerSide, coach.RoleCheck]
    # a situation that is already right is only checked, not rewritten
    calls.clear()
    again = coach.repair_scene([], fixed, prof)
    assert again.missions == fixed.missions and calls == [coach.RoleCheck]


def test_suggestions_that_mean_the_other_persons_part_are_dropped(monkeypatch):
    calls = []
    monkeypatch.setattr(llm, "chat_json", role_fake(calls))
    scene, prof = make_scene("custom_late", "faculty", **LATE), coach.Profile(name="Sam", role="faculty")
    s = coach.Session(scene.id)
    s.lines += [coach.Line("them", "السَّلَامُ عَلَيْكُمْ يَا دُكْتُور"), coach.Line("you", "مَشْرُوعُكَ مُتَأَخِّرٌ"),
                coach.Line("them", "نَعَمْ، عِنْدِي عِلْمٌ بِأَنَّهُ مُتَأَخِّرٌ")]
    out = coach.suggest([], scene, prof, s)
    assert [x.translation for x in out] == ["Why were you late?", "Hand it in on Sunday"]
    assert calls.count(coach.NextLines) == 2


def test_role_check_prompt_names_both_sides_for_every_role():
    for role in ("student", "faculty"):
        prof = coach.Profile(name="Sam", role=role)
        for scene in [*SCENES, make_scene("custom_late", role, **LATE)]:
            system, msgs = coach.roles_prompt(scene, prof, ["a", "b"])
            assert coach.learner_self(prof) in system and scene.role in system and scene.situation in system
            assert msgs[0]["content"] == "1. a\n2. b"


def test_role_checks_use_their_own_model():
    chain = [llm.Provider("Groq", llm.GROQ_BASE, "k", ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]),
             llm.Provider("Gemini", llm.GEMINI_BASE, "g", ["gemini-flash-latest"])]
    out = llm.check_chain(chain)
    assert out[0].models == ["openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"] and out[1] is chain[1]
    assert llm.suggest_chain(chain)[0].models == ["qwen/qwen3.8-27b", "openai/gpt-oss-120b"]
    assert chain[0].models == ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]  # the conversation's own order is untouched


def test_overloaded_model_is_skipped_at_once(monkeypatch):
    """Live: Gemini answered 503 "high demand" or hung for minutes. Skip to the next model, don't retry the same one."""
    seen = []

    def post(p, model, messages, schema, strict, timeout, effort="low"):
        seen.append((model, strict))
        if model == "m1":
            raise llm.ServiceError("busy", "high demand")
        if model == "m2":
            raise llm.requests.ReadTimeout()
        return json.dumps({"arabic": "x", "translation": "y"})

    monkeypatch.setattr(llm, "_post_chat", post)
    out, engine = llm.chat_json([llm.Provider("Gemini", llm.GEMINI_BASE, "k", ["m1", "m2", "m3"])], "s", [], coach.Suggestion)
    assert seen == [("m1", True), ("m2", True), ("m3", True)] and engine == "Gemini · m3"


def test_gemini_requests_are_quick(monkeypatch):
    sent = []
    monkeypatch.setattr(llm.requests, "post", lambda url, headers, json, timeout: sent.append((json, timeout)) or FakeResponse(
        status=503, payload={"error": {"message": "high demand"}}))
    with pytest.raises(llm.ServiceError) as err:
        llm.chat_json([llm.Provider("Gemini", llm.GEMINI_BASE, "k", ["gemini-x"])], "s", [], coach.Suggestion, effort="medium")
    assert str(err.value) == "busy" and len(sent) == 1
    assert sent[0][0]["reasoning_effort"] == "low" and sent[0][1] == llm.GEMINI_TIMEOUT


def test_an_overloaded_model_is_skipped_for_a_while(monkeypatch):
    monkeypatch.setattr(llm, "_cooling", {})
    seen = []

    def post(p, model, messages, schema, strict, timeout, effort="low"):
        seen.append(model)
        if model == "m1":
            raise llm.ServiceError("busy", "high demand")
        return json.dumps({"arabic": "x", "translation": "y"})

    monkeypatch.setattr(llm, "_post_chat", post)
    chain = [llm.Provider("Gemini", llm.GEMINI_BASE, "k", ["m1", "m2"])]
    llm.chat_json(chain, "s", [], coach.Suggestion)
    llm.chat_json(chain, "s", [], coach.Suggestion)
    assert seen == ["m1", "m2", "m2"]  # the second turn goes straight to the model that answers
