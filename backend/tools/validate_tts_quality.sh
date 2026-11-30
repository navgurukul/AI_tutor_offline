#!/usr/bin/env bash
set -euo pipefail

backend_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$backend_dir"

python_bin="${PYTHON_BIN:-.venv/bin/python}"
if [[ ! -x "$python_bin" ]]; then
  echo "Python environment not found at $python_bin; set PYTHON_BIN to the backend interpreter." >&2
  exit 2
fi

export PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}"
"$python_bin" -m pytest src/ai_tutor/speech/tests/test_tts.py \
  src/ai_tutor/speech/tests/test_tts_quality_corpus.py \
  src/ai_tutor/speech/tests/test_piper_api.py -q

piper_model="models/tts-spicor/model.onnx"
piper_config="models/tts-spicor/model.onnx.json"
canary_dir="models/stt/canary-180m-flash-int8"
if [[ -f "$piper_model" && -f "$piper_config" ]]; then
  echo "Running real SPICOR synthesis validation with local model assets."
  AI_TUTOR_RUN_PIPER_INTEGRATION=1 "$python_bin" -m pytest \
    src/ai_tutor/speech/tests/test_piper_real_model.py -q

  if [[ -f "$canary_dir/encoder.int8.onnx" && -f "$canary_dir/decoder.int8.onnx" \
      && -f "$canary_dir/tokens.txt" && -f "$canary_dir/silero_vad.onnx" ]]; then
    echo "Running local Piper-to-Canary audio recognition smoke validation."
    "$python_bin" -m pytest \
      src/ai_tutor/speech/providers/sherpa/tests/test_canary_model.py -q
  else
    echo "ASR review skipped: local Canary assets are incomplete."
  fi
else
  echo "Real audio validation skipped: local SPICOR model/config assets are unavailable."
fi
