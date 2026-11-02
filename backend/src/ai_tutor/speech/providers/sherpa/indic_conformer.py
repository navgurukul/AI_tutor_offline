"""AI4Bharat IndicConformer on sherpa-onnx: Hindi, in the live stream of offline.py.

It takes a dictation when Chrome's Hindi pack is not ready (ADR-0013), which most students never
need, so it loads with the first such dictation instead of with the app.
"""

from __future__ import annotations

from typing import Any

from ai_tutor.speech.providers.sherpa.config import IndicConformerSttConfig
from ai_tutor.speech.providers.sherpa.offline import OfflineSpeechToText


class IndicConformerSpeechToText(OfflineSpeechToText):
    config: IndicConformerSttConfig
    # On 100 Common Voice clips of real Hindi speakers, through this stream: 20.3% word error rate
    # with no padding, 14.0% at 100 ms, 13.3% at 200 ms and 14.6% at Canary's 500 ms. The model
    # normalizes each clip by its own mean and spread, so too much silence skews them.
    padding_ms = 200
    preload = False

    def _create_recognizer(self) -> Any:
        import sherpa_onnx

        return sherpa_onnx.OfflineRecognizer.from_nemo_ctc(
            model=str(self.config.model),
            tokens=str(self.config.tokens),
            num_threads=self.config.threads,
            provider="cpu",
        )
