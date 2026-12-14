---
name: run-app
description: Launch, drive and stop the Offline AI Tutor locally (Ollama, the tutor-api backend on :8000, the Vite UI on :5173 in a borderless Chrome window) through scripts/start.sh, then prove it works by asking the tutor a real question and screenshotting the UI. Use this whenever the user says "run app", "start/launch/open the app", "start the tutor", "try it in the real app", "is the backend up", "ask the tutor something end to end", "take a screenshot of the UI" or "stop the app", even if they don't say which part to start.
---

# Run the Offline AI Tutor

The repo's own launcher, `scripts/start.sh`, starts three things in order:
1. **Ollama:** only if `:11434` isn't already answering.
2. **The backend:** on `:8000`, only if it isn't already up. The first start loads the speech and embedding models, so give it up to 2 minutes.
3. **The UI:** Vite on `:5173`. On macOS and Windows with Chrome, it opens in its own borderless Chrome window. Without Chrome, it opens in the default browser.

Let `start.sh` do the work rather than starting the pieces by hand. It already reuses running services and tears down only what it started. The helper scripts in `scripts/` cover what it doesn't do: waiting for readiness, an end-to-end check, a screenshot and stopping.

Run every command from the repo root.

## 1. Look before launching

```bash
lsof -iTCP -sTCP:LISTEN -P | grep -E ':(8000|5173|11434) '
```

- **Nothing listening:** launch (step 2).
- **The app is already up** (8000 and 5173 both answer): don't start a second copy. Go straight to step 3.
- **Only 5173 is taken:** `start.sh` will refuse to start, because Vite needs that port. Find out who owns it (`lsof -iTCP:5173 -sTCP:LISTEN`) before doing anything else. Another Claude session or the user may be running `pnpm dev` or `uvicorn --reload` against the same database. Stop only processes you started; for anything else, ask.

## 2. Launch

`start.sh` runs in the foreground until stopped, so run it in the background with the Bash tool (`run_in_background: true`), sending its output to a log:

```bash
./scripts/start.sh > backend/logs/start-app.log 2>&1
```

Then wait until it reports ready or failed:

```bash
.claude/skills/run-app/scripts/wait_ready.sh          # default log: backend/logs/start-app.log
```

It exits 0 once the UI is up, and non-zero with the tail of the log if a step failed. Common failures:
- **"Run ./scripts/setup.sh first":** dependencies aren't installed. Running `./scripts/setup.sh` downloads packages and models, so tell the user before you run it.
- **"did not start in N s":** read the log it names: `backend/logs/start-backend.log` or `backend/logs/ollama.log`. A backend that can't find `model.safetensors` (the E5 embedding model) or the chat model fails here. The README's "Installing the backend" section covers both.
- **"Port 5173 is already in use":** see step 1.

## 3. Drive it

A launched app isn't proven until it has answered something. Run the end-to-end check:

```bash
.claude/skills/run-app/scripts/smoke.sh                         # Class 10, Salt March question
.claude/skills/run-app/scripts/smoke.sh 12 "What is Ohm's law?" # any class 8-12 and question
```

The check:
1. Confirms Ollama has a model.
2. Lists the user's profiles and how many textbook chapters the library holds for the class.
3. Creates a temporary profile and asks the question the way the UI does (a new chat, any subject).
4. Prints the answer, cited pages and timings.
5. Deletes the temporary profile, even if the question fails.

The temporary profile exists so the check doesn't leave a stray chat in the user's own profile.

A healthy result is a `completed` answer that cites at least one textbook page. Total time is a few seconds, with the first words in under a second after warm-up. A `completed` answer with **no sources** means the search found nothing close enough. Common causes:
- The library holds no books for that class. The library only accepts Classes 8–12, while profiles can be set to Class 6–12, so a Class 6–7 student always gets answers without sources.
- The question is phrased too differently from the book. The dev profile's cutoff is `max_distance = 0.17`.

Then look at the UI:

```bash
node .claude/skills/run-app/scripts/screenshot.mjs /tmp/ai-tutor.png   # default URL http://127.0.0.1:5173/
```

The script drives the installed Google Chrome through the frontend's Playwright, so no browser download is needed. **Read the PNG and look at it.** The welcome page says "Ask anything from your books." A blank or error page is a failed launch, even if the servers answer. The script also prints any JavaScript errors from the page.

Report to the user:
- what is running and where (the UI is at http://127.0.0.1:5173/ and their Chrome window should be open)
- the smoke result: answer excerpt, cited chapter and page, timings
- anything odd, such as a Class 6–7 profile or no sources

## 4. Stop

Ctrl+C can't reach a backgrounded launcher, so use:

```bash
.claude/skills/run-app/scripts/stop.sh
```

It sends SIGTERM to the launcher. The Chrome window and Vite close, then `start.sh`'s exit trap stops the Ollama and backend processes that it started. Services that were already running before launch are left alone, which is intended. The script then confirms which ports are still listening.

Two things that look like errors but aren't:
- **The launch task "fails":** the backgrounded `start.sh` task reports exit 143 (SIGTERM) or 1. That's normal for a stop.
- **A `kill EPERM` stack trace:** on macOS, the log sometimes ends with one from `frontend/scripts/dev-borderless.mjs`. It comes from a process-group kill hitting processes that have already exited. It's harmless as long as `stop.sh` reports the ports free.

## Notes

- New chats search every subject in the student's class (the frontend sends `subject: null`), so the smoke check does the same.
- The backend's request log is `backend/logs/backend.log`. `frontend/public/log-viewer.html` shows each turn's latency, if the user asks where the time went.
- To run the installed app's start command against a checkout, use `PACKAGED=1 WEB_DIR=../frontend/dist uv run python -m ai_tutor.api.serve` from `backend/`. It serves the UI and API together on :8756 (see README, "Windows test installer"). This skill covers the development setup.
