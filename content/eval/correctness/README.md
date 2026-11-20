# Correctness check: common Class 9 physics misconceptions (DRAFT)

`misconceptions.jsonl` holds 15 questions students often get wrong, and small models with them:
Newton's third law (action and reaction act on different bodies), falling objects, mass and
weight, inertia, balanced forces, g. For each: what a correct answer must mention (any word of
each group), and red flags, phrases that state the misconception.

`run_check.py` asks the running tutor each question in a temporary profile (deleted after),
the way a student would, and writes `report.md`: each answer, which key ideas it has, and
which red flags it states. The word checks only point a reviewer at answers to read; a teacher
must read every answer before trusting a model with these topics offline.

    cd backend
    uv run python ../content/eval/correctness/run_check.py            # the backend on :8000

It refuses to run while Online is on: automated checks call Ollama only, and DeepSeek is
checked by hand. A flag phrase counts only when it is not denied ("they do not cancel"), and
only in the explanation, not in the practice question at the end.

`report-deepseek.md` is one run that reached DeepSeek by mistake (before the script refused
online runs). On a read of every answer, all 15 were scientifically right; Ollama 2B is not
measured yet.
