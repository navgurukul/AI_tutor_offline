import { describe, expect, it } from 'vitest';
import { SPEECH_FAILURE_NOTICE, speechNoticeReducer } from './speechNotice';

describe('speech notice', () => {
  it('shows a failure notice and clears it when playback is retried', () => {
    const failed = speechNoticeReducer(null, { type: 'failed' });

    expect(failed).toBe(SPEECH_FAILURE_NOTICE);
    expect(speechNoticeReducer(failed, { type: 'clear' })).toBeNull();
  });
});
