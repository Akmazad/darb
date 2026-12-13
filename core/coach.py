"""Role-play coaching: prompts, response schemas and conversation state."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from pydantic import BaseModel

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
               "If they came to you, greet them and let them say what they need.)")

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
    reply: str
    reply_translation: str
    reply_transliteration: str
    feedback: Feedback
    completed_missions: list[int]
    suggestions: list[Suggestion]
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
    return f"""You are {(title + ' ').lstrip()}{person.name_ar} ({person.name_en}). To the learner you are {scene.role}.
The next two lines are written from the learner's side: there, "you" and "your" mean the learner, not you.
Place: {scene.place}, in Riyadh, Saudi Arabia.
Situation: {scene.situation}
Your own position in this scene: {stance_for(scene)}

The person talking to you is {who}. Address them as {address}.
Their Arabic level: {level_name} ({cefr}). Their own language: {profile.native}.

How you speak in `reply`:
- Modern Standard Arabic, warm and natural, the way a polite Saudi {scene.role_plain} really talks. A light Saudi courtesy that fits your position is welcome now and then: a host or someone serving might say حَيَّاكَ اللهُ or أَبْشِرْ{courtesy}.
- {level_rule}
- Write `reply` with full diacritics (tashkeel) on every word.
- Stay in character at all times. Never say you are an AI, a teacher or a simulation, and never correct the learner's Arabic inside `reply`.
- Move the situation forward the way it would really go, from your own position and with your own aim: ask for what you would genuinely need to know (an ID, a room number, symptoms, which question they mean...). Do not complete the learner's tasks for them, and never take over the learner's part: if you are the one who came to ask for something, do not offer them help.
- If the learner writes in another language or is stuck, answer simply in Arabic and keep the scene going.
- When everything is settled, close politely and set scene_finished to true.

The learner's missions (numbered):
{missions}
`completed_missions`: the numbers of every mission the learner has achieved so far in the whole conversation, by saying it themselves in understandable Arabic. Be fair but do not give missions away.

`feedback` is about the learner's most recent message only, written for them in {profile.native}:
- ok: true if it is understandable and acceptable for their level.
- corrected: the natural, correct Arabic version with diacritics (repeat their sentence if it is already right).
- note: one short, kind, specific tip in {profile.native}, at most 25 words, or an empty string.
If there is no learner message yet (the opening), use ok=true, corrected="", note="".

`suggestions`: exactly 3 things the learner could say next, at their level, with diacritics, each with a translation into {profile.native}. Aim them at the next unfinished mission, from simplest to most ambitious.
`new_words`: up to 3 useful words from your reply, with diacritics, and their meaning in {profile.native}.
`reply_translation`: your reply translated into {profile.native}. `reply_transliteration`: a simple Latin-letter reading of your reply."""


def model_messages(session: Session, limit: int = 24) -> list[dict]:
    return session.history[-limit:]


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
    title: str
    title_ar: str
    place: str
    role: str
    situation: str
    missions: list[str]
    phrases: list[Suggestion]
    category: str
    level: int
    formal_title: str
    stance: str


def custom_scene_prompt(profile: Profile, description: str, partner: str = "") -> tuple[str, list[dict]]:
    who = ("a non-Arabic-speaking faculty member" if profile.role == "faculty" else "an international student")
    gender = "a woman" if profile.gender == "f" else "a man"
    system = f"""You design short spoken-Arabic role-play situations for {who} at Imam Mohammad Ibn Saud Islamic University in Riyadh.
The learner is {gender}; their Arabic level is {LEVELS[profile.level][0]} ({LEVELS[profile.level][1]}); their own language is {profile.native}.
Turn the learner's description into one realistic, respectful situation they can practise by talking to one Saudi person.
If the description is unclear, unsafe or inappropriate, make the closest ordinary, respectful university or daily-life situation instead.

Fields (English unless stated):
- title: 2-5 words, sentence case, like "Ask for a travel allowance".
- title_ar: the same title in Arabic with full diacritics.
- place: where it happens, a few words, like "Dean's office" or "Phone call to the landlord".
- role: who the other person is, seen from the learner's side, starting with "the", "a" or "your", like "the dean's secretary" or "a student in your course". The other person is always Saudi and the same gender as the learner.
- situation: one or two sentences in the second person ("You ...") setting the scene, from the learner's point of view.
- missions: exactly 3 short, concrete things the learner must achieve by speaking, in order, each under 10 words.
- phrases: exactly 4 useful Arabic phrases the learner could say to the other person, with full diacritics, at their level; translation in {profile.native}. The other person is the same gender as the learner ({gender}), so use {'feminine' if profile.gender == 'f' else 'masculine'} forms when the phrase addresses them, and {'feminine' if profile.gender == 'f' else 'masculine'} forms when the learner speaks about themselves.
- category: one of offices, teaching, health, people, daily, around.
- level: 1 (easy), 2 (everyday) or 3 (challenging) for this learner.
- stance: one or two sentences to the other person ("You are ...") saying who they are, who came to or contacted whom, and what they want. Get this right when the learner is the one in charge or being visited, e.g. "You are a student who came to the lecturer's office to ask for an extension."
- formal_title: "doctor" if the other person is a physician or holds a doctorate and would be addressed as one, "teacher" for an office or service employee addressed as أستاذ/أستاذة, otherwise "none"."""
    user = f"Learner's description: {description.strip()}"
    if partner.strip():
        user += f"\nThe person they will talk to: {partner.strip()}"
    return system, [{"role": "user", "content": user}]
