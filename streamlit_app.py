"""Darb — practise the Arabic you need on campus, one real situation at a time."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import asdict, fields
from datetime import datetime
from html import escape
from pathlib import Path

import streamlit as st

st.set_page_config(page_title="Darb · درب", page_icon=":material/signpost:", layout="wide")

from core import coach, journey, llm, store  # noqa: E402
from core.scenes import BY_ID, CATEGORIES, Person, Scene, make_scene, phrase, scenes_for  # noqa: E402

ROOT = Path(__file__).parent
st.html(f"<style>{(ROOT / 'assets' / 'style.css').read_text(encoding='utf-8')}</style>")

ERRORS = {
    "no_key": "Darb needs a free Groq key to talk. Add one under “Model & keys” at the top right.",
    "bad_key": "That API key was refused. Check it under “Model & keys”.",
    "rate_limited": "The free tier is busy for a moment. Wait about 20 seconds and send it again.",
    "network": "Couldn't reach the model. Check your connection and try again.",
    "bad_response": "The reply came back garbled. Send your message again.",
    "stt_failed": "Couldn't make out the recording. Try again a little closer to the mic, or type it.",
    "no_stt": "Voice input needs a Groq key. You can still type.",
    "empty_audio": "That recording was silent. Try again, or type your reply.",
    "service": "The model service had a hiccup. Try again in a moment.",
    "busy": "The model service is overloaded right now. Try again in a minute.",
    "daily_limit": ("Today's free allowance for this key is nearly used up, so the models are asking Darb to wait several "
                    "minutes. Try again later, or add a free Gemini key as a backup."),
}


def error_code(exc: Exception, fallback: str = "bad_response") -> str:
    code = str(exc)
    if code == "rate_limited":
        try:
            if float(getattr(exc, "detail", "") or 0) > 120:  # minutes, not seconds: the daily allowance
                return "daily_limit"
        except ValueError:
            pass
    if code in ERRORS:
        return code
    return "service" if code.startswith("http_5") else fallback


def plain(text: str, limit: int = 40) -> str:
    """A display name safe to show in widget labels, which render Markdown."""
    return re.sub(r"[\\`*_\[\]()<>#~|!{}$]", "", str(text or "")).strip()[:limit]


def get_scene(scene_id: str):
    return st.session_state.custom.get(scene_id) or BY_ID.get(scene_id)


for k, v in {
    "view": "home", "profile": coach.Profile(), "session": None, "debrief": None, "error": None,
    "groq_key": "", "gemini_key": "", "audio": None, "last_autoplay": None, "needs_opening": False,
    "custom": {}, "user": None, "attempts": [],
}.items():
    st.session_state.setdefault(k, v)


# ---------------------------------------------------------------- accounts


@st.cache_resource(show_spinner=False)
def get_store():
    return store.open_store(llm._secret("SUPABASE_URL"), llm._secret("SUPABASE_KEY"), ROOT / "data" / "darb.db")


def sso_configured() -> bool:
    """Google sign-in shows only when it can actually work: an [auth] section with its keys, and Authlib installed."""
    try:
        auth = st.secrets.get("auth") or {}
        ready = all(auth.get(k) for k in ("redirect_uri", "cookie_secret", "client_id", "client_secret", "server_metadata_url"))
    except Exception:  # noqa: BLE001 - no secrets file at all
        return False
    if not ready:
        return False
    try:
        import authlib  # noqa: F401
    except ImportError:
        return False
    return True


def google_sign_in() -> None:
    try:
        st.login()
    except Exception:  # noqa: BLE001 - misconfigured [auth] secrets
        st.session_state.auth_error = "Google sign-in isn't set up correctly on this server. Use a username instead."


def sso_user() -> dict | None:
    try:
        if sso_configured() and st.user.is_logged_in and st.user.get("email"):
            return {"email": str(st.user.get("email")).lower(), "name": str(st.user.get("name") or "")}
    except Exception:  # noqa: BLE001
        return None
    return None


def scene_to_json(sc: Scene) -> dict:
    return asdict(sc)


SCENE_FIELDS = {f.name for f in fields(Scene)}
PERSON_FIELDS = {f.name for f in fields(Person)}


def scene_from_json(d: dict) -> Scene:
    def person(p: dict) -> Person:
        return Person(**{k: v for k, v in p.items() if k in PERSON_FIELDS})

    d = {k: v for k, v in d.items() if k in SCENE_FIELDS}
    d.update(male=person(d["male"]), female=person(d["female"]))
    for f in ("missions", "title_prefix"):
        d[f] = tuple(d[f])
    d["phrases"] = tuple(tuple(p) for p in d["phrases"])
    if d.get("category") not in CATEGORIES:
        d["category"] = "daily"
    d["level"] = max(1, min(3, int(d.get("level") or 2)))
    if not d["missions"]:
        raise ValueError("a situation needs missions")
    return Scene(**d)


def load_profile(raw: str | None, fallback: coach.Profile) -> coach.Profile:
    saved = json.loads(raw or "{}")
    if not isinstance(saved, dict) or not saved:
        return fallback
    p = coach.Profile(**{k: str(v) for k, v in saved.items() if k in coach.Profile.__dataclass_fields__ and v is not None})
    if p.native not in coach.NATIVE_LANGUAGES:
        p.native = "English"
    if p.level not in coach.LEVELS:
        p.level = "starter"
    if p.gender not in ("m", "f"):
        p.gender = "m"
    if p.role not in ("", "student", "faculty"):
        p.role = ""
    p.name = p.name[:30]
    return p


def load_custom(raw: str | None) -> dict[str, Scene]:
    saved = json.loads(raw or "{}")
    out = {}
    for k, v in (saved.items() if isinstance(saved, dict) else ()):
        try:
            out[k] = scene_from_json(v)
        except (ValueError, TypeError, KeyError, AttributeError):
            continue  # skip one damaged situation rather than lose them all
    return out


def guest() -> bool:
    user = st.session_state.user
    return not user or user.get("guest", False)


def enter(username: str, display: str, row: dict | None = None, is_guest: bool = False, sso: bool = False) -> None:
    """Start a signed-in (or guest) session, restoring the saved profile, situations and history."""
    display = plain(display)
    st.session_state.user = {"username": username, "display": display, "guest": is_guest, "sso": sso}
    profile = coach.Profile(name=display.split(" ")[0][:30] if display else "")
    custom, attempts, problems = {}, [], False
    if row:
        try:
            profile = load_profile(row.get("profile"), profile)
        except (ValueError, TypeError):
            problems = True
        try:
            custom = load_custom(row.get("custom"))
        except (ValueError, TypeError):
            problems = True
        try:
            attempts = get_store().attempts(username)
        except store.StoreError:
            problems = True
    if problems:
        st.session_state.account_note = "Some of your saved progress couldn't be loaded."
    st.session_state.update(profile=profile, custom=custom, attempts=attempts, view="home", session=None, debrief=None,
                            saved_profile=None, error=None, audio=None, auth_error=None, create_error=None)
    for k in ("p_name", "p_native", "p_level", "p_gender", "cat", "q", "c_desc", "c_who", "c_ex", "si_pw", "su_pw"):
        st.session_state.pop(k, None)


def save_user(**fields) -> None:
    if guest():
        return
    try:
        get_store().update_user(st.session_state.user["username"], **{k: store.dumps(v) for k, v in fields.items()})
    except store.StoreError:
        st.toast("Couldn't save to your account just now. It will try again next time.", icon=":material/cloud_off:")


def save_profile() -> None:
    save_user(profile=asdict(st.session_state.profile))


def save_custom() -> None:
    save_user(custom={k: scene_to_json(v) for k, v in st.session_state.custom.items()})


def do_sign_in() -> None:
    username = st.session_state.get("si_user", "").strip().lower()
    password = st.session_state.pop("si_pw", "")
    try:
        row = get_store().get_user(username) if username else None
    except store.StoreError:
        st.session_state.auth_error = "The account service isn't reachable right now. Try again, or continue as a guest."
        return
    if not row or not store.check_password(password, row.get("salt") or "", row.get("pw_hash") or ""):
        st.session_state.auth_error = "That username and password don't match."
        return
    st.session_state.auth_error = None
    enter(username, row.get("display") or username, row)


def do_sign_up() -> None:
    username = st.session_state.get("su_user", "").strip().lower()
    display = plain(st.session_state.get("su_name", ""))
    password = st.session_state.pop("su_pw", "")
    if not store.USERNAME.match(username):
        st.session_state.auth_error = "Usernames are 3–24 characters: letters, numbers, dots, dashes or underscores."
        return
    if not 6 <= len(password) <= 128:
        st.session_state.auth_error = "Use a password of 6 to 128 characters."
        return
    salt, digest = store.hash_password(password)
    try:
        get_store().create_user(username, display or username, salt, digest)
    except store.StoreError as exc:
        st.session_state.auth_error = ("That username is taken. Pick another." if str(exc) == "taken"
                                       else "The account service isn't reachable right now. Try again, or continue as a guest.")
        return
    st.session_state.auth_error = None
    enter(username, display or username, {"profile": "{}", "custom": "{}"})


def do_guest() -> None:
    enter("guest", "", is_guest=True)


def sign_out() -> None:
    sso = (st.session_state.user or {}).get("sso")
    for k in ("user", "profile", "custom", "attempts", "session", "debrief", "audio", "error"):
        st.session_state.pop(k, None)
    st.session_state.view = "home"
    if sso:
        st.logout()


def sso_enter(info: dict) -> None:
    username = "g:" + info["email"]
    try:
        db = get_store()
        row = db.get_user(username)
        if not row:
            try:
                db.create_user(username, plain(info["name"]) or info["email"].split("@")[0], "", "")
            except store.StoreError as exc:
                if str(exc) != "taken":  # "taken": another tab created it a moment ago
                    raise
            row = db.get_user(username) or {"profile": "{}", "custom": "{}"}
    except store.StoreError:
        row = None
        st.session_state.account_note = "Signed in, but your saved progress couldn't be reached. Practice still works."
    enter(username, (row or {}).get("display") or info["name"] or info["email"], row, sso=True)


def record_attempt(scene: Scene, session: coach.Session, rep: coach.Debrief) -> dict:
    """Save this finished conversation once and work out the points and any new badges."""
    if session.award is not None:
        return session.award
    previous = list(st.session_state.attempts)
    attempt = {
        "scene_id": scene.id, "title": scene.title, "category": scene.category,
        "custom": int(scene.id in st.session_state.custom), "missions_done": len(session.done),
        "missions_total": len(scene.missions), "spoken": sum(1 for ln in session.lines if ln.speaker == "you" and ln.spoken),
        "turns": session.student_turns, "words": len(session.words), "created": store.now_iso(),
        "overall": round(sum(max(0, min(100, int(v))) for v in
                             (rep.task_completion, rep.accuracy, rep.vocabulary, rep.fluency)) / 4),
    }
    attempt["points"], parts = journey.points_for(attempt, previous)
    before = {b.id for b in journey.badges(previous) if b.earned}
    st.session_state.attempts = previous + [attempt]
    new_badges = [b.name for b in journey.badges(st.session_state.attempts) if b.earned and b.id not in before]
    before_rank, _ = journey.rank(journey.total_points(previous))
    after_rank, _ = journey.rank(journey.total_points(st.session_state.attempts))
    if not guest():
        try:
            get_store().add_attempt(st.session_state.user["username"], attempt)
        except store.StoreError:
            st.toast("Couldn't save this review to your account.", icon=":material/cloud_off:")
    session.award = {"points": attempt["points"], "parts": parts, "badges": new_badges,
                     "rank_up": after_rank[1] if after_rank != before_rank else ""}
    return session.award


@st.cache_data(ttl=3600, show_spinner=False)
def get_chain(groq_key: str, gemini_key: str) -> list[llm.Provider]:
    return llm.providers(groq_key, gemini_key)


def chain() -> list[llm.Provider]:
    return get_chain(st.session_state.groq_key.strip(), st.session_state.gemini_key.strip())


def html(markup: str) -> None:
    st.html(markup)


# ---------------------------------------------------------------- actions


def start_scene(scene_id: str) -> None:
    st.session_state.session = coach.Session(scene_id)
    st.session_state.debrief = None
    st.session_state.error = None
    st.session_state.audio = None
    st.session_state.needs_opening = True
    st.session_state.view = "scene"


def go_home() -> None:
    st.session_state.view = "home"
    st.session_state.error = None


def key_id() -> str:
    """Which Groq key is in use, without keeping the key itself."""
    key = next((p.key for p in chain() if p.name == "Groq"), "")
    return hashlib.sha256(key.encode()).hexdigest()[:16] if key else ""


def make_audio(session: coach.Session, scene) -> None:
    idx = len(session.lines) - 1
    voice = scene.person(st.session_state.profile.gender).voice
    off = st.session_state.get("tts_off")
    if off and off["key"] == key_id():  # this key can't use the Saudi voice: don't wait for the same refusal every turn
        st.session_state.audio = {"idx": idx, "wav": None, "why": off["why"], "code": off["code"]}
        return
    wav, why, code = None, "", ""
    try:
        wav = llm.speak(chain(), session.lines[idx].arabic, voice)
    except llm.ServiceError as exc:
        code, why = str(exc), exc.detail or "The Saudi voice isn't available right now."
        if code in ("tts_terms", "tts_off", "no_tts"):
            st.session_state.tts_off = {"key": key_id(), "why": why, "code": code}
    st.session_state.audio = {"idx": idx, "wav": wav, "why": why, "code": code}


def check_custom(scene, profile: coach.Profile):
    """A situation saved before its missions were checked (or whose check failed): check it now, once."""
    try:
        fixed = coach.repair_scene(chain(), scene, profile)
    except llm.ServiceError:
        return scene
    if fixed is not scene:
        st.session_state.custom[scene.id] = fixed
        save_custom()
    return fixed


def take_turn(student_text: str | None, spoken: bool = False) -> None:
    session: coach.Session = st.session_state.session
    scene = get_scene(session.scene_id)
    profile: coach.Profile = st.session_state.profile
    if student_text is None:
        if session.scene_id in st.session_state.custom and not scene.checked:
            scene = check_custom(scene, profile)
        session.history.append({"role": "user", "content": coach.OPENING_CUE})
    else:
        coach.add_student_line(session, student_text, spoken)
    try:
        turn, engine = coach.generate_turn(chain(), scene, profile, session)
        if not turn.reply.strip():
            raise llm.ServiceError("bad_response")
    except llm.ServiceError as exc:
        if student_text is None:
            session.history.pop()
        else:
            coach.drop_last_student_line(session)
        st.session_state.error = {"code": error_code(exc), "text": student_text, "spoken": spoken,
                                  "opening": student_text is None}
        return
    coach.apply_turn(session, turn, scene)
    session.engine = engine
    st.session_state.error = None
    if not session.finished:
        try:  # a separate, learner-side request; the turn stands even if this fails
            session.suggestions = coach.suggest(chain(), scene, profile, session)
        except llm.ServiceError:
            session.suggestions = []
    make_audio(session, scene)


# ---------------------------------------------------------------- shared pieces


def choose_role(role: str) -> None:
    st.session_state.profile.role = role
    st.session_state.view = "home"
    st.session_state.pop("cat", None)
    st.session_state.pop("q", None)
    if role:
        save_profile()


def account_menu() -> None:
    user = st.session_state.user
    if not user:
        return
    pts = journey.total_points(st.session_state.attempts)
    label = f"{user['display'] or 'Guest'} · {pts} pts"
    with st.popover(label, icon=":material/person:", width="stretch"):
        (low, name, name_ar), nxt = journey.rank(pts)
        html(f'<div class="d-acct"><span class="ar">{name_ar}</span><b>{name}</b> · {pts} points</div>')
        if nxt:
            st.progress(rank_progress(pts, low, nxt[0]), text=f"{nxt[0] - pts} points to {nxt[1]}")
        st.button("My journey", key="open_journey", icon=":material/military_tech:", width="stretch",
                  on_click=lambda: st.session_state.update(view="journey"))
        if user.get("guest"):
            st.caption("You're practising as a guest. Points last until you close this tab.")
            st.button("Sign in to keep progress", key="guest_signin", icon=":material/login:", width="stretch", on_click=sign_out)
        else:
            st.button("Sign out", key="sign_out", icon=":material/logout:", width="stretch", on_click=sign_out)


def rank_progress(pts: int, low: int, high: int) -> float:
    """How far through the current rank, 0 to 1."""
    return max(0.0, min(1.0, (pts - low) / max(1, high - low)))


def top_bar() -> None:
    role = st.session_state.profile.role
    left, mid, acct, right = st.columns([2.4, 1, 1.25, 1], vertical_alignment="bottom")
    with acct:
        account_menu()
    if role:
        mid.button("Faculty · switch" if role == "faculty" else "Student · switch", key="switch_role",
                   icon=":material/swap_horiz:", type="tertiary",
                   on_click=choose_role, args=("",), width="stretch",
                   help="Switch between student and faculty situations")
    with left:
        html("""<div class="d-bar" style="border:none;margin:0;padding:0">
                  <div class="d-mark"><span class="ar">دَرْب</span><span class="lat">Darb</span></div>
                </div>""")
    with right:
        with st.popover("Model & keys", icon=":material/tune:", width="stretch"):
            providers = chain()
            if providers:
                for p in providers:
                    st.markdown(f"**{p.name}** · `{p.models[0] if p.models else '—'}`")
                st.caption("Voice: whisper-large-v3 (listening), Orpheus Saudi Arabic (speaking).")
            else:
                st.caption("No key configured on this server yet.")
            st.text_input("Groq API key", type="password", key="groq_key",
                          help="Free, no card: console.groq.com/keys. Stays in this browser tab only.")
            st.text_input("Gemini API key (optional backup)", type="password", key="gemini_key",
                          help="Free at aistudio.google.com/apikey. Used if Groq is busy.")
    html('<div class="d-bar"><span></span><span class="meta">Spoken Arabic practice for international students and faculty</span></div>')


def footer(engine: str = "") -> None:
    html(f"""<div class="d-foot"><span>Built for the Arabic Language Hackathon · Imam Mohammad Ibn Saud Islamic University</span>
             <span>{escape(engine) if engine else "Runs on free, open models"}</span></div>""")


def show_error() -> None:
    err = st.session_state.error
    if not err:
        return
    with st.container(horizontal=True, vertical_alignment="center"):
        st.warning(ERRORS.get(err["code"], ERRORS["bad_response"]), icon=":material/info:")
        if err.get("opening"):  # the other person never spoke: let them try to start again (after fixing a key, too)
            st.button("Try again", key="retry_open", icon=":material/refresh:",
                      on_click=lambda: st.session_state.update(error=None, needs_opening=True))
        elif err.get("text") and err["code"] not in ("no_key", "bad_key"):
            if st.button("Send again", key="retry", icon=":material/refresh:"):
                st.session_state.error = None
                with st.spinner("Sending…"):
                    take_turn(err["text"], err.get("spoken", False))
                st.rerun()


# ---------------------------------------------------------------- home


LEVEL_TAGS = {1: "Easy", 2: "Everyday", 3: "Challenging"}

HERO = {
    "student": ("Practise the Arabic you’ll <em>actually</em> need on campus.",
                "From the registrar’s desk to the exam hall, talk real situations through with Saudi staff and "
                "classmates. Speak or type. You get quiet corrections in your own language as you go, and a short review at the end."),
    "faculty": ("Run your class, your paperwork and your clinic visits <em>in Arabic</em>.",
                "Practise the conversations non-Arabic-speaking faculty meet every week: students after class, HR and "
                "finance, hospital appointments, the research deanship. Speak or type, and get quiet corrections in your own language."),
}


def signin_view() -> None:
    top_bar()
    html("""<section class="d-hero">
      <div><h1>Arabic for the conversations that <em>matter</em> at university.</h1></div>
      <div><p>Real situations for international students and faculty, a Saudi voice on the other side, and gentle
      corrections in your own language. Sign in to earn points, collect badges and keep your streak going.</p>
      <div class="ar-line">خُطْوَةً خُطْوَةً، تُصْبِحُ العَرَبِيَّةُ لُغَةَ يَوْمِكَ</div></div>
    </section>""")
    _, mid, _ = st.columns([1, 1.5, 1])
    with mid, st.container(key="auth"):
        mode = st.segmented_control("Account", ["in", "up"], default="in", required=True, key="auth_mode",
                                    format_func={"in": "Sign in", "up": "Create account"}.__getitem__,
                                    label_visibility="collapsed", width="stretch")
        if mode == "in":
            with st.form("f_signin", border=False):
                st.text_input("Username", key="si_user", autocomplete="username")
                st.text_input("Password", type="password", key="si_pw", max_chars=128, autocomplete="current-password")
                st.form_submit_button("Sign in", key="do_signin", type="primary", width="stretch", on_click=do_sign_in)
        else:
            with st.form("f_signup", border=False):
                st.text_input("Your name", key="su_name", max_chars=40, placeholder="How we greet you")
                st.text_input("Choose a username", key="su_user", max_chars=24, help="3–24 letters, numbers, dots, dashes or underscores")
                st.text_input("Choose a password", type="password", key="su_pw", help="At least 6 characters",
                              max_chars=128, autocomplete="new-password")
                st.form_submit_button("Create account", key="do_signup", type="primary", width="stretch", on_click=do_sign_up)
        if st.session_state.get("auth_error"):
            st.warning(st.session_state.auth_error, icon=":material/info:")
        if sso_configured():
            st.button("Continue with Google", key="sso", icon=":material/account_circle:", width="stretch",
                      on_click=google_sign_in)
        html('<div class="d-or"><span>or</span></div>')
        st.button("Try it as a guest", key="guest", icon=":material/arrow_forward:", type="tertiary", width="stretch",
                  on_click=do_guest, help="Nothing is saved after you close the tab.")
    footer()


def welcome() -> None:
    top_bar()
    html("""<section class="d-hero single">
      <div><h1>Arabic for the conversations that <em>matter</em> at university.</h1>
      <p>Real situations, a Saudi voice on the other side, and gentle corrections in your own language.
      Choose who you are and we’ll show you the situations you’ll actually meet.</p></div>
    </section>""")
    html('<p class="d-label">Who’s practising?</p>')
    cards = {
        "student": ("طَالِبٌ دَوْلِيٌّ", "I’m an international student",
                    ["Registration and exams", "Your monthly allowance", "Clinic and pharmacy", "Making friends"]),
        "faculty": ("عُضْوُ هَيْئَةِ التَّدْرِيسِ", "I’m a faculty member",
                    ["Your classes and students", "HR, contracts and leave", "Hospital appointments", "Research and colleagues"]),
    }
    cols = st.columns(2, gap="medium")
    for col, (role, (ar, label, examples)) in zip(cols, cards.items()):
        count = len(scenes_for(role))
        with col, st.container(key=f"role_card_{role}"):
            items = "".join(f"<li>{escape(e)}</li>" for e in examples)
            html(f"""<div class="d-role"><div class="ar">{ar}</div><h3>{escape(label)}</h3>
                     <ul>{items}</ul><p class="count">{count} situations</p></div>""")
            st.button("Start here", key=f"role_{role}", type="primary", icon=":material/arrow_forward:",
                      on_click=choose_role, args=(role,), width="stretch")
    footer()


EXAMPLES = {
    "student": ["Ask my neighbour in the dorm to keep the noise down at night",
                "Return a phone charger that stopped working to the shop",
                "Ask the imam of the campus mosque about the Friday sermon times"],
    "faculty": ["Ask the dean's office to fund my trip to a conference",
                "Tell a student their project is late and agree what happens next",
                "Ask my child's school about extra Arabic support"],
}


def use_example() -> None:
    if st.session_state.get("c_ex"):
        st.session_state.c_desc = st.session_state.c_ex


def build_custom(profile: coach.Profile) -> None:
    desc = st.session_state.get("c_desc", "").strip()
    if len(desc) < 8:
        st.session_state.create_error = "Describe the situation in a few words first, e.g. who you need to see and why."
        return
    system, msgs = coach.custom_scene_prompt(profile, desc, st.session_state.get("c_who", ""))
    with st.spinner("Setting the scene…"):
        try:
            data, _ = llm.chat_json(chain(), system, msgs, coach.CustomScene)
            if problems := coach.builder_problems(data):  # ask once for what it left out or got wrong
                again = msgs + [{"role": "assistant", "content": data.model_dump_json()},
                                {"role": "user", "content": problems}]
                try:
                    fixed, _ = llm.chat_json(chain(), system, again, coach.CustomScene)
                    if len(coach.builder_problems(fixed)) < len(problems):
                        data = fixed
                except llm.ServiceError:
                    pass  # keep the first version: usable, if imperfect
            sid = f"custom_{datetime.now():%Y%m%d%H%M%S}_{secrets.token_hex(2)}"
            scene = make_scene(sid, profile.role or "student", title=data.title, title_ar=data.title_ar, place=data.place,
                               role=data.role, situation=data.situation, missions=data.missions,
                               phrases=[(p.arabic, p.translation) for p in data.phrases], category=data.category,
                               level=data.level, formal_title=data.formal_title, stance=data.character_brief, learner_role=data.learner_role)
            try:  # missions and phrases must be the learner's own part, or the suggestions follow them to the other side
                scene = coach.repair_scene(chain(), scene, profile)
            except llm.ServiceError:
                pass  # checked again when the situation opens
        except llm.ServiceError as exc:
            st.session_state.create_error = ERRORS[error_code(exc)]
            return
        except (ValueError, TypeError):
            st.session_state.create_error = ERRORS["bad_response"]
            return
    st.session_state.custom[sid] = scene
    save_custom()
    st.session_state.create_error = None
    st.session_state.pop("c_desc", None)
    start_scene(sid)
    st.rerun()


def create_panel(profile: coach.Profile) -> None:
    with st.container(key="create"):
        html("""<div class="d-create"><p class="d-label">Your own situation</p>
                <h3>Can’t find your situation? Describe it and practise it.</h3></div>""")
        c1, c2, c3 = st.columns([2.2, 1, 0.9], gap="small", vertical_alignment="bottom")
        c1.text_input("What happens?", key="c_desc", max_chars=400,
                      placeholder="e.g. " + EXAMPLES[profile.role or "student"][0])
        c2.text_input("Who will you talk to? (optional)", key="c_who", max_chars=80, placeholder="e.g. the dean's secretary")
        if c3.button("Build it and start", key="build", type="primary", icon=":material/play_arrow:", width="stretch",
                     disabled=not chain()):
            build_custom(profile)
        st.pills("Ideas", EXAMPLES[profile.role or "student"], key="c_ex", on_change=use_example)
        if st.session_state.get("create_error"):
            st.warning(st.session_state.create_error, icon=":material/info:")


def scene_card(sc, profile: coach.Profile) -> None:
    person = sc.person(profile.gender)
    title = sc.title_prefix[1 if profile.gender == "f" else 0]
    missions = "".join(f"<li>{escape(m)}</li>" for m in sc.missions)
    cat_name = CATEGORIES[sc.category][0]
    dots = "".join(f'<i class="{"on" if i <= sc.level else ""}"></i>' for i in (1, 2, 3))
    best = journey.best_scores(st.session_state.attempts).get(sc.id)
    badge = f'<span class="d-badge">Practised · {best}</span>' if best is not None else ""
    if sc.id in st.session_state.custom:
        badge = '<span class="d-badge yours">Yours</span>' + badge
    with st.container(key=f"card_{sc.id}"):
        html(f"""<div class="d-card">
            <div class="d-card-meta"><span>{escape(cat_name)}</span><span class="d-level" title="{LEVEL_TAGS[sc.level]}">{dots}
            {LEVEL_TAGS[sc.level]}</span></div>
            <div class="ar title-ar">{escape(sc.title_ar)}</div>
            <h3>{escape(sc.title)} {badge}</h3><p class="place">{escape(sc.place)}</p>
            <ol>{missions}</ol>
            <p class="with">With <b>{escape(person.name_en)}</b>
               <span class="ar" style="font-size:1rem">({escape((title + ' ' + person.name_ar).strip())})</span>,
               {escape(sc.role_plain)}</p></div>""")
        st.button("Practise again" if best is not None else "Start", key=f"start_{sc.id}", on_click=start_scene,
                  args=(sc.id,), type="secondary" if best is not None else "primary",
                  icon=":material/replay:" if best is not None else ":material/arrow_forward:", disabled=not chain())


def home() -> None:
    profile: coach.Profile = st.session_state.profile
    if not profile.role:
        welcome()
        return
    top_bar()
    h1, lede = HERO[profile.role]
    html(f"""<section class="d-hero">
      <div><h1>{h1}</h1></div>
      <div><p>{lede}</p>
      <ol class="d-steps"><li><b>Pick</b> a situation</li><li><b>Talk</b> it through</li><li><b>Review</b> and keep the phrases</li></ol></div>
    </section>""")

    with st.container(key="profile"):
        html('<p class="d-label">About you</p>')
        c1, c2, c3, c4 = st.columns([1, 1, 1.75, 0.75])
        profile.name = c1.text_input("Your first name", value=profile.name, placeholder="e.g. Amina", max_chars=30,
                                     key="p_name")
        profile.native = c2.selectbox("Explain things to me in", coach.NATIVE_LANGUAGES,
                                      index=coach.NATIVE_LANGUAGES.index(profile.native), key="p_native")
        profile.level = c3.segmented_control(
            "My Arabic", list(coach.LEVELS), default=profile.level, required=True, key="p_level",
            format_func={k: v[0] for k, v in coach.LEVELS.items()}.__getitem__,
            help=" · ".join(f"{v[0]}: {v[1]}" for v in coach.LEVELS.values()),
        )
        profile.gender = c4.segmented_control(
            "Address me as", ["m", "f"], default=profile.gender, required=True, key="p_gender",
            format_func={"m": "He", "f": "She"}.__getitem__,
            help="Arabic verbs and pronouns change with gender. You'll talk with someone of the same gender, as in Saudi university offices and sections.",
        )

    if asdict(profile) != st.session_state.get("saved_profile"):
        st.session_state.saved_profile = asdict(profile)
        save_profile()

    if not chain():
        st.info("This copy of Darb has no model key yet. Paste a free Groq key under **Model & keys** (top right) "
                "and you're ready. It takes about a minute at console.groq.com/keys.", icon=":material/key:")

    st.space("medium")
    create_panel(profile)

    scenes = [sc for sc in st.session_state.custom.values() if sc.for_role(profile.role)] + scenes_for(profile.role)
    st.space("medium")
    best = journey.best_scores(st.session_state.attempts)
    done = sum(1 for sc in scenes if sc.id in best)
    f1, f2 = st.columns([3, 1.2], vertical_alignment="bottom")
    f1.html(f'<div class="d-list-head"><p class="d-label">Choose a situation</p>'
            f'<span class="d-progress">{done} of {len(scenes)} practised</span></div>')
    cats = [c for c in CATEGORIES if any(sc.category == c for sc in scenes)]
    query = f2.text_input("Search", key="q", placeholder="Search: clinic, leave, exam…", label_visibility="collapsed",
                          icon=":material/search:").strip().lower()
    cat = st.pills("Category", cats, key="cat", label_visibility="collapsed",
                   format_func=lambda c: f"{CATEGORIES[c][1]} {CATEGORIES[c][0]}")
    shown = [sc for sc in scenes if (not cat or sc.category == cat)
             and (not query or query in " ".join((sc.title, sc.place, sc.situation, sc.role, sc.title_ar)).lower())]
    if not shown:
        html('<div class="d-empty">No situation matches that. Try another word, or clear the filter.</div>')
    cols = st.columns(3, gap="medium")
    for i, sc in enumerate(shown):
        with cols[i % 3]:
            scene_card(sc, profile)
    footer()


# ---------------------------------------------------------------- scene


def render_lines(session: coach.Session, scene, show_tr: bool, show_tl: bool, harakat: bool) -> str:
    profile: coach.Profile = st.session_state.profile
    person = scene.person(profile.gender)
    you = escape(profile.name.strip() or "You")

    def ar(text: str) -> str:
        return escape(text if harakat else coach.strip_harakat(text))

    out = []
    for ln in session.lines:
        if ln.speaker == "them":
            extra = ""
            if show_tl and ln.transliteration:
                extra += f'<div class="tl">{escape(ln.transliteration)}</div>'
            if show_tr and ln.translation:
                extra += f'<div class="tr">{escape(ln.translation)}</div>'
            out.append(f"""<div class="d-line them"><div class="d-who"><span class="dot"></span>{escape(person.name_en)}
                        <span class="ar" style="font-size:.95rem">{escape(person.name_ar)}</span></div>
                        <div class="ar">{ar(ln.arabic)}</div>{extra}</div>""")
        else:
            fix = ""
            fb = ln.feedback
            if fb and (fb.note.strip() or not fb.ok):
                better = ""
                if fb.corrected.strip() and coach.strip_harakat(fb.corrected).strip() != coach.strip_harakat(ln.arabic).strip():
                    better = f'<span class="ar">{ar(fb.corrected)}</span>'
                cls = "d-fix good" if fb.ok else "d-fix"
                fix = f'<div class="{cls}">{better}{escape(fb.note)}</div>'
            mic = '<span class="d-mic">spoken</span>' if ln.spoken else ""
            out.append(f"""<div class="d-line you"><div class="d-who"><span class="dot"></span>{you} {mic}</div>
                        <div class="ar">{escape(ln.arabic)}</div>{fix}</div>""")
    if not out:
        out.append('<div class="d-empty">Your conversation will appear here.</div>')
    return "".join(out)


BROWSER_VOICE = """<!doctype html><html><head><meta charset="utf-8"><style>
body{margin:0;font:14px 'IBM Plex Sans',system-ui,sans-serif;color:#1F1A14;background:transparent;display:flex;align-items:center;gap:.7rem}
button{font:inherit;border:1px solid #D9CFBC;background:#FBF8F2;color:#1F1A14;border-radius:999px;padding:.3rem 1rem;cursor:pointer}
button:hover{border-color:#0E5A47} #s{color:#74695B;font-size:12.5px}</style></head><body>
<button id="b" type="button">&#9654; Listen</button><span id="s"></span>
<script>
const text = __TEXT__;
const b = document.getElementById("b"), s = document.getElementById("s");
const synth = window.speechSynthesis;
function arabicVoice() {
  const vs = synth ? synth.getVoices() : [];
  return vs.find(v => /^ar[-_]SA/i.test(v.lang)) || vs.find(v => /^ar/i.test(v.lang));
}
function refresh() {
  if (!synth) { s.textContent = "This browser can't read text aloud."; b.disabled = true; return; }
  s.textContent = arabicVoice() ? "" : "No Arabic voice found in this browser yet. Edge and Chrome on Android usually have one.";
}
if (synth) { synth.onvoiceschanged = refresh; }
refresh();
b.addEventListener("click", () => {
  if (!synth) return;
  synth.cancel();
  const u = new SpeechSynthesisUtterance(text);
  const v = arabicVoice();
  if (v) u.voice = v;
  u.lang = v ? v.lang : "ar-SA";
  u.rate = 0.85;
  u.onstart = () => { b.textContent = "\u25A0 Playing"; };
  u.onend = u.onerror = () => { b.innerHTML = "&#9654; Listen"; };
  synth.speak(u);
});
</script></body></html>"""


def voice_note(code: str, why: str) -> str:
    if code == "tts_terms":
        return ("Reading with your browser's voice. To switch on the Saudi voice, the admin of this Groq account accepts "
                f"the model's terms once, here: [Groq console]({llm.TERMS_URL}). Then start the situation again.")
    if code == "tts_busy":
        return "Reading with your browser's voice: the Saudi voice is busy for a moment."
    if code == "no_tts":
        return "Reading with your browser's voice. The Saudi voice needs a Groq key."
    return f"Reading with your browser's voice. The Saudi voice didn't load: {why}" if why else ""


def browser_voice(text: str, note: str = "") -> None:
    # The reply is model output: it only ever enters the page as a JSON string literal, with "<" escaped.
    literal = json.dumps(text, ensure_ascii=True).replace("<", "\\u003c").replace(">", "\\u003e")
    st.iframe(BROWSER_VOICE.replace("__TEXT__", literal), height=44)
    if note:
        st.caption(note)


def take_pick() -> None:
    """A tapped suggestion is said once; the pills reset so a failed send can't repeat itself on every rerun."""
    st.session_state.picked = st.session_state.get("sugg")
    st.session_state.sugg = None


def scene_view() -> None:
    session: coach.Session = st.session_state.session
    scene = get_scene(session.scene_id)
    profile: coach.Profile = st.session_state.profile
    person = scene.person(profile.gender)

    if st.session_state.needs_opening:
        st.session_state.needs_opening = False
        with st.spinner(f"{person.name_en} is coming over…"):
            take_turn(None)

    top_bar()
    st.button("All situations", icon=":material/arrow_back:", on_click=go_home, type="tertiary", key="back")
    html(f"""<div class="d-scene-head"><div><p class="d-kicker">{escape(CATEGORIES[scene.category][0])} · {escape(scene.place)}</p>
             <h2>{escape(scene.title)}</h2>
             <div class="sub">{escape(scene.situation)}</div></div><div class="ar">{escape(scene.title_ar)}</div></div>""")

    left, right = st.columns([2.15, 1], gap="large")
    with right:
        with st.container(key="side"):
            html('<p class="d-label">Your missions</p>')
            items = "".join(
                f'<li class="{"done" if i in session.done else ""}"><span class="d-box">{"✓" if i in session.done else ""}</span>'
                f'<span class="txt">{escape(m)}</span></li>'
                for i, m in enumerate(scene.missions, 1)
            )
            html(f'<ul class="d-missions">{items}</ul>')
            if session.finished:
                html('<div class="d-done-banner">That’s everything sorted. Ready for your review?</div>')
            st.button("Finish and review", key="finish", type="primary" if session.finished else "secondary",
                      icon=":material/fact_check:", disabled=session.student_turns < 2, width="stretch",
                      on_click=lambda: st.session_state.update(view="debrief"))
            st.space("small")
            html('<p class="d-label">Show</p>')
            show_tr = st.toggle("Translation", value=profile.level == "starter", key="show_tr")
            show_tl = st.toggle("Transliteration", value=profile.level == "starter", key="show_tl")
            harakat = st.toggle("Vowel marks", value=True, key="harakat")
            st.space("small")
            html('<p class="d-label">Phrases that help here</p>')
            html("".join(f'<div class="d-phr"><div class="ar">{escape(phrase(a, profile.gender, scene))}</div>'
                         f'<div class="en">{escape(e)}</div></div>' for a, e in scene.phrases))
            if session.words:
                st.space("small")
                html('<p class="d-label">Words you picked up</p>')
                html('<div class="d-words">' + "".join(
                    f'<span class="d-word" title="{escape(m)}"><span class="ar">{escape(w)}</span> · {escape(m)}</span>'
                    for w, m in session.words.items()) + "</div>")

    with left:
        if session.student_turns == 0 and not st.session_state.error:
            html(f"""<div class="d-tip"><b>Your turn.</b> Tap the microphone in the box below and answer {escape(person.name_en)}
                 out loud, or type. No Arabic keyboard? Write in English and you'll get the Arabic back.
                 Stuck? Open <i>Not sure what to say?</i></div>""")
        with st.container(key="transcript", height=480, autoscroll=True):
            html(render_lines(session, scene, show_tr, show_tl, harakat))
        audio = st.session_state.audio
        if audio and audio["idx"] == len(session.lines) - 1 and session.lines and session.lines[-1].speaker == "them":
            if audio["wav"]:
                st.audio(audio["wav"], format="audio/wav", autoplay=st.session_state.last_autoplay != (session.scene_id, audio["idx"]),
                         alt=f"{person.name_en} speaking")
                st.session_state.last_autoplay = (session.scene_id, audio["idx"])
            else:
                browser_voice(session.lines[-1].arabic, voice_note(audio.get("code", ""), audio.get("why", "")))
        show_error()

        if session.suggestions and not session.finished:
            labels = {s.arabic: s.translation for s in session.suggestions}
            with st.expander("Not sure what to say?", icon=":material/lightbulb:", expanded=profile.level == "starter"):
                st.pills("Tap one to say it", list(labels), key="sugg", on_change=take_pick,
                         format_func=lambda a: a if harakat else coach.strip_harakat(a))
                for a, t in labels.items():
                    st.caption(f"{coach.strip_harakat(a)} — {t}")

        value = st.chat_input("Speak with the mic, or type in Arabic (English is fine if you're stuck)", key="composer", accept_audio=True,
                              max_chars=400, disabled=not chain())

    text, spoken = None, False
    picked = st.session_state.pop("picked", None)
    if picked:
        text = picked
    elif value is not None:
        typed = (value.text or "").strip()
        rec = value.get("audio") if hasattr(value, "get") else getattr(value, "audio", None)
        if typed:
            text = typed
        elif rec is not None:
            with st.spinner("Listening…"):
                try:
                    heard = llm.transcribe(chain(), rec.getvalue())
                except llm.ServiceError as exc:
                    st.session_state.error = {"code": error_code(exc, "stt_failed"), "text": None}
                    st.rerun()
            if not heard:
                st.session_state.error = {"code": "empty_audio", "text": None}
                st.rerun()
            text, spoken = heard, True
    if text:
        with st.spinner(f"{person.name_en} is replying…"):
            take_turn(text, spoken)
        st.rerun()
    footer(session.engine)


# ---------------------------------------------------------------- debrief


def phrasebook_html(scene, profile: coach.Profile, rep: coach.Debrief, words: dict[str, str]) -> str:
    rows = "".join(f"<tr><td class='ar'>{escape(p.arabic)}</td><td>{escape(p.translation)}</td></tr>" for p in rep.keep_phrases)
    rows += "".join(f"<tr><td class='ar'>{escape(w)}</td><td>{escape(m)}</td></tr>" for w, m in words.items())
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Darb phrasebook · {escape(scene.title)}</title>
<link href="https://fonts.googleapis.com/css2?family=Amiri&family=IBM+Plex+Sans&display=swap" rel="stylesheet">
<style>body{{font-family:'IBM Plex Sans',sans-serif;max-width:720px;margin:40px auto;color:#1F1A14;padding:0 20px}}
h1{{font-weight:500}} td{{padding:10px 8px;border-bottom:1px solid #D9CFBC;vertical-align:top}}
.ar{{font-family:Amiri,serif;font-size:1.4rem;direction:rtl;text-align:right;width:55%}} table{{border-collapse:collapse;width:100%}}
p{{color:#74695B}}</style></head><body>
<h1>{escape(scene.title)} <span class="ar" style="font-size:1.3rem">{escape(scene.title_ar)}</span></h1>
<p>Phrasebook for {escape(profile.name or "you")} · from your Darb session</p><table>{rows}</table></body></html>"""


def debrief_view() -> None:
    session: coach.Session = st.session_state.session
    scene = get_scene(session.scene_id)
    profile: coach.Profile = st.session_state.profile
    if st.session_state.debrief is None:
        top_bar()
        system, msgs = coach.debrief_prompt(scene, profile, session)
        with st.spinner("Putting your review together…"):
            try:
                st.session_state.debrief, _ = llm.chat_json(chain(), system, msgs, coach.Debrief)
            except llm.ServiceError as exc:
                st.warning(ERRORS[error_code(exc)], icon=":material/info:")
                with st.container(horizontal=True):
                    st.button("Try again", icon=":material/refresh:", key="retry_debrief")
                    st.button("Back to the conversation", key="back_conv", on_click=lambda: st.session_state.update(view="scene"))
                return
        st.rerun()  # draw the page once more, with the points from this review in the top bar
    rep: coach.Debrief = st.session_state.debrief
    award = record_attempt(scene, session, rep)  # before the top bar, so its points total is up to date
    top_bar()
    html(f"""<div class="d-scene-head"><div><h2>How it went</h2>
             <div class="sub">{escape(scene.title)} · {len(session.done)} of {len(scene.missions)} missions ·
             {session.student_turns} things said</div></div><div class="ar">{escape(scene.title_ar)}</div></div>""")
    parts = "".join(f"<span>{escape(n)} <b>+{v}</b></span>" for n, v in award["parts"])
    extra = "".join(f'<span class="new">New badge · {escape(b)}</span>' for b in award["badges"])
    if award["rank_up"]:
        extra += f'<span class="new">New rank · {escape(award["rank_up"])}</span>'
    html(f'<div class="d-award"><div class="pts">+{award["points"]}<small>points</small></div>'
         f'<div class="why">{parts}{extra}</div></div>')
    html(f'<p class="d-summary" dir="auto">{escape(rep.summary)}</p>')

    def clamp(v: int) -> int:
        return max(0, min(100, int(v)))

    scores = [("Task", rep.task_completion), ("Accuracy", rep.accuracy), ("Vocabulary", rep.vocabulary), ("Fluency", rep.fluency)]
    html('<div class="d-scores">' + "".join(
        f'<div class="d-score"><div class="n">{clamp(v)}</div><div class="l">{n}</div><div class="bar"><i style="width:{clamp(v)}%"></i></div></div>'
        for n, v in scores) + "</div>")

    c1, c2 = st.columns(2, gap="large")
    with c1:
        html('<p class="d-label">What went well</p><ul class="d-list" dir="auto">'
             + "".join(f"<li>{escape(s)}</li>" for s in rep.strengths) + "</ul>")
    with c2:
        html('<p class="d-label">Work on next</p><ul class="d-list" dir="auto">'
             + "".join(f"<li>{escape(s)}</li>" for s in rep.to_practise) + "</ul>")

    st.space("medium")
    html('<p class="d-label">Phrases to keep</p>')
    html("".join(f'<div class="d-keep"><div class="en">{escape(p.translation)}</div><div class="ar">{escape(p.arabic)}</div></div>'
                 for p in rep.keep_phrases))
    st.space("medium")
    with st.container(horizontal=True):
        st.download_button("Save phrasebook", data=phrasebook_html(scene, profile, rep, session.words),
                           file_name=f"darb-{scene.id}-phrasebook.html", mime="text/html",
                           icon=":material/download:", on_click="ignore")
        st.button("Try this scene again", icon=":material/replay:", on_click=start_scene, args=(scene.id,), key="again")
        st.button("Choose another situation", type="primary", icon=":material/arrow_forward:", on_click=go_home, key="other")
    with st.expander("Read the whole conversation", icon=":material/notes:"):
        html(render_lines(session, scene, True, False, True))
    footer(session.engine)


# ---------------------------------------------------------------- journey


def day_label(iso) -> str:
    d = journey.day_of(iso)
    return "—" if d == journey.date.min else f"{d:%d %b}"


def journey_view() -> None:
    top_bar()
    st.button("All situations", icon=":material/arrow_back:", on_click=go_home, type="tertiary", key="back_journey")
    attempts = st.session_state.attempts
    pts = journey.total_points(attempts)
    (low, name, name_ar), nxt = journey.rank(pts)
    user = st.session_state.user or {}
    html(f"""<div class="d-scene-head"><div><p class="d-kicker">Your journey</p><h2>{escape(name)}</h2>
             <div class="sub">{escape(user.get('display') or 'Guest')} · {pts} points
             {'· ' + str(nxt[0] - pts) + ' to ' + escape(nxt[1]) if nxt else '· top rank'}</div></div>
             <div class="ar">{name_ar}</div></div>""")
    if nxt:
        st.progress(rank_progress(pts, low, nxt[0]))
    best = journey.best_scores(attempts)
    words = sum(int(a.get("words") or 0) for a in attempts)
    stats = [("Points", pts), ("Day streak", journey.streak(attempts)), ("Situations", len(best)),
             ("Conversations", len(attempts)), ("Words picked up", words)]
    html('<div class="d-stats">' + "".join(f'<div><div class="n">{v}</div><div class="l">{n}</div></div>' for n, v in stats) + "</div>")

    badges = journey.badges(attempts)
    got = sum(b.earned for b in badges)
    html(f'<p class="d-label">Badges · {got} of {len(badges)}</p><div class="d-badges">' + "".join(
        f'<div class="d-medal {"on" if b.earned else ""}"><div class="dot"></div><b>{escape(b.name)}</b><span>{escape(b.how)}</span></div>'
        for b in badges) + "</div>")

    st.space("medium")
    html('<p class="d-label">History</p>')
    if not attempts:
        html('<div class="d-empty">Finish a situation and it will show up here, with your points.</div>')
    else:
        rows = "".join(
            f"<tr><td>{day_label(a.get('created'))}</td><td>{escape(str(a.get('title') or 'A situation'))}</td>"
            f"<td>{journey.n(a.get('missions_done'))}/{journey.n(a.get('missions_total'))}</td>"
            f"<td>{journey.n(a.get('overall'))}</td><td>+{journey.n(a.get('points'))}</td></tr>"
            for a in reversed(attempts[-30:]))
        html(f'<table class="d-hist"><thead><tr><th>Day</th><th>Situation</th><th>Missions</th><th>Score</th>'
             f'<th>Points</th></tr></thead><tbody>{rows}</tbody></table>')
    if guest():
        st.info("You're a guest, so this disappears when you close the tab. Create an account to keep it.",
                icon=":material/info:")
    footer()


# ---------------------------------------------------------------- router

if st.session_state.user is None and (info := sso_user()):
    sso_enter(info)
if note := st.session_state.pop("account_note", None):
    st.toast(note, icon=":material/info:")

view = st.session_state.view
if st.session_state.user is None:
    view = "signin"
elif view in ("scene", "debrief") and (st.session_state.session is None
                                      or get_scene(st.session_state.session.scene_id) is None):
    view = st.session_state.view = "home"
    st.session_state.session = None
{"signin": signin_view, "home": home, "scene": scene_view, "debrief": debrief_view, "journey": journey_view}[view]()
