"""Role-play coaching: prompts, response schemas and conversation state."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Literal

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
    # Written first: live testing passed "أَلْفُظْ هَذَا الهَاتِفَ" ("I pronounce this phone") as correct when the learner
    # meant "give me the phone". Spelling out the literal meaning makes the model notice.
    literal: str = Field("", description="What the learner's latest message literally says, word for word, in English.")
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
    feedback: Feedback
    reply: str = Field(description="What YOU, the character, say next, answering the learner's latest message.")
    reply_translation: str
    reply_transliteration: str
    completed_missions: list[int]
    new_words: list[Word]
    scene_finished: bool


class NextLines(BaseModel):
    # Written in a separate request that plays no one, from the learner's side only. Live testing: when the character
    # wrote them alongside its own reply, it kept suggesting its own side's lines (a student's complaints offered to the
    # lecturer who should answer them).
    learner_is: str = Field("", description="A few English words: who will say these lines, e.g. 'Dr Sam, the lecturer'.")
    suggestions: list[Suggestion] = Field(description="Exactly 3 things the learner could say next, in the learner's role.")


class RoleItem(BaseModel):
    n: int
    whose: Literal["learner", "other"]


class RoleCheck(BaseModel):
    # Who is who, first, then each item. Classifying is an easier job than writing, so this catches what writing missed.
    learner_is: str = Field("", description="A few English words: who the learner is in this situation.")
    other_is: str = Field("", description="A few English words: who the other person is.")
    items: list[RoleItem]


class LearnerSide(BaseModel):
    missions: list[str]
    phrases: list[Suggestion]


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
Your `reply` is always your own words as {person.name_en}. If the learner asks you a question, you answer it; you never ask it back.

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
- Write every name in Arabic letters, including the learner's (for example Sam → سَام, Lina → لِينَا). No Latin letters in `reply`.
- `reply` answers the learner's latest message directly, as your character would: if they ask you something, answer it (invent realistic details, such as a question number or a date, when needed). Never repeat their question back to them.
- Stay in character at all times. Never say you are an AI, a teacher or a simulation, and never correct the learner's Arabic inside `reply`.
- Move the situation forward the way it would really go, from your own position and with your own aim: ask for what you would genuinely need to know (an ID, a room number, symptoms, which question they mean...). Do not complete the learner's tasks for them, and never take over the learner's part: if you are the one who came to ask for something, do not offer them help.
- Everything the learner's role does is theirs alone: their decisions, requests, rules, warnings and next steps. Never announce, decide or do them yourself (if the learner is in charge, you do not decide what happens, take or return things on their behalf, or offer them help); react to them from your own side.
- If the learner's words don't make sense here (a wrong word, such as "pronounce" for "give"), react as a real person would: look puzzled or check what they mean ("Sorry, do you mean ...?"). Never act out the literal nonsense, and never spell words out.
- If the learner writes in another language or is stuck, answer simply in Arabic and keep the scene going.
- When everything is settled, close politely and set scene_finished to true.

The learner's missions (numbered). These are the LEARNER's goals, not yours: never try to do them yourself, just respond so they can.
{missions}
`completed_missions`: the numbers of every mission the learner has achieved so far in the whole conversation, by saying it themselves in understandable Arabic. Check every mission against everything the learner has said so far, and count it as soon as their own words clearly do exactly what it says, even if short or imperfect. Do not give missions away for things they did not say, for things you said, or for things that merely follow from the conversation: one message usually achieves one mission, rarely more.

Each learner message reaches you with a label in brackets, such as "(Sam, ..., says to you:)". The label is not part of their words: never repeat it, never correct it, and never write one yourself.

`feedback` is about the learner's most recent message only, written for them in {profile.native}:
- literal: first, what their message literally says in English, word for word, using each word's real dictionary meaning (not what you guess they meant).
- Then ask: would someone in the learner's position really say that literal sentence here? If not, a word is wrong (for example أَلْفُظُ means "I pronounce", so "أَلْفُظْ هَذَا الهَاتِفَ" said to a student holding a phone is a wrong word for أَعْطِنِي "give me"). That is a word-choice mistake: ok is false, corrected uses the word they meant, and note names both words. Your `reply` then reacts to what they actually said (puzzled, or checking what they mean), not to what they meant.
- ok: false if it has any mistake in grammar, gender or number agreement, verb form, word choice or spelling, or uses dialect where Modern Standard Arabic is expected, even when it is understandable. true only if it is correct (missing diacritics alone do not count). If they wrote in another language, ok is false.
- Only real mistakes count. Correct Modern Standard Arabic is ok even if you would word it differently (عِنْدِي and لَدَيَّ are both correct, and so are common everyday words such as صُدَاعٌ). Never invent a mistake.
- corrected: always filled: the natural, correct Modern Standard Arabic version of what they meant, with diacritics (their own sentence with diacritics if it was already right). Keep every word they got right exactly as it is, spelled correctly; change only what was wrong.
- note: when ok is false, one short, kind, specific tip in {profile.native} naming the main fix, at most 25 words; when ok is true, a few words of encouragement or an empty string.
If there is no learner message yet (the opening), use ok=true, corrected="", note="".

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
    session.suggestions = []  # written separately, from the learner's side: see suggest()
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
    turn, engine = llm.chat_json(chain, system, messages, Turn, effort=TURN_EFFORT)
    last = session.lines[-1].arabic if session.lines and session.lines[-1].speaker == "you" else None
    if is_echo(turn.reply, last):
        try:
            again, engine2 = llm.chat_json(chain, system + echo_fix(scene, profile), messages, Turn, effort=TURN_EFFORT)
            if not is_echo(again.reply, last) and again.reply.strip():
                return again, engine2
        except llm.ServiceError:
            pass  # keep the first answer rather than fail the turn
    return turn, engine


# Live testing at "low": the character drifted into the learner's role over a few turns (a student announcing he would
# log the incident). Medium keeps track of who is who.
TURN_EFFORT = "medium"
SUGGEST_EFFORT = "medium"  # at "low" the lines were on the right side but in poor Arabic (اِسْتَسْلِمِ for "hand over")

# How long a suggested line should be: something the learner can actually say at their level.
SAY_LENGTH = {
    "starter": "one very short sentence, 2 to 6 words, the most common words",
    "getting_by": "one short, simple sentence, at most 12 words",
    "confident": "one or two natural sentences, at most 25 words",
}


def learner_self(profile: Profile) -> str:
    """The learner, described from their own side."""
    name = profile.name.strip()
    if profile.role == "faculty":
        return f"{'Dr ' + name if name else 'A lecturer'}, a non-Arabic-speaking faculty member at the university"
    return f"{name or 'An international student'}{', an international student' if name else ''} at the university"


def suggest_prompt(scene: Scene, profile: Profile, session: Session, rejected: list[str] | None = None) -> tuple[str, list[dict]]:
    """A request that plays no one: write the learner's next line. The scene text is already written to the learner
    ("A student comes to your office..."), so nothing has to be turned around, which is where role swaps came from."""
    person = scene.person(profile.gender)
    level_name, cefr, _ = LEVELS[profile.level]
    me = learner_self(profile)
    left = [f"{i}. {m}" for i, m in enumerate(scene.missions, 1) if i not in session.done] or ["(all done: close politely)"]
    form = "feminine" if profile.gender == "f" else "masculine"
    system = f"""You help a learner of Arabic during a spoken role-play. You do not play anyone. You write lines for the LEARNER only.

THE LEARNER (who will say your lines): {me}. {"She" if profile.gender == "f" else "He"} is {"a woman" if profile.gender == "f" else "a man"}.
THE OTHER PERSON: {person.name_en}, {scene.role}. {person.name_en} is the learner's conversation partner; never write {person.name_en}'s lines.
The situation, written to the learner ("you" = the learner): {scene.situation} Place: {scene.place}.
How {person.name_en} sees the learner: {scene.learner_role or 'the person they are talking to'}.

The learner's goals still to do (if one of them reads like {person.name_en}'s part rather than the learner's, skip it):
{chr(10).join(left)}

Write exactly 3 different things the LEARNER could say next, replying to {person.name_en}'s last line and moving towards the next goal, from simplest to most ambitious.
- Speak from the learner's own position in this situation. If {person.name_en} came to the learner (to ask, complain or request something), the learner is the one who listens, asks about it, explains, decides or offers a next step: never repeat or continue {person.name_en}'s request, complaint or question as if it were the learner's.
- Never address the learner, and never use the learner's own name or title: these lines are spoken TO {person.name_en}.
- Modern Standard Arabic at the learner's level, {level_name} ({cefr}): each line is {SAY_LENGTH[profile.level]}.
- Every word with full diacritics (tashkeel), correct spelling and grammar, names in Arabic letters, no Latin letters.
- Each line must make sense for the learner to say right now, given everything said so far.
- {form.capitalize()} singular forms, both when the learner speaks about themselves and when they address {person.name_en}.
- translation: into {profile.native}.
In `learner_is`, first write who will say these lines, in a few English words."""
    if rejected == ["(no diacritics)"]:
        system += "\n\nCORRECTION: your last draft had no diacritics. Write every word with full tashkeel."
    elif rejected:
        system += ("\n\nCORRECTION: these drafts were lines for the other person, not the learner. Do not use them or "
                   "anything like them:\n" + "\n".join(f"- {r}" for r in rejected))
    transcript = "\n".join(f"{('LEARNER' if ln.speaker == 'you' else person.name_en.upper())}: {ln.arabic}"
                            for ln in session.lines[-12:])
    user = f"Conversation so far:\n{transcript}\n\nWhat could the learner say next to {person.name_en}?"
    return system, [{"role": "user", "content": user}]


_DOCTOR = re.compile(r"دكتور")
_I_AM = re.compile(r"(?:انا|أنا)\s+(?:ال)?دكتور")


def wrong_side(line: str, scene: Scene, profile: Profile, session: Session) -> bool:
    """A suggestion that belongs to the other person: it calls the learner by the learner's own title, or it mostly
    repeats what the other person just said."""
    plain = strip_harakat(line)
    title = strip_harakat(scene.title_prefix[1 if profile.gender == "f" else 0])
    if profile.role == "faculty" and "دكتور" not in title and _DOCTOR.search(plain) and not _I_AM.search(plain):
        return True
    theirs = next((ln.arabic for ln in reversed(session.lines) if ln.speaker == "them"), "")
    mine, said = _words(line), _words(theirs)
    return len(mine) >= 4 and len(mine & said) / len(mine) >= 0.8  # an answer may reuse a few of the question's words


def suggest(chain: list, scene: Scene, profile: Profile, session: Session) -> list[Suggestion]:
    """Three next lines for the learner. Secondary to the turn: no long waits, and one corrected retry if the model
    still writes the other person's lines."""
    rejected: list[str] = []
    good: list[Suggestion] = []
    for _ in range(2):
        system, messages = suggest_prompt(scene, profile, session, rejected)
        out, _engine = llm.chat_json(llm.suggest_chain(chain), system, messages, NextLines, max_wait=0,
                                     effort=SUGGEST_EFFORT)
        good, bad = [], []
        for sg in out.suggestions:
            text = sg.arabic.strip()
            if not text or text in {g.arabic.strip() for g in good}:
                continue
            if wrong_side(text, scene, profile, session):
                bad.append(text)
            else:
                good.append(sg)
        if good:  # the surface check only sees titles and repeats; this one reads the meaning
            try:
                whose = whose_lines(chain, scene, profile, [_phrase_item(g.arabic, g.translation) for g in good], max_wait=0)
                bad += [g.arabic.strip() for g, w in zip(good, whose) if w == "other"]
                good = [g for g, w in zip(good, whose) if w == "learner"]
            except llm.ServiceError:
                pass  # keep what passed the surface check rather than show nothing
        if good and not all(_HARAKAT.search(g.arabic) for g in good) and rejected != ["(no diacritics)"]:
            rejected = ["(no diacritics)"]
            continue
        if len(good) >= 2 or not bad:
            break
        rejected = [r for r in rejected if r != "(no diacritics)"] + bad
    return good[:3]


# ---------------------------------------------------------------- whose line is it?


def roles_prompt(scene: Scene, profile: Profile, items: list[str]) -> tuple[str, list[dict]]:
    person = scene.person(profile.gender)
    system = f"""You check a spoken role-play for a learner of Arabic. You decide whose part each item is.
The situation, written to the learner ("you" = the learner): {scene.situation} Place: {scene.place}.
THE LEARNER: {learner_self(profile)}. How the other person sees the learner: {scene.learner_role or 'the person they are talking to'}.
THE OTHER PERSON: {person.name_en}, {scene.role}.

Each numbered item is meant to be a goal or a line for the LEARNER. For each one, decide whose part it really is here:
- "learner": something the learner would naturally do or say in their own position in this situation.
- "other": something that belongs to {person.name_en}'s side: their own request, excuse, complaint, apology, question or decision. For example, if the learner is the lecturer and the other person is a student, "Ask for an extension", "I want more time" or "Can I submit it tomorrow?" are the student's, while "Ask why it was late" or "Agree a new deadline" are the lecturer's.
Greetings, thanks and goodbyes fit either side: "learner".
Return one entry per item, with its number."""
    listing = "\n".join(f"{i}. {t}" for i, t in enumerate(items, 1))
    return system, [{"role": "user", "content": listing}]


def whose_lines(chain: list, scene: Scene, profile: Profile, items: list[str], max_wait: float = llm.MAX_WAIT) -> list[str]:
    """ "learner" or "other" for each item (anything the model leaves out counts as the learner's)."""
    if not items:
        return []
    system, messages = roles_prompt(scene, profile, items)
    out, _ = llm.chat_json(llm.check_chain(chain), system, messages, RoleCheck, max_wait=max_wait, effort="medium")
    verdict = {it.n: it.whose for it in out.items}
    return [verdict.get(i, "learner") for i in range(1, len(items) + 1)]


def _phrase_item(arabic: str, english: str) -> str:
    return f"{strip_harakat(arabic)} ({english})" if english else strip_harakat(arabic)


def repair_scene(chain: list, scene: Scene, profile: Profile) -> Scene:
    """Make sure a learner-built situation's missions and phrases are the learner's own part. Live testing: a lecturer's
    "late project" situation got the mission "Ask for a short extension" and the phrase "Can I submit it tomorrow?",
    and the suggested replies followed them onto the student's side."""
    items = [*scene.missions, *(_phrase_item(a, e) for a, e in scene.phrases)]
    whose = whose_lines(chain, scene, profile, items)
    nm = len(scene.missions)
    bad_m = [m for m, w in zip(scene.missions, whose[:nm]) if w == "other"]
    bad_p = [p for p, w in zip(scene.phrases, whose[nm:]) if w == "other"]
    if not bad_m and not bad_p:
        return replace(scene, checked=True)
    person = scene.person(profile.gender)
    form = "feminine" if profile.gender == "f" else "masculine"
    system = f"""You fix a spoken role-play for a learner of Arabic.
The situation, written to the learner: {scene.situation}
THE LEARNER: {learner_self(profile)}. THE OTHER PERSON: {person.name_en}, {scene.role}.
Some of its missions and phrases were written for the wrong person: they are {person.name_en}'s part, not the learner's.
Write the situation's missions and phrases again, all from the LEARNER's own position:
- missions: exactly {nm} short, concrete things the learner must achieve by speaking, in English, each under 10 words, in the order the conversation would go.
- phrases: exactly 4 useful Arabic phrases the learner would say to {person.name_en} here, with full diacritics, {form} forms, at their level; translation in {profile.native}.
Keep the good ones as they are."""
    user = ("Missions now:\n" + "\n".join(f"- {m}{'   <- not the learner part' if m in bad_m else ''}" for m in scene.missions)
            + "\nPhrases now:\n" + "\n".join(f"- {a} ({e}){'   <- not the learner part' if (a, e) in bad_p else ''}"
                                               for a, e in scene.phrases))
    fixed, _ = llm.chat_json(chain, system, [{"role": "user", "content": user}], LearnerSide, effort="medium")
    new_m = [m.strip() for m in fixed.missions if m.strip()][:3]
    new_p = [(p.arabic.strip(), p.translation.strip()) for p in fixed.phrases if p.arabic.strip()][:4]
    whose = whose_lines(chain, scene, profile, [*new_m, *(_phrase_item(a, e) for a, e in new_p)])
    good_m = [m for m, w in zip(new_m, whose[:len(new_m)]) if w == "learner"]
    good_p = [p for p, w in zip(new_p, whose[len(new_m):]) if w == "learner"]
    missions = tuple(good_m) if len(good_m) >= 2 else tuple(m for m in scene.missions if m not in bad_m) or tuple(good_m)
    phrases = tuple(good_p) if len(good_p) >= 2 else tuple(p for p in scene.phrases if p not in bad_p)
    if not missions:
        return scene  # nothing usable: leave it unchecked and try again next time
    return replace(scene, missions=missions, phrases=phrases, checked=True)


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
        "keep_phrases: 4 to 6 phrases worth memorising that the LEARNER would say in their own role in this scene (never "
        "the other person's lines), with full diacritics and a translation. "
        "strengths and to_practise: 2 or 3 items each, one sentence each."
    )
    who = learner_self(profile)
    other = f"{scene.person(profile.gender).name_en}, {scene.role}"
    user = f"Learner: {who}. The other person: {other}. Level: {level_name} ({cefr}).\nScene: {scene.title} — {scene.situation}\nMissions:\n{missions}\n\nTranscript:\n{transcript}"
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
- missions: exactly 3 short, concrete things the learner must achieve by speaking, in order, each under 10 words. They are the LEARNER's own goals in the learner's own position, never the other person's: if the learner is the lecturer and the other person a late student, "Ask why it was late" and "Agree a new deadline" are missions, "Ask for an extension" is not.
- phrases: exactly 4 useful Arabic phrases the learner (never the other person) would say to the other person in the learner's own position, with full diacritics, at their level; translation in {profile.native}. The other person is the same gender as the learner ({gender}), so use {'feminine' if profile.gender == 'f' else 'masculine'} forms when the phrase addresses them, and {'feminine' if profile.gender == 'f' else 'masculine'} forms when the learner speaks about themselves.
- category: one of offices, teaching, health, people, daily, around.
- level: 1 (easy), 2 (everyday) or 3 (challenging) for this learner.
- character_brief: one or two sentences spoken TO the Saudi character the learner will talk to (the person in `role`, never the learner), starting "You are" + that role: who they are, who came to or contacted whom, and what they want. Always call the learner "the learner", never "your neighbour", "the student" or a name, so it is clear who is who. Example, if the learner is a lecturer and `role` is "a student in your course": "You are a student. The learner, your lecturer, has asked to see you because your project is late; you are worried and want more time."
- learner_role: a few English words saying who the learner is in this scene, from the character's side, e.g. "your lecturer, who asked to see you" or "your neighbour from the next room".
- formal_title: "none" for students, classmates, children, neighbours and anyone of the learner's own standing; "doctor" if the other person is a physician or holds a doctorate and would be addressed as one, "teacher" for an office or service employee addressed as أستاذ/أستاذة, otherwise "none"."""
    user = f"Learner's description: {description.strip()}"
    if partner.strip():
        user += f"\nThe person they will talk to: {partner.strip()}"
    return system, [{"role": "user", "content": user}]
