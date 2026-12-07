"""Campus scenes. Phrases use {k} for the second-person suffix (كَ / كِ) and {dr} for the title."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Person:
    name_ar: str
    name_en: str
    voice: str


@dataclass(frozen=True)
class Scene:
    id: str
    title: str
    title_ar: str
    place: str
    role: str
    situation: str
    missions: tuple[str, ...]
    phrases: tuple[tuple[str, str], ...]
    male: Person
    female: Person
    title_prefix: tuple[str, str] = ("الأُسْتَاذ", "الأُسْتَاذَة")

    def person(self, gender: str) -> Person:
        return self.female if gender == "f" else self.male


SCENES: list[Scene] = [
    Scene(
        "registrar", "Change a course", "تَعْدِيلُ الجَدْوَلِ", "Admission & Registration desk",
        "registration officer",
        "It's the first week of term. You want to drop one course and add another before the deadline.",
        ("Give your name or student ID", "Ask to drop one course and add another", "Find out when the change shows in the system"),
        (("رَقْمِي الجَامِعِيُّ هُوَ …", "My student ID is …"),
         ("أُرِيدُ أَنْ أَحْذِفَ مُقَرَّرًا", "I want to drop a course"),
         ("وَأُضِيفَ مُقَرَّرًا آخَرَ", "and add another course"),
         ("مَتَى يَظْهَرُ التَّعْدِيلُ فِي النِّظَامِ؟", "When will the change show in the system?")),
        Person("فَهْد", "Fahad", "Fahad"), Person("نُورَة", "Noura", "Noura"),
    ),
    Scene(
        "library", "Borrow a book", "اِسْتِعَارَةُ كِتَابٍ", "Central Library, ground floor",
        "librarian",
        "You need an Arabic grammar book for your course and have never borrowed from this library.",
        ("Ask where the grammar books are", "Ask to borrow a book", "Find out the loan period or the late fee"),
        (("أَيْنَ أَجِدُ كُتُبَ النَّحْوِ؟", "Where can I find grammar books?"),
         ("أُرِيدُ أَنْ أَسْتَعِيرَ هٰذَا الكِتَابَ", "I'd like to borrow this book"),
         ("كَمْ يَوْمًا أَسْتَطِيعُ أَنْ أَحْتَفِظَ بِهِ؟", "How many days can I keep it?"),
         ("هَلْ هُنَاكَ غَرَامَةٌ عَلَى التَّأْخِيرِ؟", "Is there a fine for returning it late?")),
        Person("عَبْدُ الله", "Abdullah", "Abdullah"), Person("لُولْوَة", "Lulwa", "Lulwa"),
    ),
    Scene(
        "clinic", "See the doctor", "فِي العِيَادَةِ", "Student health clinic",
        "doctor",
        "You woke up with a headache and a fever and missed a morning lecture. You need treatment and an excuse.",
        ("Describe what is wrong", "Say since when", "Ask for a medical excuse for your class"),
        (("عِنْدِي صُدَاعٌ وَحُمَّى", "I have a headache and a fever"),
         ("مُنْذُ أَمْسِ", "Since yesterday"),
         ("هَلْ أَحْتَاجُ إِلَى دَوَاءٍ؟", "Do I need medicine?"),
         ("أَحْتَاجُ إِلَى عُذْرٍ طِبِّيٍّ لِلْمُحَاضَرَةِ", "I need a medical excuse for the lecture")),
        Person("سُلْطَان", "Sultan", "Sultan"), Person("عَائِشَة", "Aisha", "Aisha"),
        title_prefix=("الدُّكْتُور", "الدُّكْتُورَة"),
    ),
    Scene(
        "professor", "Ask for more time", "طَلَبُ تَمْدِيدٍ", "Professor's office hours",
        "professor of Arabic",
        "You were ill last week and your essay is due tomorrow. You go to your professor's office hours.",
        ("Apologise and explain why", "Ask for an extension", "Agree on a new date"),
        (("أَعْتَذِرُ يَا {dr}", "I'm sorry, Doctor"),
         ("كُنْتُ مَرِيضًا / مَرِيضَةً الأُسْبُوعَ المَاضِيَ", "I was ill last week"),
         ("هَلْ يُمْكِنُ تَمْدِيدُ مَوْعِدِ التَّسْلِيمِ؟", "Could the deadline be extended?"),
         ("هَلْ يُنَاسِبُ{k} يَوْمُ الأَحَدِ؟", "Does Sunday suit you?")),
        Person("عَبْدُ الله", "Abdullah", "Abdullah"), Person("نُورَة", "Noura", "Noura"),
        title_prefix=("الدُّكْتُور", "الدُّكْتُورَة"),
    ),
    Scene(
        "housing", "Report a fault", "بَلَاغُ صِيَانَةٍ", "Student housing reception",
        "housing supervisor",
        "The air conditioner in your room stopped working last night. It's 44°C outside.",
        ("Explain the problem and your room number", "Ask when a technician will come", "Leave your phone number"),
        (("المُكَيِّفُ لَا يَعْمَلُ", "The air conditioner isn't working"),
         ("غُرْفَتِي رَقْمُ مِئَتَيْنِ وَأَرْبَعَةَ عَشَرَ", "My room is number 214"),
         ("مَتَى يَأْتِي الفَنِّيُّ؟", "When will the technician come?"),
         ("رَقْمُ جَوَّالِي هُوَ …", "My mobile number is …")),
        Person("فَهْد", "Fahad", "Fahad"), Person("لُولْوَة", "Lulwa", "Lulwa"),
    ),
    Scene(
        "cafeteria", "Order lunch", "فِي المَطْعَمِ", "University cafeteria",
        "cashier",
        "It's lunchtime and the queue is short. You want a meal without onion and want to know the price.",
        ("Order a meal", "Ask for a change to it", "Ask how much it costs"),
        (("أُرِيدُ وَجْبَةَ دَجَاجٍ مِنْ فَضْلِ{k}", "A chicken meal, please"),
         ("بِدُونِ بَصَلٍ", "Without onion"),
         ("هَلْ عِنْدَكُمْ طَعَامٌ نَبَاتِيٌّ؟", "Do you have vegetarian food?"),
         ("كَمِ السِّعْرُ؟", "How much is it?")),
        Person("سُلْطَان", "Sultan", "Sultan"), Person("عَائِشَة", "Aisha", "Aisha"),
    ),
    Scene(
        "transport", "Catch the bus", "الحَافِلَةُ", "Campus transport desk",
        "transport officer",
        "You want to get to the metro station this afternoon and don't know which campus bus goes there.",
        ("Ask which bus goes to the metro", "Ask when the next one leaves", "Ask where the stop is"),
        (("أَيُّ حَافِلَةٍ تَذْهَبُ إِلَى مَحَطَّةِ المِتْرُو؟", "Which bus goes to the metro station?"),
         ("مَتَى الحَافِلَةُ القَادِمَةُ؟", "When is the next bus?"),
         ("أَيْنَ المَوْقِفُ؟", "Where is the stop?"),
         ("هَلْ هِيَ مَجَّانِيَّةٌ؟", "Is it free?")),
        Person("فَهْد", "Fahad", "Fahad"), Person("نُورَة", "Noura", "Noura"),
    ),
    Scene(
        "classmate", "Meet a classmate", "زَمِيلٌ جَدِيدٌ", "Between lectures, outside the hall",
        "Saudi classmate",
        "A classmate you haven't spoken to before sits next to you before the lecture starts.",
        ("Introduce yourself and say where you're from", "Ask about their major or their day", "Suggest studying together"),
        (("اِسْمِي … وَأَنَا مِنْ …", "My name is … and I'm from …"),
         ("مَا تَخَصُّصُ{k}؟", "What's your major?"),
         ("هَلْ نَدْرُسُ مَعًا قَبْلَ الاِخْتِبَارِ؟", "Shall we study together before the exam?"),
         ("تَشَرَّفْتُ بِمَعْرِفَتِ{k}", "Nice to meet you")),
        Person("عَبْدُ الله", "Abdullah", "Abdullah"), Person("لُولْوَة", "Lulwa", "Lulwa"),
        title_prefix=("", ""),
    ),
]

BY_ID = {s.id: s for s in SCENES}


def phrase(text: str, gender: str, scene: Scene) -> str:
    k = "كِ" if gender == "f" else "كَ"
    dr = scene.title_prefix[1 if gender == "f" else 0].replace("الدُّ", "دُ").replace("الأُ", "أُ") or "صَدِيقِي"
    return text.replace("{k}", k).replace("{dr}", dr)
