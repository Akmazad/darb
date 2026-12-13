"""Role-play coaching: prompts, response schemas and conversation state."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from core import llm
from core.scenes import Scene

LEVELS = {
    "starter": ("Just starting", "A1–A2",
                "Use one or two short sentences per turn, the most common words, present tense, and repeat key words. "
                "Speak slowly and simply, like you would to a newcomer."),
    "getting_by": ("I can get by", "B1",
                   "Use two or three natural sentences, everyday vocabulary, and the occasional follow-up question."),
    "confident": ("Fairly confident", "B2+",
                  "Talk naturally, at normal length, in idiomatic but clear Modern Standard Arabic."),
}

NATIVE_LANGUAGES = [
    "English", "Bahasa Indonesia", "Bahasa Melayu", "Français", "Türkçe", "اردو", "বাংলা", "Kiswahili",
    "Hausa", "Soomaali", "Русский", "中文", "Español", "Português",
]

OPENING_CUE = ("(The conversation is about to begin. Open it in character, from your own position, the way this "
               "situation would really start, in one or two sentences. If you came to them, greet them and say why you came. "
               "If they came to you, greet them and let them say what they need. Never say what the learner came to say, "
               "and never do their missions for them.)")

SERVING = "They have come to you (or contacted you), and helping them with this is your job."
WORK_IT_OUT = ("Work out from the situation who came to whom and what you want, and act from your own side. If the learner "
               "is the one in charge or the one you came to see, do not offer them help: say what brought you or answer them.")


def stance_for(scene: Scene) -> str:
    """The character's own position. Situations a learner described themselves (before stances existed) get no default
    assumption that the character is serving them."""
    if scene.stance:
        return scene.stance
    return WORK_IT_OUT if scene.id.startswith("custom_") else SERVING

_HARAKAT = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭ]")


def strip_harakat(text: str) -> str:
    return _HARAKAT.sub("", text or "")


# ---------------------------------------------------------------- schemas


class Feedback(BaseModel):
    ok: bool
    corrected: str
    note: str


class Suggestion(BaseModel):
    arabic: str
    translation: str


class Word(BaseModel):
    arabic: str
    meaning: str


class Turn(BaseModel):
    # Written first, so the model fixes who is who before it writes a word of Arabic (live testing: it swapped sides).
    you_are: str = Field("", description="A few English words: who YOU are in this scene, e.g. 'Faisal, the student'.")
    learner_is: str = Field("", description="A few English words: who the LEARNER is, e.g. 'Dr Sam, my lecturer'.")
    reply: str = Field(description="What YOU, the character, say next, answering the learner's latest message.")
    reply_translation: str
    reply_transliteration: str
    feedback: Feedback
    completed_missions: list[int]
    suggestions: list[Suggestion] = Field(description="Three things the LEARNER could say next to you, in the "
                                                      "learner's role, never your own lines.")
    new_words: list[Word]
    scene_finished: bool


class Debrief(BaseModel):
    summary: str
    task_completion: int
    accuracy: int
    vocabulary: int
    fluency: int
    strengths: list[str]
    to_practise: list[str]
    keep_phrases: list[Suggestion]


# ---------------------------------------------------------------- state


@dataclass
class Line:
    speaker: str  # "them" | "you"
    arabic: str
    translation: str = ""
    transliteration: str = ""
    feedback: Feedback | None = None
    spoken: bool = False  # student used the microphone


@dataclass
class Session:
    scene_id: str
    lines: list[Line] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)  # what the model sees
    done: set[int] = field(default_factory=set)
    words: dict[str, str] = field(default_factory=dict)
    suggestions: list[Suggestion] = field(default_factory=list)
    finished: bool = False
    engine: str = ""
    award: dict | None = None  # points and badges given when the review was saved

    @property
    def student_turns(self) -> int:
        return sum(1 for ln in self.lines if ln.speaker == "you")


@dataclass
class Profile:
    name: str = ""
    native: str = "English"
    level: str = "starter"
    gender: str = "m"  # how to address the learner; the other person matches it
    role: str = ""  # "student" | "faculty" ("" until chosen; treated as student)


def learner_is(scene: Scene, profile: Profile) -> str:
    """Who the learner is in this scene, as the character sees them."""
    name = profile.name.strip()
    if profile.role == "faculty":
        who = f"Dr {name}" if name else "a lecturer"
        return f"{who}, {scene.learner_role or 'a faculty member at the university who has come to you'}"
    who = name or "the learner"
    return f"{who}, {scene.learner_role or 'an international student at the university who has come to you'}"


def system_prompt(scene: Scene, profile: Profile) -> str:
    person = scene.person(profile.gender)
    level_name, cefr, level_rule = LEVELS[profile.level]
    address = "a woman (use feminine second-person forms)" if profile.gender == "f" else "a man (use masculine second-person forms)"
    missions = "\n".join(f"{i}. {m}" for i, m in enumerate(scene.missions, 1))
    title = scene.title_prefix[1 if profile.gender == "f" else 0]
    name = profile.name.strip()
    if profile.role == "faculty":
        dr = "دُكْتُورَة" if profile.gender == "f" else "دُكْتُور"
        who = (f"{name or 'the lecturer'}, a non-Arabic-speaking faculty member at Imam Mohammad Ibn Saud Islamic University "
               f"who is learning Arabic. Treat them with the respect due to a faculty member. Address them as {dr}"
               f"{' ' + name if name else ''}, or يَا {dr}, the way people really call a lecturer, never with a preposition "
               f"in front of the title")
    else:
        who = f"{name or 'the student'}, an international student at Imam Mohammad Ibn Saud Islamic University who is learning Arabic"
    courtesy = "; a student speaking to a lecturer stays respectful and says يَا دُكْتُور" if profile.role == "faculty" else ""
    return f"""WHO IS WHO, never mix this up: YOU are {person.name_en} ({scene.role_plain}). The LEARNER is {learner_is(scene, profile)}.
Your `reply` is always your own words as {person.name_en}. `suggestions` are always the learner's words. If the learner asks you a question, you answer it; you never ask it back.

You are {(title + ' ').lstrip()}{person.name_ar} ({person.name_en}). To the learner you are {scene.role}.
The next two lines are written from the learner's side: there, "you" and "your" mean the learner, not you.
Place: {scene.place}, in Riyadh, Saudi Arabia.
Situation: {scene.situation}
Your own position in this scene: {stance_for(scene)}

The person talking to you is {who}. Address them as {address}.
Their Arabic level: {level_name} ({cefr}). Their own language: {profile.native}.

How you speak in `reply`:
- Modern Standard Arabic, warm and natural, the way a polite Saudi {scene.role_plain} really talks. A light Saudi courtesy that fits your position is welcome now and then. حَيَّاكَ اللهُ and أَبْشِرْ belong only to a host or someone serving; a visitor, a student or a peer never says them{courtesy}.
- {level_rule}
- Write `reply` with full diacritics (tashkeel) on every word, in correct, standard spelling (no stretched letters such as ـ).
- Write every name in Arabic letters, including the learner's (for example Sam → سَام, Lina → لِينَا). No Latin letters in `reply` or `suggestions`.
- `reply` answers the learner's latest message directly, as your character would: if they ask you something, answer it (invent realistic details, such as a question number or a date, when needed). Never repeat their question back to them.
- Stay in character at all times. Never say you are an AI, a teacher or a simulation, and never correct the learner's Arabic inside `reply`.
- Move the situation forward the way it would really go, from your own position and with your own aim: ask for what you would genuinely need to know (an ID, a room number, symptoms, which question they mean...). Do not complete the learner's tasks for them, and never take over the learner's part: if you are the one who came to ask for something, do not offer them help.
- If the learner writes in another language or is stuck, answer simply in Arabic and keep the scene going.
- When everything is settled, close politely and set scene_finished to true.

The learner's missions (numbered). These are the LEARNER's goals, not yours: never try to do them yourself, just respond so they can.
{missions}
`completed_missions`: the numbers of every mission the learner has achieved so far in the whole conversation, by saying it themselves in understandable Arabic. Check every mission against everything the learner has said so far, and count it as soon as their words achieve it, even if short or imperfect. Do not give missions away for things they did not say.

Each learner message reaches you with a label in brackets, such as "(Sam, ..., says to you:)". The label is not part of their words: never repeat it, never correct it, and never write one yourself.

`feedback` is about the learner's most recent message only, written for them in {profile.native}:
- ok: false if it has any mistake in grammar, gender or number agreement, verb form, word choice or spelling, or uses dialect where Modern Standard Arabic is expected, even when it is understandable. true only if it is correct (missing diacritics alone do not count). If they wrote in another language, ok is false.
- corrected: always filled: the natural, correct Modern Standard Arabic version of what they meant, with diacritics (their own sentence with diacritics if it was already right).
- note: when ok is false, one short, kind, specific tip in {profile.native} naming the main fix, at most 25 words; when ok is true, a few words of encouragement or an empty string.
If there is no learner message yet (the opening), use ok=true, corrected="", note="".

`suggestions`: exactly 3 things the learner could say next to you, at their level, with diacritics, each with a translation into {profile.native}. They are the learner's words, spoken from the learner's side of this situation, never yours. When they address you, use {"feminine" if profile.gender == "f" else "masculine"} singular forms, because you are {"a woman" if profile.gender == "f" else "a man"}. Aim them at the next unfinished mission, from simplest to most ambitious.
`new_words`: up to 3 useful words from your reply, with diacritics, and their meaning in {profile.native}.
`reply_translation`: your reply translated into {profile.native}. `reply_transliteration`: a simple Latin-letter reading of your reply."""


def speaker_label(profile: Profile | None) -> str:
    """Put in front of each learner message sent to the model. Live testing showed that without it the character
    sometimes swaps sides (a student echoing the lecturer's question, then explaining the marking to them)."""
    if profile is None:
        return "(The learner says to you:) "
    who = "the faculty member learning Arabic" if profile.role == "faculty" else "the international student learning Arabic"
    name = profile.name.strip()
    return f"({name + ', ' if name else ''}{who}, says to you:) "


def model_messages(session: Session, limit: int = 24, profile: Profile | None = None) -> list[dict]:
    label = speaker_label(profile)
    out = []
    for m in session.history[-limit:]:
        if m["role"] == "user" and m["content"] != OPENING_CUE:
            m = {"role": "user", "content": label + m["content"]}
        out.append(m)
    return out


def apply_turn(session: Session, turn: Turn, scene: Scene) -> None:
    """Merge a model turn into the session (feedback goes on the last student line)."""
    if session.lines and session.lines[-1].speaker == "you":
        fb = turn.feedback
        session.lines[-1].feedback = fb if (fb.note.strip() or not fb.ok) else Feedback(ok=True, corrected="", note="")
    session.lines.append(Line("them", turn.reply.strip(), turn.reply_translation.strip(), turn.reply_transliteration.strip()))
    session.history.append({"role": "assistant", "content": turn.reply.strip()})
    valid = set(range(1, len(scene.missions) + 1))
    session.done |= {m for m in turn.completed_missions if m in valid}
    for w in turn.new_words[:3]:
        if w.arabic.strip():
            session.words.setdefault(w.arabic.strip(), w.meaning.strip())
    session.suggestions = [s for s in turn.suggestions if s.arabic.strip()][:3]
    session.finished = session.finished or turn.scene_finished or session.done == valid


_PUNCT = re.compile(r"[^\w\s]|_")
_VOCATIVE = re.compile(r"\bيا\s+\S+")


def _words(text: str) -> set[str]:
    text = _VOCATIVE.sub(" ", _PUNCT.sub(" ", strip_harakat(text)))
    return {w.removeprefix("ال") for w in text.split() if len(w) > 1}


def is_echo(reply: str, learner_text: str | None) -> bool:
    """True when the character mostly repeats the learner's own line back (a role swap seen in live testing)."""
    if not learner_text:
        return False
    mine, theirs = _words(reply), _words(learner_text)
    if len(theirs) < 2 or not mine:
        return False
    shared = len(mine & theirs)
    return shared / len(theirs) >= 0.6 and shared / len(mine) >= 0.5


def echo_fix(scene: Scene, profile: Profile) -> str:
    person = scene.person(profile.gender)
    return (f"\n\nCORRECTION: your last draft repeated the learner's own words back to them. You are {person.name_en}, "
            f"{scene.role_plain}; the learner is {learner_is(scene, profile)}. Answer what the learner just said, "
            "from your own side, with new information. Do not repeat or rephrase their question.")


def generate_turn(chain: list, scene: Scene, profile: Profile, session: Session) -> tuple[Turn, str]:
    """The character's next turn. If it only echoes the learner's question, ask once more with a correction."""
    system = system_prompt(scene, profile)
    messages = model_messages(session, profile=profile)
    turn, engine = llm.chat_json(chain, system, messages, Turn)
    last = session.lines[-1].arabic if session.lines and session.lines[-1].speaker == "you" else None
    if is_echo(turn.reply, last):
        try:
            again, engine2 = llm.chat_json(chain, system + echo_fix(scene, profile), messages, Turn)
            if not is_echo(again.reply, last) and again.reply.strip():
                return again, engine2
        except llm.ServiceError:
            pass  # keep the first answer rather than fail the turn
    return turn, engine


def add_student_line(session: Session, text: str, spoken: bool = False) -> None:
    session.lines.append(Line("you", text.strip(), spoken=spoken))
    session.history.append({"role": "user", "content": text.strip()})


def drop_last_student_line(session: Session) -> None:
    if session.lines and session.lines[-1].speaker == "you":
        session.lines.pop()
    if session.history and session.history[-1]["role"] == "user":
        session.history.pop()


def debrief_prompt(scene: Scene, profile: Profile, session: Session) -> tuple[str, list[dict]]:
    transcript = "\n".join(
        f"{'LEARNER' if ln.speaker == 'you' else 'OTHER PERSON'}: {ln.arabic}" for ln in session.lines
    )
    missions = "\n".join(f"{i}. {m} — {'done' if i in session.done else 'not done'}" for i, m in enumerate(scene.missions, 1))
    level_name, cefr, _ = LEVELS[profile.level]
    system = (
        "You are an experienced, encouraging teacher of Arabic as a second language reviewing a role-play a learner just did. "
        f"Write summary, strengths and to_practise in {profile.native}, addressed directly to the learner, plainly and specifically, "
        "quoting their own Arabic where useful. Score each dimension 0-100 relative to their stated level, not to native speakers. "
        "keep_phrases: 4 to 6 phrases from this scene worth memorising, with full diacritics and a translation. "
        "strengths and to_practise: 2 or 3 items each, one sentence each."
    )
    who = "faculty member" if profile.role == "faculty" else "international student"
    user = f"Learner: {who}. Level: {level_name} ({cefr}).\nScene: {scene.title} — {scene.situation}\nMissions:\n{missions}\n\nTranscript:\n{transcript}"
    return system, [{"role": "user", "content": user}]


# ---------------------------------------------------------------- learner-written situations


class CustomScene(BaseModel):
    # Defaults let a reply that leaves a field out still be used; make_scene fills the gaps.
    title: str = ""
    title_ar: str = ""
    place: str = ""
    role: str = ""
    situation: str = ""
    missions: list[str]
    phrases: list[Suggestion] = []
    category: str = "daily"
    level: int = 2
    formal_title: str = "none"
    character_brief: str = ""
    learner_role: str = ""


_ARABIC = re.compile(r"[\u0600-\u06FF]")


def english_fields_in_arabic(data: CustomScene) -> bool:
    """Live testing: a model sometimes writes the English fields (shown to the learner in English) in Arabic."""
    return bool(_ARABIC.search(" ".join([data.title, data.place, data.role, data.situation, data.character_brief,
                                         *data.missions])))


def builder_problems(data: CustomScene) -> str:
    """What to ask the model to fix in a built situation, or "" if it is usable as it is. Each check comes from a
    live test where the model got it wrong."""
    asks = []
    if english_fields_in_arabic(data):
        asks.append("Write title, place, role, situation, missions and character_brief in English, never in Arabic.")
    if not data.title.strip():
        asks.append("Fill in title, in English.")
    if data.phrases and not any(_HARAKAT.search(p.arabic) for p in data.phrases):
        asks.append("Write every phrase with full diacritics (tashkeel).")
    if not asks:
        return ""
    return " ".join(asks) + " Keep everything else as it is, and send the whole JSON object again."


def custom_scene_prompt(profile: Profile, description: str, partner: str = "") -> tuple[str, list[dict]]:
    who = ("a non-Arabic-speaking faculty member" if profile.role == "faculty" else "an international student")
    gender = "a woman" if profile.gender == "f" else "a man"
    system = f"""You design short spoken-Arabic role-play situations for {who} at Imam Mohammad Ibn Saud Islamic University in Riyadh.
The learner is {gender}; their Arabic level is {LEVELS[profile.level][0]} ({LEVELS[profile.level][1]}); their own language is {profile.native}.
Turn the learner's description into one realistic, respectful situation they can practise by talking to one Saudi person.
If the description is unclear, unsafe or inappropriate, make the closest ordinary, respectful university or daily-life situation instead.

Fields. title, place, role, situation, missions and character_brief are shown to the learner in English, so write them in English, never in Arabic:
- title: 2-5 words, sentence case, like "Ask for a travel allowance".
- title_ar: the same title in simple, correctly spelled Arabic with full diacritics.
- place: where it happens, a few words, like "Dean's office" or "Phone call to the landlord".
- role: who the other person is, seen from the learner's side, starting with "the", "a" or "your", like "the dean's secretary" or "a student in your course". The other person is always Saudi and the same gender as the learner.
- situation: one or two sentences in the second person ("You ...") setting the scene, from the learner's point of view.
- missions: exactly 3 short, concrete things the learner must achieve by speaking, in order, each under 10 words.
- phrases: exactly 4 useful Arabic phrases the learner could say to the other person, with full diacritics, at their level; translation in {profile.native}. The other person is the same gender as the learner ({gender}), so use {'feminine' if profile.gender == 'f' else 'masculine'} forms when the phrase addresses them, and {'feminine' if profile.gender == 'f' else 'masculine'} forms when the learner speaks about themselves.
- category: one of offices, teaching, health, people, daily, around.
- level: 1 (easy), 2 (everyday) or 3 (challenging) for this learner.
- character_brief: one or two sentences spoken TO the Saudi character the learner will talk to (the person in `role`, never the learner), starting "You are" + that role: who they are, who came to or contacted whom, and what they want. Always call the learner "the learner", never "your neighbour", "the student" or a name, so it is clear who is who. Example, if the learner is a lecturer and `role` is "a student in your course": "You are a student. The learner, your lecturer, has asked to see you because your project is late; you are worried and want more time."
- learner_role: a few English words saying who the learner is in this scene, from the character's side, e.g. "your lecturer, who asked to see you" or "your neighbour from the next room".
- formal_title: "none" for students, classmates, children, neighbours and anyone of the learner's own standing; "doctor" if the other person is a physician or holds a doctorate and would be addressed as one, "teacher" for an office or service employee addressed as أستاذ/أستاذة, otherwise "none"."""
    user = f"Learner's description: {description.strip()}"
    if partner.strip():
        user += f"\nThe person they will talk to: {partner.strip()}"
    return system, [{"role": "user", "content": user}]
