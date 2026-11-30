export const SPEECH_FAILURE_NOTICE =
  'The written answer is unchanged. Try Hear Again to replay it.';

export type SpeechNoticeAction = { type: 'failed' } | { type: 'clear' };

export function speechNoticeReducer(
  _current: string | null,
  action: SpeechNoticeAction,
): string | null {
  return action.type === 'failed' ? SPEECH_FAILURE_NOTICE : null;
}
