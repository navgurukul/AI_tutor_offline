import { useCallback, useEffect } from 'react';
import { cancelSpeech, prefetchPrompts, speakText, unlockAudio } from '../utils/ttsHelper';

/**
 * Hook for tutor speech prompts and speech bubbles.
 * Uses the exact same Piper Indian English backend TTS and Web Audio player as the chat page.
 */
export function useSay() {
  useEffect(() => {
    // Prefetch audio for common profile prompts for instant playback
    prefetchPrompts();

    // Unlock Web Audio on the first user interaction
    const unlock = () => {
      unlockAudio();
      window.removeEventListener('pointerdown', unlock);
      window.removeEventListener('keydown', unlock);
    };

    window.addEventListener('pointerdown', unlock, { passive: true });
    window.addEventListener('keydown', unlock, { passive: true });

    return () => {
      cancelSpeech();
      window.removeEventListener('pointerdown', unlock);
      window.removeEventListener('keydown', unlock);
    };
  }, []);

  return useCallback((text: string, rate = 1) => {
    void speakText(text, { rate });
  }, []);
}

export default useSay;
