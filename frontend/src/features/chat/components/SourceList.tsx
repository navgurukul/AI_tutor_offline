import { BookOpen } from 'lucide-react';

import type { Source } from '@/api/types';
import styles from '@/styles/chat.module.css';

import { chatMessages } from '../messages';

/**
 * Where an answer came from. Plain words with a book icon: it leads nowhere, so nothing about it
 * looks like something to press. The chapter and section show on hover.
 */
export function SourceList({ sources }: { sources: Source[] }) {
  const { sources: text } = chatMessages;
  return (
    <ul className={styles.sources} aria-label={text.title}>
      {sources.map((source) => {
        const place = [source.chapter, source.heading].filter(Boolean).join(' › ');
        return (
          <li
            key={`${source.book_id}:${source.page_start}:${source.heading}`}
            className={`text-sm ${styles.source}`}
          >
            <BookOpen aria-hidden="true" />
            <span className={styles.label}>
              {source.title} · {text.pages(source.page_start, source.page_end)}
              {source.library === 'student' && ` · ${text.studentBook}`}
            </span>
            {place && <span className={`caption ${styles.tooltip}`}>{place}</span>}
          </li>
        );
      })}
    </ul>
  );
}
