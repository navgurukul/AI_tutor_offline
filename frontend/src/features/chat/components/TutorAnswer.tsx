import { LoaderCircle } from 'lucide-react';

import styles from '@/styles/chat.module.css';

import type { Exchange } from '../chatTypes';
import { chatMessages } from '../messages';
import { SourceList } from './SourceList';

/** No bubble: the answer is the page. */
export function TutorAnswer({ exchange }: { exchange: Exchange }) {
  const { answer, sources, status } = exchange;
  const note = noteFor(exchange);
  return (
    <article
      className={styles.answer}
      aria-label={chatMessages.answer}
      aria-busy={status === 'waiting' || status === 'streaming'}
    >
      {status === 'waiting' && (
        <p className={`text-sm ${styles.thinking}`}>
          <LoaderCircle aria-hidden="true" />
          {chatMessages.thinking}
        </p>
      )}
      {answer && (
        <p className={`text weight-medium ${styles.body}`}>
          {answer}
          {status === 'streaming' && <span className={styles.caret} aria-hidden="true" />}
        </p>
      )}
      {note && (
        <p className={`text-sm ${status === 'failed' ? styles.failed : styles.note}`}>{note}</p>
      )}
      {sources && sources.length > 0 && <SourceList sources={sources} />}
    </article>
  );
}

function noteFor({ status, sources }: Exchange): string | null {
  switch (status) {
    case 'done':
      // The prompt keeps the model to the textbook, so with no passages it declines (02 §5).
      return sources?.length === 0 ? chatMessages.notes.notInTextbooks : null;
    case 'stopped':
      return chatMessages.notes.stopped;
    case 'failed':
      return chatMessages.notes.failed;
    default:
      return null;
  }
}
