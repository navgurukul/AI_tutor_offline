import { Square } from 'lucide-react';
import { useLayoutEffect, useRef, useState } from 'react';

import type { Profile } from '@/api/types';
import { InputSwitch } from '@/features/voice/InputSwitch';
import { voiceMessages } from '@/features/voice/messages';
import { VoiceInput } from '@/features/voice/VoiceInput';
import { Banner } from '@/shared/components/Banner';
import { Button } from '@/shared/components/Button';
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

/**
 * One chat: the greeting when it's empty, or its messages. Either way the mic leads and typing is
 * one step away.
 */
export function Conversation({ profile, profileName, earlier }: ConversationProps) {
  const { phase, exchanges, error, ask, stop, dismissError } = useTurn(profile, earlier);
  const busy = phase !== 'idle';
  // The text box shows once the student asks to type, and stays until they go back to the mic.
  const [typing, setTyping] = useState(false);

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

  const empty = exchanges.length === 0;

  const composer = (
    <MessageComposer
      busy={busy}
      onAsk={onAsk}
      onStop={stop}
      // On the empty chat the way back to the mic is the line under the box.
      onSpeak={empty ? undefined : () => setTyping(false)}
      speakLabel={voiceMessages.speakInstead.short}
    />
  );

  // While an answer is on its way, the line under the mic stops it; otherwise it leads to typing.
  const voice = (
    <VoiceInput
      size={empty ? 'empty' : 'docked'}
      busy={busy}
      onSend={onAsk}
      below={
        busy ? (
          <Button variant="ghost" icon={<Square aria-hidden="true" />} onClick={stop}>
            {voiceMessages.stopAnswer}
          </Button>
        ) : (
          <InputSwitch to="typing" onClick={() => setTyping(true)} />
        )
      }
    />
  );

  if (empty) {
    return (
      <EmptyState book={profileName}>
        {typing ? (
          <div className={styles.typeBox}>
            {composer}
            <InputSwitch to="speaking" onClick={() => setTyping(false)} />
          </div>
        ) : (
          voice
        )}
      </EmptyState>
    );
  }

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
          {typing ? composer : voice}
        </div>
      </div>
    </>
  );
}
