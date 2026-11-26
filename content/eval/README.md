# Evals: Ollama against DeepSeek

`llm/compare_models.py` asks the tutor the 10 questions in `golden/compare_golden.jsonl` (simple,
conceptual, numerical, multi-hop, a follow-up; Class 8, 9 and 12 science) and scores each answer
with DeepEval. Run it once per model setup, against a backend started for that setup, then
`llm/compare_report.py` puts the runs side by side.

- **Through the tutor's API**, so each model reads its own prompt (`poc-v1` for Ollama,
  `deepseek-v1` for DeepSeek) and its own textbook passages, as in the app.
- **The judge is Claude Code** (`llm/claude_judge.py`), signed in with the claude.ai
  subscription: no API key, nothing billed; the calls count against the plan's usage limits.
  About 10 judge calls a question, 100 a run, 8–10 minutes.
- **Scores:** Correctness (required facts, numbers and units), AnswersQuestion, GradeFit,
  Faithfulness (nothing contradicting the passages), SourceRecall (golden page retrieved). And
  the backend's time to the first word (TTFT) and to the end.
- `--expect` checks which model wrote each answer. A DeepSeek run's answer that came from Ollama
  (the hybrid model's fallback) is marked and not scored.

DeepSeek runs use DeepSeek tokens: 10 questions, plus one earlier question for the follow-up.

## Once

```bash
cd content/eval
uv sync
```

Ollama running, with `qwen3.5:2b-q4_K_M` pulled. Claude Code signed in with claude.ai
(`claude auth status` says `"authMethod": "claude.ai"`); the VS Code extension's own copy is
found without being on the PATH.

## 1. Ollama

Terminal 1, the eval backend, Ollama only (no key; the online model on a closed port):

```bash
cd backend
env -u AITUTOR_LLM_API_KEY AITUTOR_PROFILE=profiles/dev.toml \
  AITUTOR__CHAT_MODEL__PRIMARY__BASE_URL=http://127.0.0.1:9 \
  AITUTOR_TUTOR_DB_PATH=../content/eval/.data/tutor-compare.db \
  AITUTOR_LOG_DIR=../content/eval/.data/logs-compare BIND_PORT=8765 \
  .venv/bin/python -m ai_tutor.api.serve
```

Terminal 2:

```bash
cd content/eval
uv run python -m llm.compare_models --label ollama --expect ollama
```

Then stop the backend (Ctrl+C).

## 2. DeepSeek, with its own prompt (deepseek-v1)

Terminal 1. The key is read without being shown or kept in the shell's history. The first-word
timeout is raised to 30 s so no answer falls back to Ollama; TTFT is still measured as it is.

```bash
cd backend
read -s "AITUTOR_LLM_API_KEY?DeepSeek key: " && export AITUTOR_LLM_API_KEY   # zsh; bash: read -s -p
AITUTOR_PROFILE=profiles/dev.toml AITUTOR__CHAT_MODEL__FIRST_TOKEN_TIMEOUT_S=30 \
  AITUTOR_TUTOR_DB_PATH=../content/eval/.data/tutor-compare.db \
  AITUTOR_LOG_DIR=../content/eval/.data/logs-compare BIND_PORT=8765 \
  .venv/bin/python -m ai_tutor.api.serve
```

`dev.toml` calls DeepSeek directly, with `thinking = "disabled"` as the gateway does. To time it
through the gateway instead, as a student's laptop is, add
`AITUTOR__CHAT_MODEL__PRIMARY__BASE_URL=https://<project-ref>.supabase.co/functions/v1/tutor-llm`
and use a laptop token as the key:

```bash
curl -s https://<project-ref>.supabase.co/functions/v1/tutor-enroll \
  -d '{"install_id":"eval-mac-0001","label":"Eval Mac"}'      # {"token":"tut_..."}
```

Terminal 2:

```bash
cd content/eval
uv run python -m llm.compare_models --label deepseek-v1 --expect deepseek
```

## 3. DeepSeek, with Ollama's prompt (poc-v1), to see what the new prompt changes

As in 2, with one more setting on the backend's command:
`AITUTOR__PROMPTS__ONLINE__TEMPLATE_SET=poc-v1`. Then:

```bash
uv run python -m llm.compare_models --label deepseek-poc --expect deepseek
```

## 4. Compare

```bash
uv run python -m llm.compare_report --labels ollama deepseek-poc deepseek-v1
uv run python -m llm.compare_report --labels ollama deepseek-v1 --answers          # every answer
uv run python -m llm.compare_report --labels ollama deepseek-v1 --answers --case NUM-003
```

Results are in `results/` (not in Git), one file per run. Useful options of `compare_models`:
`--case NUM-001 MH-002` (some questions), `--judge-model opus` (a stricter judge),
`--no-judge` (answers and timings only, no judge calls), `--quiet` (scores only: each question
and answer is printed by default).

## Reading the numbers

- The same judge for every run is what makes the runs comparable; read its reasons for every
  FAIL (`--answers`): a judge can be wrong too.
- 10 questions is a small sample: a difference of one question is 0.1 on a mean.
- SourceRecall depends on retrieval, not on the model, but DeepSeek reads 4 passages and Ollama 2,
  so a multi-hop question can have its pages for DeepSeek only.
- The reference answers are `"status": "draft"` until a teacher has read them against the pages.

## Tutor behaviour: whole chats, v1 against v2

`llm/tutor_conversations.py` asks the 6 chats in `golden/tutor_conversations.jsonl` turn by turn,
each with its own profile (class, interests, style). It scores every turn for **Interaction**
(the backend picked the right one; read from the backend's `turns-backend.csv`, no judge),
**StepFit** (did what that moment needs) and **TutorBehaviour** (`llm/tutor_rubric.py`: answer
first, simple English, why and an example, at most one next step), and keeps each turn's prompt,
cached prompt and answer tokens. `compare_models` scores TutorBehaviour and keeps the tokens too.
About 2 judge calls a turn, 50 a run.

Start the DeepSeek backend as in step 2, with `AITUTOR__LOGGING__TURN_CSV=true` (on in dev.toml
already) and the template set to compare: `AITUTOR__PROMPTS__ONLINE__TEMPLATE_SET=deepseek-v1`,
then again with `deepseek-v2`. The interaction is picked by code for both; v1 only does not send it.

```bash
uv run python -m llm.tutor_conversations --label deepseek-v1 --expect deepseek
uv run python -m llm.compare_models      --label deepseek-v1 --expect deepseek
# restart the backend with deepseek-v2, then:
uv run python -m llm.tutor_conversations --label deepseek-v2 --expect deepseek
uv run python -m llm.compare_models      --label deepseek-v2 --expect deepseek

uv run python -m llm.tutor_conversations --report deepseek-v1 deepseek-v2
uv run python -m llm.compare_report --labels deepseek-v1 deepseek-v2
```

`EVAL_LOG_DIR` names the backend's log folder when it is not `.data/logs-compare`.
