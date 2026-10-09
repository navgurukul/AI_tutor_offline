import { useLayoutEffect, useRef } from 'react';

import type { Profile } from '@/api/types';
import { Banner } from '@/shared/components/Banner';
import styles from '@/styles/chat.module.css';

import type { Exchange } from '../chatTypes';
import { FOLLOW_LATEST_PX } from '../constants';
import { useTurn } from '../hooks/useTurn';
import { EmptyState } from './EmptyState';
import { MessageComposer } from './MessageComposer';
import { MessageList } from './MessageList';

interface ConversationProps {
  profile: Profile;
  /** The class and subject as students say it, such as "Class 10 Science". */
  profileName: string;
  /** What the chat already holds when it opens. Empty for a new chat. */
  earlier: Exchange[];
}

/** One chat: the greeting and text box when it's empty, or its messages with the box docked under. */
export function Conversation({ profile, profileName, earlier }: ConversationProps) {
  const { phase, exchanges, error, ask, stop, dismissError } = useTurn(profile, earlier);

  const scroller = useRef<HTMLDivElement>(null);
  const followLatest = useRef(true);

  // Keeps the newest words in view as the answer streams, unless the student scrolled up to read.
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el && followLatest.current) el.scrollTop = el.scrollHeight;
  }, [exchanges]);

  function onScroll() {
    const el = scroller.current;
    if (el) followLatest.current = el.scrollHeight - el.scrollTop - el.clientHeight < FOLLOW_LATEST_PX;
  }

  function onAsk(question: string) {
    followLatest.current = true;
    void ask(question);
  }

  const composer = <MessageComposer busy={phase !== 'idle'} onAsk={onAsk} onStop={stop} />;

  if (exchanges.length === 0) return <EmptyState book={profileName}>{composer}</EmptyState>;

  return (
    <>
      <h1 className="visually-hidden">{profileName}</h1>
      <div className={styles.scroller} ref={scroller} onScroll={onScroll}>
        <div className={styles.column}>
          <MessageList exchanges={exchanges} />
        </div>
      </div>
      <div className={styles.dock}>
        <div className={styles.column}>
          {error && <Banner problem={error} onDismiss={dismissError} />}
          {composer}
        </div>
      </div>
    </>
  );
}
