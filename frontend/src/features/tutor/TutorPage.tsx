import { useLayoutEffect, useRef } from 'react';

import type { Profile } from '@/api/types';
import { Banner } from '@/components/Banner';
import { Button } from '@/components/Button';
import { PlusIcon } from '@/components/icons';
import { Logo } from '@/components/Logo';

import { AnswerBubble, QuestionBubble } from './ChatBubble';
import { Composer } from './Composer';
import { FOLLOW_LATEST_PX } from './constants';
import { EmptyState } from './EmptyState';
import { tutorMessages } from './messages';
import { useTurn } from './useTurn';
import './tutor.css';

interface TutorPageProps {
  profile: Profile;
  /** The class and subject as students say it, such as "Class 10 Science". */
  profileName: string;
  onNewChat: () => void;
}

export function TutorPage({ profile, profileName, onNewChat }: TutorPageProps) {
  const { phase, exchanges, error, ask, stop, dismissError } = useTurn(profile);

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

  return (
    <div className="tutor">
      <header className="tutor-header">
        <Logo />
        <h1 className="visually-hidden">{profileName}</h1>
        <div className="tutor-header-actions">
          <span className="profile-badge">{profileName}</span>
          <Button variant="secondary" onClick={onNewChat}>
            <PlusIcon /> <span className="button-label">{tutorMessages.newChat}</span>
          </Button>
        </div>
      </header>

      <div className="tutor-scroll" ref={scroller} onScroll={onScroll}>
        <div className="tutor-column">
          {exchanges.length === 0 ? (
            <EmptyState book={profileName} />
          ) : (
            <div className="conversation" role="log" aria-label={tutorMessages.conversation}>
              {exchanges.map((exchange, index) => (
                <div key={index} className="exchange">
                  <QuestionBubble text={exchange.question} />
                  <AnswerBubble exchange={exchange} />
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <footer className="tutor-footer">
        <div className="tutor-footer-inner">
          {error && <Banner problem={error} onDismiss={dismissError} />}
          <Composer busy={phase !== 'idle'} onAsk={onAsk} onStop={stop} />
          <p className="composer-hint">{tutorMessages.composer.hint}</p>
        </div>
      </footer>
    </div>
  );
}
