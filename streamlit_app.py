"""Darb — practise the Arabic you need on campus, one real situation at a time."""

from __future__ import annotations

import json
from html import escape
from pathlib import Path

import streamlit as st

st.set_page_config(page_title="Darb · درب", page_icon=":material/signpost:", layout="wide")

from core import coach, llm  # noqa: E402
from core.scenes import BY_ID, CATEGORIES, phrase, scenes_for  # noqa: E402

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
}

for k, v in {
    "view": "home", "profile": coach.Profile(), "session": None, "debrief": None, "error": None,
    "groq_key": "", "gemini_key": "", "audio": None, "last_autoplay": None, "needs_opening": False,
    "progress": {},
}.items():
    st.session_state.setdefault(k, v)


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


def make_audio(session: coach.Session, scene) -> None:
    idx = len(session.lines) - 1
    voice = scene.person(st.session_state.profile.gender).voice
    try:
        wav = llm.speak(chain(), session.lines[idx].arabic, voice)
    except llm.ServiceError:
        wav = None
    st.session_state.audio = {"idx": idx, "wav": wav}


def take_turn(student_text: str | None, spoken: bool = False) -> None:
    session: coach.Session = st.session_state.session
    scene = BY_ID[session.scene_id]
    profile: coach.Profile = st.session_state.profile
    if student_text is None:
        session.history.append({"role": "user", "content": coach.OPENING_CUE})
    else:
        coach.add_student_line(session, student_text, spoken)
    try:
        turn, engine = llm.chat_json(chain(), coach.system_prompt(scene, profile), coach.model_messages(session), coach.Turn)
    except llm.ServiceError as exc:
        if student_text is None:
            session.history.pop()
        else:
            coach.drop_last_student_line(session)
        code = str(exc) if str(exc) in ERRORS else "bad_response"
        st.session_state.error = {"code": code, "text": student_text}
        return
    coach.apply_turn(session, turn, scene)
    session.engine = engine
    st.session_state.error = None
    make_audio(session, scene)


# ---------------------------------------------------------------- shared pieces


def choose_role(role: str) -> None:
    st.session_state.profile.role = role
    st.session_state.view = "home"
    st.session_state.pop("cat", None)
    st.session_state.pop("q", None)


def top_bar() -> None:
    role = st.session_state.profile.role
    left, mid, right = st.columns([3, 1.1, 1], vertical_alignment="bottom")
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
        if err.get("text") and err["code"] not in ("no_key", "bad_key"):
            if st.button("Send again", key="retry", icon=":material/refresh:"):
                st.session_state.error = None
                with st.spinner("Sending…"):
                    take_turn(err["text"])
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


def scene_card(sc, profile: coach.Profile) -> None:
    person = sc.person(profile.gender)
    title = sc.title_prefix[1 if profile.gender == "f" else 0]
    missions = "".join(f"<li>{escape(m)}</li>" for m in sc.missions)
    cat_name = CATEGORIES[sc.category][0]
    dots = "".join(f'<i class="{"on" if i <= sc.level else ""}"></i>' for i in (1, 2, 3))
    best = st.session_state.progress.get(sc.id)
    badge = f'<span class="d-badge">Practised · {best}</span>' if best is not None else ""
    with st.container(key=f"card_{sc.id}"):
        html(f"""<div class="d-card">
            <div class="d-card-meta"><span>{escape(cat_name)}</span><span class="d-level" title="{LEVEL_TAGS[sc.level]}">{dots}
            {LEVEL_TAGS[sc.level]}</span></div>
            <div class="ar title-ar">{sc.title_ar}</div>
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

    if not chain():
        st.info("This copy of Darb has no model key yet. Paste a free Groq key under **Model & keys** (top right) "
                "and you're ready. It takes about a minute at console.groq.com/keys.", icon=":material/key:")

    scenes = scenes_for(profile.role)
    st.space("medium")
    done = sum(1 for sc in scenes if sc.id in st.session_state.progress)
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


def browser_voice(text: str) -> None:
    payload = escape(json.dumps(text), quote=True)
    st.html(
        f"""<button onclick='(function(){{var u=new SpeechSynthesisUtterance({payload});u.lang="ar-SA";u.rate=0.85;
        speechSynthesis.cancel();speechSynthesis.speak(u);}})()'
        style="font:inherit;font-size:.85rem;border:1px solid #D9CFBC;background:#FBF8F2;border-radius:999px;padding:.25rem .9rem;cursor:pointer">
        ▶ Listen</button>""",
        unsafe_allow_javascript=True,
    )


def scene_view() -> None:
    session: coach.Session = st.session_state.session
    scene = BY_ID[session.scene_id]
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
             <div class="sub">{escape(scene.situation)}</div></div><div class="ar">{scene.title_ar}</div></div>""")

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
                browser_voice(session.lines[-1].arabic)
        show_error()

        picked = None
        if session.suggestions and not session.finished:
            labels = {s.arabic: s.translation for s in session.suggestions}
            with st.expander("Not sure what to say?", icon=":material/lightbulb:", expanded=profile.level == "starter"):
                picked = st.pills("Tap one to say it", list(labels), key=f"sugg_{len(session.lines)}",
                                  format_func=lambda a: a if harakat else coach.strip_harakat(a))
                for a, t in labels.items():
                    st.caption(f"{coach.strip_harakat(a)} — {t}")

        value = st.chat_input("Speak with the mic, or type in Arabic (English is fine if you're stuck)", key="composer", accept_audio=True,
                              max_chars=400, disabled=not chain())

    text, spoken = None, False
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
                    st.session_state.error = {"code": str(exc) if str(exc) in ERRORS else "stt_failed", "text": None}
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
<h1>{escape(scene.title)} <span class="ar" style="font-size:1.3rem">{scene.title_ar}</span></h1>
<p>Phrasebook for {escape(profile.name or "you")} · from your Darb session</p><table>{rows}</table></body></html>"""


def debrief_view() -> None:
    session: coach.Session = st.session_state.session
    scene = BY_ID[session.scene_id]
    profile: coach.Profile = st.session_state.profile
    top_bar()
    if st.session_state.debrief is None:
        system, msgs = coach.debrief_prompt(scene, profile, session)
        with st.spinner("Putting your review together…"):
            try:
                st.session_state.debrief, _ = llm.chat_json(chain(), system, msgs, coach.Debrief)
            except llm.ServiceError as exc:
                st.warning(ERRORS.get(str(exc), ERRORS["bad_response"]), icon=":material/info:")
                with st.container(horizontal=True):
                    st.button("Try again", icon=":material/refresh:", key="retry_debrief")
                    st.button("Back to the conversation", key="back_conv", on_click=lambda: st.session_state.update(view="scene"))
                return
    rep: coach.Debrief = st.session_state.debrief
    overall = round(sum(max(0, min(100, int(v))) for v in (rep.task_completion, rep.accuracy, rep.vocabulary, rep.fluency)) / 4)
    st.session_state.progress[scene.id] = max(overall, st.session_state.progress.get(scene.id, 0))
    html(f"""<div class="d-scene-head"><div><h2>How it went</h2>
             <div class="sub">{escape(scene.title)} · {len(session.done)} of {len(scene.missions)} missions ·
             {session.student_turns} things said</div></div><div class="ar">{scene.title_ar}</div></div>""")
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


# ---------------------------------------------------------------- router

view = st.session_state.view
if view != "home" and st.session_state.session is None:
    view = st.session_state.view = "home"
{"home": home, "scene": scene_view, "debrief": debrief_view}[view]()
