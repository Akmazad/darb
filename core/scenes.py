"""Situations to practise, for international students and for faculty members.

Phrase placeholders, filled in for the learner's gender by `phrase()`:
  {k}          second-person suffix: كَ / كِ
  {dr}         the other person's title (e.g. دُكْتُور / دُكْتُورَة)
  {masc|fem}   pick the masculine or feminine form, e.g. {مَرِيضًا|مَرِيضَةً}
The other person always has the same gender as the learner, as in Saudi university sections and offices.
"""

from __future__ import annotations

import re
import zlib
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Person:
    name_ar: str
    name_en: str
    voice: str  # one of the Orpheus Saudi voices


@dataclass(frozen=True)
class Scene:
    id: str
    audience: str  # "student" | "faculty" | "all"
    category: str  # key of CATEGORIES
    level: int  # 1 easy … 3 demanding
    title: str
    title_ar: str
    place: str
    role: str  # who the other person is, with article: "the registration officer"
    situation: str
    missions: tuple[str, ...]
    phrases: tuple[tuple[str, str], ...]
    male: Person
    female: Person
    title_prefix: tuple[str, str] = ("الأُسْتَاذ", "الأُسْتَاذَة")
    # The other person's own position: who came to whom and what they want. Empty = they serve or help the learner.
    stance: str = ""
    # Who the learner is in this scene, from the character's side ("the lecturer whose office you came to").
    learner_role: str = ""
    # A situation a learner described: True once its missions and phrases were checked to be the learner's own part.
    checked: bool = False

    def person(self, gender: str) -> Person:
        return self.female if gender == "f" else self.male

    @property
    def role_plain(self) -> str:
        return re.sub(r"^(the|a|an|your) ", "", self.role)

    def for_role(self, role: str) -> bool:
        return self.audience == "all" or self.audience == (role or "student")


CATEGORIES: dict[str, tuple[str, str]] = {
    "offices": ("Offices & paperwork", ":material/badge:"),
    "teaching": ("Class & study", ":material/school:"),
    "health": ("Health", ":material/medical_services:"),
    "people": ("People", ":material/groups:"),
    "daily": ("Daily life", ":material/storefront:"),
    "around": ("Getting around", ":material/directions_bus:"),
}

ROLES: dict[str, tuple[str, str]] = {
    "student": ("International student", ":material/backpack:"),
    "faculty": ("Faculty member", ":material/co_present:"),
}

# ---------------------------------------------------------------- cast (voices are Groq's Saudi voices)

FAHAD, ABDULLAH, SULTAN = Person("فَهْد", "Fahad", "Fahad"), Person("عَبْدُ الله", "Abdullah", "Abdullah"), Person("سُلْطَان", "Sultan", "Sultan")
KHALID, MAJED, SAAD = Person("خَالِد", "Khalid", "Sultan"), Person("مَاجِد", "Majed", "Fahad"), Person("سَعْد", "Saad", "Abdullah")
TURKI, FAISAL, NASSER = Person("تُرْكِي", "Turki", "Sultan"), Person("فَيْصَل", "Faisal", "Fahad"), Person("نَاصِر", "Nasser", "Abdullah")
NOURA, LULWA, AISHA = Person("نُورَة", "Noura", "Noura"), Person("لُولْوَة", "Lulwa", "Lulwa"), Person("عَائِشَة", "Aisha", "Aisha")
REEM, HESSA, SARA = Person("رِيم", "Reem", "Noura"), Person("حِصَّة", "Hessa", "Lulwa"), Person("سَارَة", "Sara", "Aisha")
MAHA, GHADA, MONA = Person("مَهَا", "Maha", "Noura"), Person("غَادَة", "Ghada", "Lulwa"), Person("مُنَى", "Mona", "Aisha")

DR = ("الدُّكْتُور", "الدُّكْتُورَة")
NONE = ("", "")

SCENES: list[Scene] = [
    # ============================================================ students
    Scene(
        "registrar", "student", "offices", 2, "Change a course", "تَعْدِيلُ الجَدْوَلِ", "Admission & Registration desk",
        "the registration officer",
        "It's the first week of term. You want to drop one course and add another before the deadline.",
        ("Give your name or student ID", "Ask to drop one course and add another", "Find out when the change shows in the system"),
        (("رَقْمِي الجَامِعِيُّ هُوَ …", "My student ID is …"),
         ("أُرِيدُ أَنْ أَحْذِفَ مُقَرَّرًا", "I want to drop a course"),
         ("وَأُضِيفَ مُقَرَّرًا آخَرَ", "and add another course"),
         ("مَتَى يَظْهَرُ التَّعْدِيلُ فِي النِّظَامِ؟", "When will the change show in the system?")),
        FAHAD, NOURA,
    ),
    Scene(
        "library", "all", "teaching", 1, "Borrow a book", "اِسْتِعَارَةُ كِتَابٍ", "Central Library, ground floor",
        "the librarian",
        "You need an Arabic grammar book and have never borrowed from this library before.",
        ("Ask where the grammar books are", "Ask to borrow a book", "Find out the loan period or the late fee"),
        (("أَيْنَ أَجِدُ كُتُبَ النَّحْوِ؟", "Where can I find grammar books?"),
         ("أُرِيدُ أَنْ أَسْتَعِيرَ هٰذَا الكِتَابَ", "I'd like to borrow this book"),
         ("كَمْ يَوْمًا أَسْتَطِيعُ أَنْ أَحْتَفِظَ بِهِ؟", "How many days can I keep it?"),
         ("هَلْ هُنَاكَ غَرَامَةٌ عَلَى التَّأْخِيرِ؟", "Is there a fine for returning it late?")),
        ABDULLAH, LULWA,
    ),
    Scene(
        "clinic", "student", "health", 2, "See the doctor", "فِي العِيَادَةِ", "Student health clinic",
        "the doctor",
        "You woke up with a headache and a fever and missed a morning lecture. You need treatment and an excuse.",
        ("Describe what is wrong", "Say since when", "Ask for a medical excuse for your class"),
        (("عِنْدِي صُدَاعٌ وَحُمَّى", "I have a headache and a fever"),
         ("مُنْذُ أَمْسِ", "Since yesterday"),
         ("هَلْ أَحْتَاجُ إِلَى دَوَاءٍ؟", "Do I need medicine?"),
         ("أَحْتَاجُ إِلَى عُذْرٍ طِبِّيٍّ لِلْمُحَاضَرَةِ", "I need a medical excuse for the lecture")),
        SULTAN, AISHA, DR,
    ),
    Scene(
        "professor", "student", "teaching", 2, "Ask for more time", "طَلَبُ تَمْدِيدٍ", "Professor's office hours",
        "your professor of Arabic",
        "You were ill last week and your essay is due tomorrow. You go to your professor's office hours.",
        ("Apologise and explain why", "Ask for an extension", "Agree on a new date"),
        (("أَعْتَذِرُ يَا {dr}", "I'm sorry, Doctor"),
         ("كُنْتُ {مَرِيضًا|مَرِيضَةً} الأُسْبُوعَ المَاضِيَ", "I was ill last week"),
         ("هَلْ يُمْكِنُ تَمْدِيدُ مَوْعِدِ التَّسْلِيمِ؟", "Could the deadline be extended?"),
         ("هَلْ يُنَاسِبُ{k} يَوْمُ الأَحَدِ؟", "Does Sunday suit you?")),
        ABDULLAH, NOURA, DR,
    ),
    Scene(
        "exam", "student", "teaching", 2, "Find your exam seat", "قَاعَةُ الاِخْتِبَارِ", "Outside the exam hall",
        "the exam invigilator",
        "Your final exam starts in fifteen minutes and you can't find your name on the list for Hall 3.",
        ("Say which exam you have and give your ID", "Ask where you should go", "Ask whether a calculator is allowed"),
        (("عِنْدِي اخْتِبَارُ الرِّيَاضِيَّاتِ الآنَ", "I have the maths exam now"),
         ("اِسْمِي لَيْسَ فِي القَائِمَةِ", "My name isn't on the list"),
         ("أَيْنَ يَجِبُ أَنْ أَجْلِسَ؟", "Where should I sit?"),
         ("هَلْ يُسْمَحُ بِالآلَةِ الحَاسِبَةِ؟", "Is a calculator allowed?")),
        KHALID, MAHA,
    ),
    Scene(
        "allowance", "student", "offices", 2, "Your allowance hasn't arrived", "المُكَافَأَةُ الشَّهْرِيَّةُ",
        "Deanship of Student Affairs",
        "the student affairs officer",
        "Your monthly student allowance did not reach your bank account this month.",
        ("Explain that the allowance hasn't arrived", "Give your student ID and bank details", "Ask when it will be paid"),
        (("لَمْ تَصِلْ مُكَافَأَتِي هٰذَا الشَّهْرَ", "My allowance didn't arrive this month"),
         ("هٰذَا رَقْمُ الآيْبَانِ", "This is my IBAN"),
         ("هَلْ أَحْتَاجُ إِلَى تَحْدِيثِ بَيَانَاتِي؟", "Do I need to update my details?"),
         ("مَتَى تُصْرَفُ المُكَافَأَةُ؟", "When will the allowance be paid?")),
        MAJED, HESSA,
    ),
    Scene(
        "iqama", "student", "offices", 3, "Renew your residence permit", "تَجْدِيدُ الإِقَامَةِ",
        "International Students Office",
        "the international students coordinator",
        "Your iqama (residence permit) expires next month and you don't know how to renew it as a student.",
        ("Say that your iqama is about to expire", "Ask which documents you need", "Ask how long the renewal takes"),
        (("إِقَامَتِي تَنْتَهِي الشَّهْرَ القَادِمَ", "My iqama expires next month"),
         ("مَا الأَوْرَاقُ المَطْلُوبَةُ؟", "What documents are needed?"),
         ("هٰذِهِ صُورَةُ جَوَازِي", "Here's a copy of my passport"),
         ("كَمْ يَسْتَغْرِقُ التَّجْدِيدُ؟", "How long does the renewal take?")),
        SAAD, REEM,
    ),
    Scene(
        "housing", "student", "daily", 2, "Report a fault in your room", "بَلَاغُ صِيَانَةٍ", "Student housing reception",
        "the housing supervisor",
        "The air conditioner in your room stopped working last night. It's 44°C outside.",
        ("Explain the problem and your room number", "Ask when a technician will come", "Leave your phone number"),
        (("المُكَيِّفُ لَا يَعْمَلُ", "The air conditioner isn't working"),
         ("غُرْفَتِي رَقْمُ مِئَتَيْنِ وَأَرْبَعَةَ عَشَرَ", "My room is number 214"),
         ("مَتَى يَأْتِي الفَنِّيُّ؟", "When will the technician come?"),
         ("رَقْمُ جَوَّالِي هُوَ …", "My mobile number is …")),
        FAHAD, LULWA,
    ),
    Scene(
        "transport", "student", "around", 1, "Catch the campus bus", "الحَافِلَةُ", "Campus transport desk",
        "the transport officer",
        "You want to get to the metro station this afternoon and don't know which campus bus goes there.",
        ("Ask which bus goes to the metro", "Ask when the next one leaves", "Ask where the stop is"),
        (("أَيُّ حَافِلَةٍ تَذْهَبُ إِلَى مَحَطَّةِ المِتْرُو؟", "Which bus goes to the metro station?"),
         ("مَتَى الحَافِلَةُ القَادِمَةُ؟", "When is the next bus?"),
         ("أَيْنَ المَوْقِفُ؟", "Where is the stop?"),
         ("هَلْ هِيَ مَجَّانِيَّةٌ؟", "Is it free?")),
        FAHAD, NOURA,
    ),
    Scene(
        "classmate", "student", "people", 1, "Meet a classmate", "زَمِيلٌ جَدِيدٌ", "Between lectures, outside the hall",
        "a Saudi classmate",
        "A classmate you haven't spoken to before sits next to you before the lecture starts.",
        ("Introduce yourself and say where you're from", "Ask about their major or their day", "Suggest studying together"),
        (("اِسْمِي … وَأَنَا مِنْ …", "My name is … and I'm from …"),
         ("مَا تَخَصُّصُ{k}؟", "What's your major?"),
         ("هَلْ نَدْرُسُ مَعًا قَبْلَ الاِخْتِبَارِ؟", "Shall we study together before the exam?"),
         ("تَشَرَّفْتُ بِمَعْرِفَتِ{k}", "Nice to meet you")),
        ABDULLAH, LULWA, NONE,
    ),
    Scene(
        "club", "student", "people", 1, "Join a student club", "الأَنْدِيَةُ الطُّلَّابِيَّةُ", "Student Activities office",
        "the student activities coordinator",
        "You'd like to make friends and practise Arabic outside class, so you stop by the student activities office.",
        ("Ask what clubs there are", "Say what you're interested in", "Ask when and where they meet"),
        (("مَا الأَنْدِيَةُ المَوْجُودَةُ؟", "What clubs are there?"),
         ("أُحِبُّ التَّصْوِيرَ وَالرِّيَاضَةَ", "I like photography and sport"),
         ("أُرِيدُ أَنْ أُسَجِّلَ فِي النَّادِي", "I'd like to sign up for the club"),
         ("مَتَى تَجْتَمِعُونَ؟", "When do you meet?")),
        TURKI, SARA,
    ),
    Scene(
        "group", "student", "teaching", 2, "Plan a group project", "مَشْرُوعٌ جَمَاعِيٌّ", "Study area in the college",
        "a classmate in your project group",
        "Your professor has put you in a group of three for a presentation due in two weeks. You meet one of your partners.",
        ("Agree who does which part", "Agree on a day to meet", "Exchange phone numbers"),
        (("أَنَا أَكْتُبُ المُقَدِّمَةَ", "I'll write the introduction"),
         ("{أَنْتَ تُجَهِّزُ|أَنْتِ تُجَهِّزِينَ} الشَّرَائِحَ؟", "Will you prepare the slides?"),
         ("نَلْتَقِي يَوْمَ الخَمِيسِ فِي المَكْتَبَةِ", "Let's meet on Thursday in the library"),
         ("مَا رَقْمُ جَوَّالِ{k}؟", "What's your mobile number?")),
        NASSER, GHADA, NONE,
    ),

    # ============================================================ faculty
    Scene(
        "first_lecture", "faculty", "teaching", 2, "Your first lecture", "المُحَاضَرَةُ الأُولَى", "Lecture hall, new section",
        "the class representative (a student in your section)",
        "It's your first lecture with a new section. Before you begin, the class representative comes up to introduce "
        "themselves and ask how the course will run.",
        ("Introduce yourself and the course", "Explain how the course is graded", "Say how and when students can reach you"),
        (("أَنَا {الدُّكْتُورُ|الدُّكْتُورَةُ} … وَسَأُدَرِّسُكُمْ هٰذَا المُقَرَّرَ", "I'm Dr … and I'll be teaching you this course"),
         ("أَرْبَعُونَ دَرَجَةً لِلأَعْمَالِ وَسِتُّونَ لِلاِخْتِبَارِ النِّهَائِيِّ", "Forty marks for coursework, sixty for the final"),
         ("سَاعَاتِي المَكْتَبِيَّةُ يَوْمَ الاِثْنَيْنِ", "My office hours are on Monday"),
         ("يُمْكِنُكُمْ مُرَاسَلَتِي عَلَى البَرِيدِ الجَامِعِيِّ", "You can email me at my university address")),
        MAJED, REEM, NONE,
    ),
    Scene(
        "grade", "faculty", "teaching", 3, "A student disputes a mark", "مُرَاجَعَةُ الدَّرَجَةِ", "Your office",
        "a student from your course",
        "A student comes to your office unhappy with their midterm mark and wants it raised.",
        ("Ask which question they mean", "Explain how the answer was marked", "Offer a fair next step"),
        (("أَيُّ سُؤَالٍ {تَقْصِدُ|تَقْصِدِينَ}؟", "Which question do you mean?"),
         ("الإِجَابَةُ نَاقِصَةٌ هُنَا", "The answer is incomplete here"),
         ("سَأُرَاجِعُ الوَرَقَةَ مَرَّةً أُخْرَى", "I'll look at the paper again"),
         ("{تَعَالَ|تَعَالَيْ} فِي سَاعَاتِي المَكْتَبِيَّةِ", "Come during my office hours")),
        FAISAL, SARA, NONE,
    ),
    Scene(
        "phone_exam", "faculty", "teaching", 3, "A phone in the exam", "جَوَّالٌ فِي الاِخْتِبَارِ", "Exam hall, during the midterm",
        "a student you have just seen using a phone",
        "You are invigilating a midterm and notice a student looking at a phone under the desk.",
        ("Ask the student calmly to hand over the phone", "Explain the rule", "Say what happens next"),
        (("{أَعْطِنِي|أَعْطِينِي} الجَوَّالَ مِنْ فَضْلِ{k}", "Give me the phone, please"),
         ("الجَوَّالُ مَمْنُوعٌ فِي قَاعَةِ الاِخْتِبَارِ", "Phones are not allowed in the exam hall"),
         ("سَأَكْتُبُ مَحْضَرًا", "I'll write a report"),
         ("{أَكْمِلْ|أَكْمِلِي} اخْتِبَارَ{k} الآنَ", "Carry on with your exam now")),
        TURKI, GHADA, NONE,
    ),
    Scene(
        "projector", "faculty", "offices", 1, "The projector won't work", "بَلَاغٌ تِقْنِيٌّ", "Phone call to IT support",
        "the IT support agent",
        "Your lecture starts in ten minutes and the projector in your classroom won't turn on. You call IT support.",
        ("Say where you are and what's wrong", "Ask them to send someone now", "Get a ticket number"),
        (("جِهَازُ العَرْضِ لَا يَعْمَلُ", "The projector isn't working"),
         ("أَنَا فِي القَاعَةِ رَقْمِ مِئَةٍ وَأَرْبَعَةٍ", "I'm in room 104"),
         ("المُحَاضَرَةُ تَبْدَأُ بَعْدَ عَشْرِ دَقَائِقَ", "The lecture starts in ten minutes"),
         ("مَا رَقْمُ البَلَاغِ؟", "What's the ticket number?")),
        SAAD, MONA,
    ),
    Scene(
        "leave", "faculty", "offices", 2, "Request annual leave", "طَلَبُ إِجَازَةٍ", "Human Resources",
        "the HR officer",
        "You want two weeks of annual leave after the exams to visit family, and you're not sure how to apply.",
        ("Say what you need and the dates", "Ask how to submit the request", "Ask when it will be approved"),
        (("أُرِيدُ أَنْ أُقَدِّمَ طَلَبَ إِجَازَةٍ سَنَوِيَّةٍ", "I'd like to apply for annual leave"),
         ("مِنْ … إِلَى …", "From … to …"),
         ("هَلْ أُقَدِّمُ الطَّلَبَ إِلِكْتُرُونِيًّا؟", "Do I apply online?"),
         ("مَتَى تَصِلُنِي المُوَافَقَةُ؟", "When will I hear about approval?")),
        KHALID, HESSA,
    ),
    Scene(
        "contract", "faculty", "offices", 3, "Renew your contract", "تَجْدِيدُ العَقْدِ", "Faculty Affairs office",
        "the faculty affairs officer",
        "Your contract ends at the end of the academic year and you want to renew it in good time.",
        ("Say that you want to renew your contract", "Ask which documents are needed", "Ask about the deadline"),
        (("عَقْدِي يَنْتَهِي فِي نِهَايَةِ العَامِ", "My contract ends at the end of the year"),
         ("أُرِيدُ أَنْ أُجَدِّدَ العَقْدَ", "I'd like to renew the contract"),
         ("مَا المُسْتَنَدَاتُ المَطْلُوبَةُ؟", "Which documents are required?"),
         ("مَا آخِرُ مَوْعِدٍ لِلتَّقْدِيمِ؟", "What's the deadline for applying?")),
        NASSER, MAHA,
    ),
    Scene(
        "payroll", "faculty", "offices", 2, "Missing allowance on your salary", "بَدَلُ السَّكَنِ", "Finance department",
        "the payroll officer",
        "Your housing allowance was missing from this month's salary.",
        ("Explain what is missing", "Give your employee number", "Ask when it will be corrected"),
        (("بَدَلُ السَّكَنِ لَمْ يُصْرَفْ هٰذَا الشَّهْرَ", "The housing allowance wasn't paid this month"),
         ("رَقْمِي الوَظِيفِيُّ هُوَ …", "My employee number is …"),
         ("هَلْ أَحْتَاجُ إِلَى خِطَابٍ مِنَ القِسْمِ؟", "Do I need a letter from the department?"),
         ("مَتَى يُصَحَّحُ؟", "When will it be corrected?")),
        MAJED, NOURA,
    ),
    Scene(
        "chair", "faculty", "people", 3, "A timetable clash", "تَعَارُضٌ فِي الجَدْوَلِ", "The department chair's office",
        "the head of your department",
        "Two of your lectures have been timetabled at the same hour. You go to see the head of department.",
        ("Explain the clash", "Suggest another time", "Agree on what happens next"),
        (("عِنْدِي تَعَارُضٌ فِي الجَدْوَلِ", "I have a clash in my timetable"),
         ("المُحَاضَرَتَانِ فِي الوَقْتِ نَفْسِهِ", "Both lectures are at the same time"),
         ("هَلْ يُمْكِنُ نَقْلُ إِحْدَاهُمَا إِلَى يَوْمِ الأَرْبِعَاءِ؟", "Could one of them move to Wednesday?"),
         ("سَأُرْسِلُ طَلَبًا رَسْمِيًّا", "I'll send an official request")),
        FAISAL, AISHA, DR,
    ),
    Scene(
        "colleague", "faculty", "people", 1, "Meet a colleague", "زَمِيلٌ فِي القِسْمِ", "Department staff room",
        "a Saudi colleague in your department",
        "It's your first week. A colleague comes over in the staff room to welcome you.",
        ("Introduce yourself and your specialty", "Ask about their courses or research", "Suggest meeting again"),
        (("أَنَا {مُتَخَصِّصٌ|مُتَخَصِّصَةٌ} فِي …", "My specialty is …"),
         ("مَاذَا {تُدَرِّسُ|تُدَرِّسِينَ} هٰذَا الفَصْلَ؟", "What are you teaching this term?"),
         ("هَلْ نَتَعَاوَنُ فِي بَحْثٍ؟", "Shall we work on some research together?"),
         ("تَشَرَّفْتُ بِمَعْرِفَتِ{k}", "Nice to meet you")),
        KHALID, REEM, DR,
    ),
    Scene(
        "grant", "faculty", "offices", 3, "Apply for a research grant", "مِنْحَةٌ بَحْثِيَّةٌ", "Deanship of Scientific Research",
        "the research programmes officer",
        "You have a research idea and heard the Deanship is funding projects this year.",
        ("Say briefly what your project is about", "Ask about the deadline and budget", "Ask how to submit"),
        (("لَدَيَّ مَشْرُوعٌ بَحْثِيٌّ عَنْ …", "I have a research project on …"),
         ("مَتَى يُغْلَقُ التَّقْدِيمُ؟", "When do applications close?"),
         ("مَا الحَدُّ الأَعْلَى لِلمِيزَانِيَّةِ؟", "What's the maximum budget?"),
         ("كَيْفَ أُقَدِّمُ الطَّلَبَ؟", "How do I apply?")),
        SAAD, GHADA,
    ),
    Scene(
        "visa", "faculty", "offices", 3, "Exit and re-entry visa", "تَأْشِيرَةُ خُرُوجٍ وَعَوْدَةٍ", "Government Relations office",
        "the government relations officer",
        "You want to travel home with your family over the break and need exit and re-entry visas.",
        ("Say when you want to travel", "Ask for visas for yourself and your family", "Ask what you need to provide"),
        (("أُرِيدُ تَأْشِيرَةَ خُرُوجٍ وَعَوْدَةٍ", "I'd like an exit and re-entry visa"),
         ("سَأُسَافِرُ فِي إِجَازَةِ نِهَايَةِ الفَصْلِ", "I'll travel in the end-of-term break"),
         ("لِي وَلِعَائِلَتِي", "For me and my family"),
         ("مَا الأَوْرَاقُ المَطْلُوبَةُ؟", "What documents are needed?")),
        TURKI, MONA,
    ),
    Scene(
        "appointment", "faculty", "health", 2, "Book a hospital appointment", "حَجْزُ مَوْعِدٍ", "University medical centre, appointments desk",
        "the appointments receptionist",
        "You've had back pain for a week and want to see a specialist at the university medical centre.",
        ("Say which clinic you need", "Agree on a day and time", "Ask what to bring"),
        (("أُرِيدُ مَوْعِدًا فِي عِيَادَةِ العِظَامِ", "I'd like an appointment at the orthopaedic clinic"),
         ("هَلْ يُوجَدُ مَوْعِدٌ قَرِيبٌ؟", "Is there an appointment soon?"),
         ("يُنَاسِبُنِي يَوْمُ الثُّلَاثَاءِ صَبَاحًا", "Tuesday morning suits me"),
         ("مَاذَا أُحْضِرُ مَعِي؟", "What should I bring?")),
        NASSER, LULWA,
    ),
    Scene(
        "doctor", "faculty", "health", 2, "See the specialist", "عِنْدَ الطَّبِيبِ", "Orthopaedic clinic",
        "the orthopaedic doctor",
        "It's your appointment. Long hours standing in lectures have given you lower back pain.",
        ("Describe where it hurts and how", "Say how long it has lasted", "Ask about treatment and sick leave"),
        (("عِنْدِي أَلَمٌ فِي أَسْفَلِ الظَّهْرِ", "I have pain in my lower back"),
         ("مُنْذُ أُسْبُوعٍ تَقْرِيبًا", "For about a week"),
         ("يَزِيدُ الأَلَمُ عِنْدَمَا أَقِفُ طَوِيلًا", "It gets worse when I stand for long"),
         ("هَلْ أَحْتَاجُ إِلَى إِجَازَةٍ مَرَضِيَّةٍ؟", "Do I need sick leave?")),
        SULTAN, AISHA, DR,
    ),
    Scene(
        "insurance", "faculty", "health", 3, "Insurance approval for a scan", "مُوَافَقَةُ التَّأْمِينِ", "Hospital insurance desk",
        "the insurance coordinator",
        "The doctor has ordered an MRI scan. Before booking it, the hospital needs your insurer to approve it.",
        ("Explain what the doctor has ordered", "Ask whether your insurance covers it", "Ask how long approval takes"),
        (("طَلَبَ الطَّبِيبُ أَشِعَّةَ رَنِينٍ مِغْنَاطِيسِيٍّ", "The doctor ordered an MRI scan"),
         ("هٰذِهِ بِطَاقَةُ التَّأْمِينِ", "Here's my insurance card"),
         ("هَلْ يُغَطِّيهَا التَّأْمِينُ؟", "Does the insurance cover it?"),
         ("كَمْ تَسْتَغْرِقُ المُوَافَقَةُ؟", "How long does approval take?")),
        FAHAD, HESSA,
    ),
    Scene(
        "landlord", "faculty", "daily", 2, "A leak in your flat", "تَسَرُّبُ مَاءٍ", "Phone call to your landlord",
        "your landlord",
        "Water is leaking from under the kitchen sink in the flat you rent off campus.",
        ("Explain the problem", "Ask for a plumber to come", "Agree on a time"),
        (("يُوجَدُ تَسَرُّبُ مَاءٍ فِي المَطْبَخِ", "There's a water leak in the kitchen"),
         ("تَحْتَ المَغْسَلَةِ", "Under the sink"),
         ("هَلْ {تُرْسِلُ|تُرْسِلِينَ} سَبَّاكًا؟", "Can you send a plumber?"),
         ("أَنَا فِي البَيْتِ بَعْدَ العَصْرِ", "I'm home after the afternoon prayer")),
        ABDULLAH, NOURA, NONE,
    ),
    Scene(
        "parking", "faculty", "around", 1, "Get a parking permit", "تَصْرِيحُ مَوْقِفٍ", "Campus security office",
        "the security officer",
        "You've just bought a car and need a permit to park at the faculty car park.",
        ("Ask for a parking permit", "Give your car's details", "Ask where you may park"),
        (("أُرِيدُ تَصْرِيحَ مَوْقِفٍ", "I'd like a parking permit"),
         ("رَقْمُ اللَّوْحَةِ …", "The plate number is …"),
         ("السَّيَّارَةُ بَيْضَاءُ", "The car is white"),
         ("أَيْنَ مَوَاقِفُ أَعْضَاءِ هَيْئَةِ التَّدْرِيسِ؟", "Where is the faculty parking?")),
        FAISAL, SARA,
    ),

    # ============================================================ everyone
    Scene(
        "cafeteria", "all", "daily", 1, "Order lunch", "فِي المَطْعَمِ", "University cafeteria",
        "the cashier",
        "It's lunchtime and the queue is short. You want a meal without onion and want to know the price.",
        ("Order a meal", "Ask for a change to it", "Ask how much it costs"),
        (("أُرِيدُ وَجْبَةَ دَجَاجٍ مِنْ فَضْلِ{k}", "A chicken meal, please"),
         ("بِدُونِ بَصَلٍ", "Without onion"),
         ("هَلْ عِنْدَكُمْ طَعَامٌ نَبَاتِيٌّ؟", "Do you have vegetarian food?"),
         ("كَمِ السِّعْرُ؟", "How much is it?")),
        SULTAN, AISHA, NONE,
    ),
    Scene(
        "pharmacy", "all", "health", 1, "At the pharmacy", "فِي الصَّيْدَلِيَّةِ", "Pharmacy near campus",
        "the pharmacist",
        "You have a sore throat and a cough and want something for it without seeing a doctor.",
        ("Describe your symptoms", "Ask how to take the medicine", "Ask the price"),
        (("عِنْدِي أَلَمٌ فِي الحَلْقِ وَكُحَّةٌ", "I have a sore throat and a cough"),
         ("هَلْ يُوجَدُ دَوَاءٌ بِدُونِ وَصْفَةٍ؟", "Is there something without a prescription?"),
         ("كَمْ مَرَّةً فِي اليَوْمِ؟", "How many times a day?"),
         ("بِكَمْ هٰذَا؟", "How much is this?")),
        KHALID, MAHA, NONE,
    ),
    Scene(
        "taxi", "all", "around", 1, "Take a taxi", "فِي سَيَّارَةِ الأُجْرَةِ", "In a ride-hailing car",
        "the driver",
        "You've booked a ride from campus to a shopping centre and the driver doesn't speak English.",
        ("Say where you're going", "Ask how long it will take", "Ask the driver to stop at the right entrance"),
        (("إِلَى الرِّيَاضِ بَارْك مِنْ فَضْلِ{k}", "To Riyadh Park, please"),
         ("كَمْ دَقِيقَةً نَحْتَاجُ؟", "How many minutes will it take?"),
         ("{قِفْ|قِفِي} عِنْدَ البَوَّابَةِ الرَّئِيسِيَّةِ", "Stop at the main gate"),
         ("شُكْرًا، مَعَ السَّلَامَةِ", "Thanks, goodbye")),
        NASSER, GHADA, NONE,
    ),
    Scene(
        "market", "all", "daily", 1, "At the supermarket", "فِي السُّوبَرْمَارْكِت", "Supermarket",
        "a supermarket assistant",
        "You're doing your weekly shop and can't find rice or fresh bread.",
        ("Ask where something is", "Ask about a fresh item", "Ask whether you can pay by card"),
        (("أَيْنَ أَجِدُ الأَرُزَّ؟", "Where can I find the rice?"),
         ("هَلِ الخُبْزُ طَازَجٌ؟", "Is the bread fresh?"),
         ("أُرِيدُ كِيلُو طَمَاطِمَ", "I'd like a kilo of tomatoes"),
         ("هَلْ أَدْفَعُ بِالبِطَاقَةِ؟", "Can I pay by card?")),
        MAJED, MONA, NONE,
    ),
    Scene(
        "bank", "all", "offices", 2, "Open a bank account", "فَتْحُ حِسَابٍ", "Bank branch",
        "the customer service officer",
        "You need a local bank account to receive your money each month.",
        ("Say that you want to open an account", "Ask which documents are needed", "Ask about getting a bank card"),
        (("أُرِيدُ أَنْ أَفْتَحَ حِسَابًا", "I'd like to open an account"),
         ("هٰذِهِ إِقَامَتِي", "Here's my iqama"),
         ("هَلْ أَحْتَاجُ إِلَى خِطَابٍ مِنَ الجَامِعَةِ؟", "Do I need a letter from the university?"),
         ("مَتَى تَصِلُ البِطَاقَةُ؟", "When will the card arrive?")),
        FAISAL, REEM,
    ),
    Scene(
        "sim", "all", "daily", 1, "Get a SIM card", "شَرِيحَةُ جَوَّالٍ", "Mobile phone shop",
        "the shop assistant",
        "Your phone needs a local number with a data plan.",
        ("Ask for a prepaid SIM", "Ask about data packages", "Ask what ID is needed"),
        (("أُرِيدُ شَرِيحَةً مُسْبَقَةَ الدَّفْعِ", "I'd like a prepaid SIM"),
         ("كَمْ سِعْرُ بَاقَةِ الإِنْتَرْنِت؟", "How much is a data package?"),
         ("أُرِيدُ بَاقَةً شَهْرِيَّةً", "I'd like a monthly package"),
         ("هَلْ تَكْفِي الإِقَامَةُ؟", "Is my iqama enough?")),
        TURKI, HESSA, NONE,
    ),
]

# Where the other person is not simply serving the learner, say who they are, who came to whom and what they want.
# Without this a model tends to play every character as a helpful receptionist ("How can I help you?").
STANCES = {
    "grade": "You are the student. You came to the lecturer's office because you are unhappy with your midterm mark and "
             "want it raised. The lecturer is in charge here: you make your case politely and respectfully, and you never "
             "offer them help.",
    "first_lecture": "You are the class representative, a student in this section. Before the lecture starts you walk up "
                     "to the new lecturer to introduce yourself and ask how the course will run. The lecturer is in charge: "
                     "be respectful and never offer them help.",
    "phone_exam": "You are a student sitting the midterm. The lecturer invigilating has just caught you looking at a phone "
                  "under the desk. You are nervous and a little defensive at first. In the opening, don't greet them or "
                  "offer help: just look up and react in a few words, for example by asking quietly whether something is wrong.",
    "colleague": "You are a Saudi faculty member in the same department, an equal. You came over in the staff room to "
                 "welcome your new colleague, introduce yourself and offer friendly help settling in.",
    "classmate": "You are a Saudi student, an equal. You have just sat down next to them before the lecture and start a "
                 "friendly chat, as one classmate to another.",
    "group": "You are a student in the same project group, an equal. You have met to plan the presentation together and "
             "share out the work.",
    "chair": "You are the head of department. One of your lecturers has come to your office about a timetable problem. "
             "Receive them kindly, as their senior colleague.",
    "projector": "You work at the IT help desk and are answering a phone call from a lecturer.",
    "landlord": "You own the flat. Your tenant is phoning you about a problem in it.",
    "taxi": "You are the driver. Your passenger booked this ride and has just got into your car.",
}
LEARNER_ROLES = {
    "grade": "your lecturer, whose office you came to",
    "first_lecture": "the new lecturer of your section",
    "phone_exam": "the lecturer invigilating your exam",
    "colleague": "a new faculty member who has just joined your department",
    "classmate": "a classmate of yours, an international student",
    "group": "your partner in the project group",
    "chair": "a lecturer in your department",
    "projector": "a lecturer phoning the IT help desk",
    "landlord": "your tenant",
    "taxi": "your passenger",
}
SCENES = [replace(sc, stance=STANCES.get(sc.id, ""), learner_role=LEARNER_ROLES.get(sc.id, "")) for sc in SCENES]
BY_ID = {s.id: s for s in SCENES}

_CHOICE = re.compile(r"\{([^{}|]*)\|([^{}|]*)\}")


def scenes_for(role: str) -> list[Scene]:
    """Situations for this role: its own first, then the ones everyone meets."""
    mine = [s for s in SCENES if s.for_role(role)]
    return [s for s in mine if s.audience != "all"] + [s for s in mine if s.audience == "all"]


def phrase(text: str, gender: str, scene: Scene) -> str:
    fem = gender == "f"
    text = _CHOICE.sub(lambda m: m.group(2 if fem else 1), text)
    k = "كِ" if fem else "كَ"
    dr = scene.title_prefix[1 if fem else 0].replace("الدُّ", "دُ").replace("الأُ", "أُ") or "صَدِيقِي"
    return text.replace("{k}", k).replace("{dr}", dr)


# ---------------------------------------------------------------- learner-written situations

CAST = {"m": [FAHAD, ABDULLAH, SULTAN, KHALID, MAJED, SAAD, TURKI, FAISAL, NASSER],
        "f": [NOURA, LULWA, AISHA, REEM, HESSA, SARA, MAHA, GHADA, MONA]}
_PREFIX = {"doctor": DR, "teacher": ("الأُسْتَاذ", "الأُسْتَاذَة"), "none": NONE}


# People who are never addressed with أستاذ/دكتور, whatever the model suggests.
_NO_TITLE = re.compile(r"\b(student|classmate|pupil|child|son|daughter|neighbou?r|roommate|friend)s?\b", re.I)


def make_scene(scene_id: str, audience: str, *, title: str, title_ar: str, place: str, role: str, situation: str,
               missions: list[str], phrases: list[tuple[str, str]], category: str, level: int, formal_title: str,
               stance: str = "", learner_role: str = "", checked: bool = False) -> Scene:
    """Build a Scene from model output, clamping anything out of range."""
    missions = tuple(m.strip() for m in missions if m.strip())[:3]
    if not missions:
        raise ValueError("a situation needs at least one mission")
    clean = tuple((a.replace("{", "").replace("}", "").strip(), e.strip()) for a, e in phrases if a.strip())[:4]
    role = role.strip() or "the person you need to talk to"
    if not re.match(r"^(the|a|an|your) ", role, re.I):
        role = "the " + role
    pick = zlib.crc32(scene_id.encode())
    return Scene(
        scene_id, audience, category if category in CATEGORIES else "daily", min(3, max(1, int(level))),
        title.strip()[:60] or "Your situation", title_ar.strip()[:60], place.strip()[:80], role[:80], situation.strip()[:400],
        missions, clean, CAST["m"][pick % len(CAST["m"])], CAST["f"][pick % len(CAST["f"])],
        NONE if _NO_TITLE.search(role) else _PREFIX.get(formal_title.strip().lower(), NONE), stance.strip()[:400],
        learner_role.strip()[:120], checked,
    )
