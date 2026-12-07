from datetime import date

import pytest

from core import journey, llm, store
from core.scenes import BY_ID, make_scene


def att(scene="registrar", day="2026-12-01", done=3, total=3, overall=80, cat="offices", **kw):
    return {"scene_id": scene, "title": scene, "category": cat, "custom": 0, "missions_done": done,
            "missions_total": total, "overall": overall, "points": 0, "spoken": 0, "turns": 3, "words": 2,
            "created": f"{day}T09:00:00+00:00", **kw}


def test_points_reward_missions_novelty_and_daily_practice():
    first, parts = journey.points_for(att(spoken=2), [])
    names = dict(parts)
    assert names["Missions done"] == 30 and names["All missions"] == 10 and names["New situation"] == 15
    assert names["First practice today"] == 5 and names["Spoke out loud"] == 4 and names["Review score"] == 16
    again, parts = journey.points_for(att(done=1, overall=40), [att()])
    assert "New situation" not in dict(parts) and "First practice today" not in dict(parts) and again < first


def test_ranks_and_streaks():
    assert journey.rank(0)[0][1] == "Newcomer" and journey.rank(0)[1][1] == "Explorer"
    assert journey.rank(5000)[1] is None
    days = [att(day=d) for d in ("2026-12-01", "2026-12-02", "2026-12-03", "2026-12-05")]
    assert journey.streak(days, on=date(2026, 12, 5)) == 1
    assert journey.streak(days, on=date(2026, 12, 4)) == 3  # yesterday's run still counts
    assert journey.longest_streak(days) == 3


def test_badges():
    earned = {b.id for b in journey.badges([att(scene=s, overall=90, cat="health") for s in "abcde"]) if b.earned}
    assert {"first", "full", "high", "explorer", "cat_health"} <= earned and "seasoned" not in earned
    assert not any(b.earned for b in journey.badges([]))


def test_sqlite_store_roundtrip(tmp_path):
    db = store.SQLiteStore(tmp_path / "x.db")
    salt, digest = store.hash_password("secret1")
    db.create_user("amina", "Amina", salt, digest)
    with pytest.raises(store.StoreError, match="taken"):
        db.create_user("amina", "A", salt, digest)
    row = db.get_user("amina")
    assert store.check_password("secret1", row["salt"], row["pw_hash"]) and not store.check_password("nope", salt, digest)
    db.update_user("amina", profile='{"role": "faculty"}', pw_hash="ignored")
    assert db.get_user("amina")["profile"] == '{"role": "faculty"}' and db.get_user("amina")["pw_hash"] == digest
    db.add_attempt("amina", att())
    assert db.attempts("amina")[0]["overall"] == 80 and db.attempts("nobody") == []


def test_supabase_store_speaks_postgrest(monkeypatch):
    calls = []

    class R:
        def __init__(self, status=200, payload=None):
            self.status_code, self._p = status, payload

        def json(self):
            return self._p

    def request(method, url, params=None, json=None, headers=None, timeout=None):
        calls.append((method, url.rsplit("/", 1)[-1], params, json, headers.get("Prefer")))
        if method == "POST" and url.endswith("users") and json["username"] == "taken":
            return R(409)
        return R(payload=[{"username": "amina", "display": "Amina"}] if method == "GET" else None)

    monkeypatch.setattr(store.requests, "request", request)
    db = store.SupabaseStore("https://x.supabase.co/", "key")
    assert db.get_user("amina")["display"] == "Amina"
    assert calls[0][:3] == ("GET", "users", {"username": "eq.amina", "select": "*"})
    with pytest.raises(store.StoreError, match="taken"):
        db.create_user("taken", "T", "s", "h")
    db.add_attempt("amina", att())
    assert calls[-1][0] == "POST" and calls[-1][1] == "attempts" and calls[-1][3]["username"] == "amina"


def test_make_scene_clamps_model_output():
    sc = make_scene("custom_1", "faculty", title=" Travel grant ", title_ar="مِنْحَةٌ", place="Dean's office",
                    role="dean's secretary", situation="You need funding.", missions=["a", " ", "b", "c", "d"],
                    phrases=[("{x}أَهْلًا", "hi")] * 6, category="nonsense", level=9, formal_title="Doctor")
    assert sc.missions == ("a", "b", "c") and len(sc.phrases) == 4 and sc.phrases[0][0] == "xأَهْلًا"
    assert sc.category == "daily" and sc.level == 3 and sc.role == "the dean's secretary"
    assert sc.title_prefix[0] == "الدُّكْتُور" and sc.male.voice in {"Abdullah", "Fahad", "Sultan"}
    with pytest.raises(ValueError):
        make_scene("custom_2", "student", title="t", title_ar="", place="", role="", situation="", missions=[" "],
                   phrases=[], category="daily", level=1, formal_title="none")
    assert BY_ID["registrar"].for_role("student")


def test_tts_sends_lowercase_voice_and_explains_failure(monkeypatch):
    sent = []

    class R:
        status_code = 400
        content = b""
        text = ""

        def json(self):
            return {"error": {"message": "The model requires terms acceptance"}}

    monkeypatch.setattr(llm.requests, "post", lambda url, headers=None, json=None, timeout=None: sent.append(json) or R())
    chain = [llm.Provider("Groq", llm.GROQ_BASE, "k", ["m"])]
    with pytest.raises(llm.ServiceError) as exc:
        llm.speak(chain, "مَرْحَبًا", "Noura")
    assert sent[0]["voice"] == "noura" and str(exc.value) == "tts_terms" and exc.value.detail == llm.TERMS_URL


@pytest.mark.parametrize("status,code", [(401, "tts_off"), (429, "tts_busy"), (503, "tts_failed")])
def test_tts_failures_are_classified(monkeypatch, status, code):
    class R:
        status_code = status
        content = b""
        text = "nope"

        def json(self):
            raise ValueError

    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: R())
    with pytest.raises(llm.ServiceError) as exc:
        llm.speak([llm.Provider("Groq", llm.GROQ_BASE, "k", ["m"])], "مَرْحَبًا", "fahad")
    assert str(exc.value) == code


def test_journey_tolerates_damaged_rows():
    rows = [{"scene_id": "x", "overall": None, "points": "oops", "created": "not a date", "missions_total": None},
            {"scene_id": "y", "overall": "90", "points": 12, "created": "2026-01-01T10:00:00"}]
    assert journey.total_points(rows) == 12 and journey.best_scores(rows) == {"x": 0, "y": 90}
    assert journey.longest_streak(rows) == 1 and len(journey.badges(rows)) == 16
    pts, _ = journey.points_for({"scene_id": "z", "missions_done": None, "overall": None, "created": "bad"}, rows)
    assert pts >= 0


def test_store_errors_become_store_errors(tmp_path):
    db = store.SQLiteStore(tmp_path / "s.db")
    db._db.close()
    with pytest.raises(store.StoreError):
        db.get_user("amina")
    assert not store.check_password("x", "", "") and not store.check_password("x", "zz-not-hex", "abc")


def test_unwritable_database_falls_back_to_memory(monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.delenv("DARB_DB", raising=False)
    db = store.open_store(sqlite_path=blocker / "sub" / "darb.db")  # parent is a file, so the folder can't be made
    db.create_user("amina", "Amina", *store.hash_password("secret1"))
    assert db.get_user("amina")["display"] == "Amina"


def test_supabase_non_json_reply_is_a_store_error(monkeypatch):
    class R:
        status_code = 200

        def json(self):
            raise ValueError

    monkeypatch.setattr(store.requests, "request", lambda *a, **k: R())
    with pytest.raises(store.StoreError):
        store.SupabaseStore("https://x.supabase.co", "k").get_user("amina")
