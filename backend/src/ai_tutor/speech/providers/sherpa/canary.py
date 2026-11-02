"""NeMo Canary-180M-Flash on sherpa-onnx: English, in the live stream of offline.py."""

from __future__ import annotations

from typing import Any

from ai_tutor.speech.providers.sherpa.config import CanarySttConfig
from ai_tutor.speech.providers.sherpa.offline import OfflineSpeechToText


class CanarySpeechToText(OfflineSpeechToText):
    config: CanarySttConfig
    # Canary drops or mishears words at the edges of a clip without it: on 24 noisy Indian-English
    # questions it took the word error rate from 22.8% to 19.8% and Indian names and terms heard
    # right from 20 to 24 of 48. navgurukul/ella_tauri pads its Canary the same way.
    padding_ms = 500

    def _create_recognizer(self) -> Any:
        import sherpa_onnx

        return sherpa_onnx.OfflineRecognizer.from_nemo_canary(
            encoder=str(self.config.encoder),
            decoder=str(self.config.decoder),
            tokens=str(self.config.tokens),
            src_lang="en",
            tgt_lang="en",
            num_threads=self.config.threads,
            provider="cpu",
        )
