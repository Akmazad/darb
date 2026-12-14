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

**Can't find your situation?** Describe it in a sentence ("ask the dean's office to fund my trip to a conference") and Darb
builds it on the spot, with a setting, a Saudi counterpart, three missions and helpful phrases. Then you practise it like any
other. Your own situations are saved to your account.

## Accounts and your learning journey

Sign in with a username and password, with Google if you set it up (below), or try Darb as a guest. Signed-in learners
keep their profile, their own situations and their full history. Every finished conversation earns points:

| For | Points |
|---|---|
| Each mission done | 10 |
| Every mission in the situation | +10 |
| Review score | score ÷ 5 (up to 20) |
| A situation you haven't done before | +15 |
| Speaking with the microphone | 2 per line, up to 10 |
| Your own situation | +5 |
| First practice of the day | +5 |

Points lead through six ranks: Newcomer (مُسْتَجِدّ), Explorer (مُسْتَكْشِف), Speaker (مُتَحَدِّث), Conversationalist (مُحَاوِر),
Fluent (طَلِق) and Ambassador (سَفِير). There are 16 badges, including Mission complete, High marks, Spoke up,
Three days running, A week of Arabic, Scene writer, and one for each category. **My journey** shows points, rank,
day streak, badges and history. Passwords are stored only as salted PBKDF2 hashes.

While you talk:

- **Missions tick off live.** Each scene has three concrete goals, so you always know what "done" looks like.
- **Quiet corrections in your own language.** Every line you say gets a corrected version and a one-line tip in
  English, French, Urdu, Indonesian, Turkish and 9 other languages.
- **You hear the reply.** The character answers in a Saudi Arabic voice, with optional transliteration and translation.
- **You're never stuck.** Three suggested replies are one tap away. A separate request writes them from your side of
  the situation, so a lecturer is offered a lecturer's lines, never the student's.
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

Groq's free tier limits each key, per model, to about 8,000 tokens a minute and (at the time of writing) 100 requests
a day. Darb spreads each turn over three models so that the conversation's model is spent only on the conversation:

| Job | Groq model | Requests per turn |
|---|---|---|
| The other person's reply, feedback, missions | `openai/gpt-oss-120b` | 1 (2 if it has to be corrected) |
| Your three suggested replies | `qwen/qwen3.8-27b` | 1 |
| "Whose line is this?" check on the suggestions | `openai/gpt-oss-20b` | 1 |

That is about 100 turns a day for one key: plenty for one learner, not for a public deployment shared by a class. When
Groq asks Darb to wait 30 seconds or less, Darb waits for the better model (suggested replies never wait: they move to
the next model, or are skipped that turn). Beyond that it moves to the next model, then to Gemini. **For a public
deployment, add a free `GEMINI_API_KEY` as well.** If the voice model is unavailable, the browser's own Arabic voice
reads the reply.

## Run it locally

```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```

Get a free key at <https://console.groq.com/keys>. Either paste it in the app under **Model & keys**, or put it in
`.streamlit/secrets.toml`. Use `.streamlit/secrets.toml.example` as the template.

> **Switch on the Saudi voice once.** Groq asks the admin of each account to accept the terms of the
> `canopylabs/orpheus-arabic-saudi` model before it will speak. Open
> <https://console.groq.com/playground?model=canopylabs%2Forpheus-arabic-saudi> while signed in, accept, and you're done.
> Until then Darb says so under the reply, stops asking Groq for that key, and reads replies with your browser's Arabic
> voice instead. Microsoft Edge has good Arabic voices built in. Some desktop browsers have none.

## Put it online (Streamlit Community Cloud, free)

1. Push this folder to a GitHub repository.
2. Go to <https://share.streamlit.io>, choose **Create app**, and select the repo with `streamlit_app.py` as the entry file.
3. Under **Advanced settings → Secrets**, add:
   ```toml
   GROQ_API_KEY = "gsk_..."
   # GEMINI_API_KEY = "..."   # optional backup
   ```
4. Deploy. Visitors can start straight away without a key of their own.

### Keep accounts across restarts (free Supabase database)

Without a database setting, Darb saves accounts to a local SQLite file (`data/darb.db`). That works on your own
machine, but on Streamlit Community Cloud the file is wiped whenever the app restarts. For a deployment that keeps
everyone's progress:

1. Create a free project at <https://supabase.com>. In **SQL Editor**, run:
   ```sql
   create table users (
     username text primary key, display text, salt text, pw_hash text, created text,
     profile text default '{}', custom text default '{}');
   create table attempts (
     id bigint generated always as identity primary key, username text references users(username),
     scene_id text, title text, category text, custom int, missions_done int, missions_total int,
     overall int, points int, spoken int, turns int, words int, created text);
   create index attempts_user on attempts(username);
   alter table users enable row level security;
   alter table attempts enable row level security;
   ```
   Row level security with no policies blocks public access. Darb connects with the service-role key, which bypasses
   it and stays on the server.
2. Add to your Streamlit secrets:
   ```toml
   SUPABASE_URL = "https://<project>.supabase.co"
   SUPABASE_KEY = "<service_role key from Project Settings → API>"
   ```

### Optional: "Continue with Google"

Darb uses Streamlit's built-in sign-in. Create an OAuth client in the Google Cloud console with the redirect URI
`https://<your-app>.streamlit.app/oauth2callback`. Then add to your secrets:

```toml
[auth]
redirect_uri = "https://<your-app>.streamlit.app/oauth2callback"
cookie_secret = "<a long random string>"
client_id = "<from Google>"
client_secret = "<from Google>"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
```

The Google button appears only once this is set.

## Project layout

```
streamlit_app.py      the views: who's practising, choose a situation, talk, review
core/llm.py           provider chain, structured output, speech in and out
core/coach.py         prompts, schemas, conversation state
core/scenes.py        the situations, for students, faculty or both, and the builder for your own
core/journey.py       points, ranks, badges and streaks
core/store.py         accounts and history: SQLite or Supabase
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
display options. They also cover creating an account, signing out and back in with your progress restored, and
building your own situation. They also cover recovery paths: an opening line or a suggestion that fails and is sent
again, an empty model reply, a voice model that needs its terms accepted, and saved data that is damaged. Unit tests
cover points, badges, streaks, both storage back ends (including a database that can't be written or a reply that
isn't JSON) and the speech fallback.

## Adding a situation

Add a `Scene` to `core/scenes.py`. Set who it's for (`student`, `faculty` or `all`), a category and a level from 1 to 3. Then give
it a title, the setting, three missions, four helpful phrases, and a male and a female character. In a phrase, write
`{k}` where the second-person suffix changes with gender (كَ / كِ), or `{masculine|feminine}` for any other word that changes.
