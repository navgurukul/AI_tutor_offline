// From what the API keeps to what the chat screen shows.
import type { Session, Turn } from '@/api/types';

import type { ChatSummary, Exchange } from './chatTypes';
import { chatMessages } from './messages';

/** A saved turn as an exchange on screen. A turn still streaming when the backend stopped never
 * finished, so it shows as stopped. */
export function toExchange(turn: Turn): Exchange {
  return {
    question: turn.question,
    answer: turn.answer ?? '',
    sources: turn.sources,
    status:
      turn.status === 'completed' ? 'done' : turn.status === 'failed' ? 'failed' : 'stopped',
  };
}

/** A chat in the sidebar, named by its first question on one line. */
export function toSummary(session: Session): ChatSummary {
  const title = (session.preview ?? '').replace(/\s+/g, ' ').trim();
  return { id: session.session_id, title: title || chatMessages.sidebar.untitled };
}
