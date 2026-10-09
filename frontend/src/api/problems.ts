// Problems the UI makes up itself, in the API's problem+json shape (03 §5), so the banner shows
// them like any other.
import { messages } from '@/shared/constants/messages';

import type { Problem } from './types';

export const UNREACHABLE: Problem = {
  type: 'urn:ai-tutor:error:unreachable',
  status: 0,
  code: 'UNREACHABLE',
  ...messages.errors.unreachable,
};

export const INTERNAL: Problem = {
  type: 'urn:ai-tutor:error:internal',
  status: 500,
  code: 'INTERNAL',
  ...messages.errors.internal,
};

export const STREAM_CUT: Problem = {
  type: 'urn:ai-tutor:error:stream-cut',
  status: 0,
  code: 'STREAM_CUT',
  ...messages.errors.streamCut,
};
