# folk for canvas

A local macOS agent that watches your UCSD Canvas account and texts you
proactive, [folk](https://folk.com)-style updates over iMessage — new grades,
new assignments, deadlines closing in, and announcements.

folk lives in your texts but can't connect to Canvas. This is the missing piece.

## Setup (5 steps)

1. **Configure:** `cp .env.example .env` and fill in `ANTHROPIC_API_KEY` and `MY_PHONE`.
2. **Install:** `pip install -r requirements.txt`
3. **Get your Canvas cookie.** UCSD disabled self-service tokens, so authenticate with the
   `canvas_session` cookie. Easiest: `pip install browser_cookie3 && python get_cookie.py`
   (reads it from Chrome, approve the one-time Keychain prompt). Or copy it by hand from DevTools →
   Application → Cookies → canvas.ucsd.edu into `CANVAS_COOKIE` in `.env`. (Tokens still work via
   `CANVAS_TOKEN` if your school allows them.)
4. **Try it dry:** `python main.py --dry-run` (prints your real courses + would-be texts, sends nothing).
5. **Run it live:** `python main.py --loop` (polls every 15 min and texts you when something happens).

## Modes

| Command | What it does |
|---|---|
| `python main.py --dry-run` | Pull real Canvas, print your courses and any would-be texts. No sends. |
| `python main.py --demo` | Send 3 fake folk-voice texts (grade / 24h deadline / announcement) to your iMessage — for recording a demo without waiting on real Canvas activity. |
| `python main.py` | Run once: pull, diff against saved state, text real updates. |
| `python main.py --loop` | Same, every 15 minutes. |
| `python main.py --chat` | **Two-way** — reads your incoming iMessages and answers questions about your real Canvas (grades, deadlines). Needs Full Disk Access (see below). |
| `python main.py --accounts` | List the iMessage accounts signed in to Messages, for setting `IMESSAGE_FROM`. |

Combine flags, e.g. `python main.py --demo --dry-run` to preview the demo texts.

## Ask folk about your Canvas (two-way)

`python main.py --chat` turns folk into something you can text back:

> **you:** what did i get on my attendance grade for vis 11?
> **folk:** you got 12/16 on attendance + participation in vis 11. that's 75%, so a lil room to improve there. want me to check what's coming up in that class?

It watches your Messages database for your incoming texts, and Claude answers each
one by calling tools against the live Canvas API (list courses → pull grades → check
deadlines), then replies in folk's voice.

**One-time setup:** reading incoming messages needs **Full Disk Access** —
System Settings → Privacy & Security → **Full Disk Access** → enable your terminal
(Terminal / iTerm), quit & reopen it, then run `python main.py --chat`.

By default it assumes you're texting your **own** number (self-thread). If a different
person/number texts the agent, set `CHAT_INBOUND_FROM_ME=0` in `.env`. Use
`python main.py --chat --dry-run` to see answers printed without sending.

### Giving folk its own identity (clean bubbles)

Texting your own number is a **self-thread**, and macOS renders every message there
twice — your blue sent copy *and* the grey copy delivered back to you. That applies to
folk's replies too, so both sides appear duplicated. It's cosmetic (the agent is
answering exactly once), but it reads badly in a demo.

The fix is to let the agent send as a *different* Apple ID than the one you text from:

1. Sign a **second Apple ID** into Messages on this Mac (Messages → Settings → iMessage).
2. `python main.py --accounts` — lists the signed-in accounts; copy the agent's address.
3. In `.env`: set `IMESSAGE_FROM` to that address, `MY_PHONE` to your real phone number,
   and `CHAT_INBOUND_FROM_ME=0`.
4. Text the agent from your **iPhone** and record there: your messages blue, folk's grey,
   no duplicates.

With a single Apple ID signed in, leave `IMESSAGE_FROM` empty — the agent uses it.

## How it works

- **canvas.py** — REST client (Bearer or cookie auth, Link-header pagination).
- **store.py** — SQLite state (`folk.db`): courses, assignments, submissions, announcements, sent-message hashes.
- **diff.py** — compares a fresh pull to saved state, emitting typed events: `NEW_GRADE`, `NEW_ASSIGNMENT`, `DEADLINE_SOON` (48h then 24h, once each), `NEW_ANNOUNCEMENT`.
- **brain.py** — one Claude call (`claude-sonnet-4-6`) per event turns it into a folk-voice text.
- **notify.py** — delivers via AppleScript/osascript to the Messages app.
- **agent.py** — the two-way agent: Claude with Canvas tools (list courses, grades, deadlines) answers your texted questions.
- **inbox.py** — reads your incoming iMessages from the Messages database (`chat.db`).

**First run** seeds state silently and sends a single "connected to canvas…" text
— it will not spam you for everything already in your account. Real updates fire
from the second run onward, and every event is deduped so you never get the same
text twice.

## Refreshing the cookie

The `canvas_session` cookie expires ~24h. When you get the "cookie expired" 401, just re-run:

```
python get_cookie.py                 # from Chrome (default)
python get_cookie.py --browser brave # or brave / edge / chromium / firefox / safari / opera
```

It pulls a fresh cookie from your browser and rewrites `CANVAS_COOKIE` in `.env` for you.
(Needs `pip install browser_cookie3`; not required by the core agent.)

## Notes

- The first `--demo` or live send may prompt macOS for **Automation** permission
  for your terminal to control Messages (System Settings > Privacy & Security > Automation). Approve it once.
- Run the diff logic checks with `python test_diff.py`.
