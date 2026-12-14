#!/usr/bin/env bash
# End-to-end check of a running AI Tutor: Ollama, profiles, the class's library, and one real
# question asked from a temporary profile, which is always deleted afterwards.
# Usage: smoke.sh [CLASS 8-12] [QUESTION]
set -uo pipefail

class="${1:-10}"
question="${2:-Why did Gandhiji start the Salt March?}"
api="http://127.0.0.1:8000"
json() { python3 -I -c "import json,sys; d=json.load(sys.stdin); $1"; }

echo "== Ollama"
curl -fsS --max-time 5 http://127.0.0.1:11434/api/tags \
  | json "print('   models:', ', '.join(m['name'] for m in d['models']) or 'NONE')" \
  || { echo "   not answering on :11434"; exit 1; }

echo "== Backend"
curl -fsS --max-time 5 "$api/api/v2/profiles" \
  | json "
ps = d['profiles']
print('   profiles:', ', '.join(f\"{p['name']} (Class {p['class_level']})\" for p in ps) or 'none')
low = [p['name'] for p in ps if p['class_level'] < 8]
if low: print('   note: the library holds Classes 8-12 only; these profiles get answers without sources:', ', '.join(low))
" || { echo "   not answering on :8000"; exit 1; }
curl -fsS --max-time 10 "$api/api/v1/library/books?grade=$class" \
  | json "b = d.get('books', d) if isinstance(d, dict) else d; print(f'   Class $class library: {len(b)} books (chapters)')"

echo "== Question (temporary Class $class profile)"
profile=$(curl -fsS -X POST "$api/api/v2/profiles" -H 'content-type: application/json' \
  -d "{\"name\":\"Run check (temp)\",\"class_level\":$class,\"avatar\":\"owl\"}" \
  | json "print(d['profile_id'])") || { echo "   could not create a profile"; exit 1; }
cleanup() { curl -fsS -X DELETE "$api/api/v2/profiles/$profile" >/dev/null && echo "   temporary profile deleted"; }
trap cleanup EXIT

body=$(python3 -I -c 'import json,sys; print(json.dumps({"question": sys.argv[1], "input_mode": "text", "subject": None}))' "$question")
curl -sS --max-time 180 -X POST "$api/api/v2/profiles/$profile/turns" \
  -H 'content-type: application/json' -H 'accept: application/json' -d "$body" \
  | json "
print('   Q:', d.get('question'))
print('   status:', d.get('status'), '| error:', d.get('error_code') or d.get('code') or 'none')
answer = (d.get('answer') or '').replace('\n', ' ')
print('   A:', answer[:400] + ('...' if len(answer) > 400 else ''))
src = d.get('sources') or []
for s in src: print(f\"   source: {s['title']} · p.{s['page_start']} · distance {s['distance']:.3f}\")
if not src: print('   source: NONE (nothing in the library came close enough)')
t = d.get('timings') or {}
if t: print(f\"   timings: retrieval {t.get('retrieval_ms')} ms, first token {t.get('ttft_ms')} ms, total {t.get('total_ms')} ms\")
sys.exit(0 if d.get('status') == 'completed' else 1)
"
