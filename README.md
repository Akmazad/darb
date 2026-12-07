# Darb · دَرْب

**Spoken Arabic practice for international students and non-Arabic-speaking faculty, built around the situations they actually face at a Saudi university.**

Most non-Arabic speakers at Saudi universities can read a textbook dialogue long before they can get through a real
conversation at the registrar's desk, the HR office or the hospital. Darb closes that gap. You say whether you're a
**student** or a **faculty member**, pick a situation, and talk it through with a Saudi counterpart by voice or keyboard.

| | Situations |
|---|---|
| **Students** (18) | Change a course · Find your exam seat · Ask for more time · Your allowance hasn't arrived · Renew your residence permit · See the doctor · Report a fault in your room · Catch the campus bus · Meet a classmate · Join a student club · Plan a group project · plus everyday ones |
| **Faculty** (23) | Your first lecture · A student disputes a mark · A phone in the exam · The projector won't work · Request annual leave · Renew your contract · Missing allowance on your salary · A timetable clash · Meet a colleague · Apply for a research grant · Exit and re-entry visa · Book a hospital appointment · See the specialist · Insurance approval for a scan · A leak in your flat · Get a parking permit · plus everyday ones |
| **Everyone** | Borrow a book · Order lunch · At the pharmacy · Take a taxi · At the supermarket · Open a bank account · Get a SIM card |

You can filter situations by category (offices and paperwork, class and study, health, people, daily life, getting
around) or search for one, and each is marked easy, everyday or challenging.

While you talk:

- **Missions tick off live.** Each scene has three concrete goals, so you always know what "done" looks like.
- **Quiet corrections in your own language.** Every line you say gets a corrected version and a one-line tip in
  English, French, Urdu, Indonesian, Turkish and 9 other languages.
- **You hear the reply.** The character answers in a Saudi Arabic voice, with optional transliteration and translation.
- **You're never stuck.** Three suggested replies are one tap away.
- **Gender-correct Arabic.** You choose how you want to be addressed. Every verb and pronoun follows that choice, and you
  talk with someone of the same gender, as in Saudi university offices and sections. Faculty are addressed as دُكْتُور / دُكْتُورَة.
- **A review at the end.** You get scores for task, accuracy, vocabulary and fluency, what went well, what to work on
  next, and a phrasebook you can download.

Darb is designed for Challenge 3 of the Imam Mohammad Ibn Saud Islamic University AI Arabic Language Hackathon:
*teaching Arabic to university students who do not speak it*. Darb extends this to the faculty members who teach them.

## It runs on free APIs

| What | Service | Cost |
|---|---|---|
| Conversation and feedback | [Groq](https://console.groq.com) (`gpt-oss-120b`, with automatic fallback to other hosted models) | Free tier, no card |
| Speech to text | Groq Whisper large v3 | Free tier |
| Saudi Arabic voice | Groq `canopylabs/orpheus-arabic-saudi` | Free tier |
| Backup model (optional) | Google Gemini Flash via AI Studio | Free tier |

If a model is rate-limited, Darb moves to the next one, then to Gemini if you added a Gemini key. If the voice model is
unavailable, the browser's own Arabic voice reads the reply.

## Run it locally

```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```

Get a free key at <https://console.groq.com/keys>. Either paste it in the app under **Model & keys**, or put it in
`.streamlit/secrets.toml`. Use `.streamlit/secrets.toml.example` as the template.

> The first time you use the Saudi voice model, Groq may ask you to accept its terms in the console. Until you do,
> Darb uses the browser voice.

## Put it online (Streamlit Community Cloud, free)

1. Push this folder to a GitHub repository.
2. Go to <https://share.streamlit.io>, choose **Create app**, and select the repo with `streamlit_app.py` as the entry file.
3. Under **Advanced settings → Secrets**, add:
   ```toml
   GROQ_API_KEY = "gsk_..."
   # GEMINI_API_KEY = "..."   # optional backup
   ```
4. Deploy. Visitors can start straight away without a key of their own.

## Project layout

```
streamlit_app.py      the views: who's practising, choose a situation, talk, review
core/llm.py           provider chain, structured output, speech in and out
core/coach.py         prompts, schemas, conversation state
core/scenes.py        the situations, for students, faculty or both
assets/style.css      the visual design
tests/                unit and end-to-end tests (no network needed)
```

## Tests

```bash
pip install pytest
pytest
```

The UI tests run the whole app with a fake model: choosing student or faculty, filtering and searching situations,
starting a scene, talking by text and by suggestion, finishing and reviewing, retrying after an error, and changing the
display options.

## Adding a situation

Add a `Scene` to `core/scenes.py`. Set who it's for (`student`, `faculty` or `all`), a category and a level from 1 to 3. Then give
it a title, the setting, three missions, four helpful phrases, and a male and a female character. In a phrase, write
`{k}` where the second-person suffix changes with gender (كَ / كِ), or `{masculine|feminine}` for any other word that changes.
