# TTS normalization quality gate

`normalization_corpus.json` is the regression source of truth for known
normalization cases. Each case has a stable `id`, a category, the original
input, and the expected text sent to the synthesis provider. The test calls
`TtsService.synthesize()` and asserts on the provider's captured input, so it
covers the same normalization path used before Piper.

## Adding a rule or regression

1. Add a focused normalization rule to the existing speech normalization layer
   (`math_speech.py` for math, units, and numeric expressions; `tts.py` for
   Markdown and speech input cleanup). Keep context-sensitive behavior in the
   appropriate existing stage rather than adding a second normalizer.
2. Add a corpus record with a unique stable ID, category, original input, and
   expected final Piper text. Add a historical regression case whenever a
   previously observed failure is fixed.
3. Run the focused corpus test and the complete quality gate below. Review
   unexpected changes to existing corpus outputs instead of rewriting expected
   text to hide a regression.

## Repeatable command

From the repository root:

```sh
backend/tools/validate_tts_quality.sh
```

The command always runs the normalizer, corpus, and Piper API tests. When local
SPICOR model files are present it also synthesizes audio through the real
provider. If the local Canary ASR assets are present, it runs the existing
Piper-to-ASR smoke test and prints/asserts the recognized utterance. Those
model checks may be skipped by pytest when their runtime dependencies are not
installed; pytest reports such skips explicitly. The command never downloads
assets and reports missing files explicitly.

For fast iteration, from `backend/` run:

```sh
PYTHONPATH=src .venv/bin/python -m pytest \
  src/ai_tutor/speech/tests/test_tts_quality_corpus.py -q
```

The corpus validates exact normalized provider input, not pronunciation or
word-level timestamps. The optional audio/ASR checks provide a repeatable
smoke test; ASR wording can vary and does not replace listening review.
