import { useEffect, useRef, useState } from 'react';
import type { AboutReplyResult } from '../../api/types';
import Button from '../../shared/components/Button';
import { useSay } from '../../shared/hooks/useSay';
import type { Animal } from '../../shared/utils/animals';
import MessageComposer from '../chat/components/MessageComposer';
import MessageStudent from '../chat/components/MessageStudent';
import conversation from '../chat/components/Conversation.module.css';
import type { ExplainStyle } from '../profiles/profileTypes';
import { interestLabel } from './learnText';
import styles from './Practice.module.css';

export type AboutAsked = 'interests' | 'style';

type Props = {
  name: string;
  animal?: Animal;
  // What the student skipped as the profile was made: asked here, once each.
  ask: AboutAsked[];
  voiceOn?: boolean;
  isSpeaking?: boolean;
  onStopSpeaking?: () => void;
  // Reads and saves a reply (the backend: code first, the online model if code cannot).
  onRead: (asked: AboutAsked, reply: string) => Promise<AboutReplyResult>;
  // The questions are done or skipped: the chat opens.
  onDone: () => Promise<void>;
  // The student asked a study question instead: the chat opens and asks it.
  onQuestion: (text: string, mode: 'text' | 'voice') => Promise<void>;
};

type Line = { id: number; role: 'tutor' | 'student'; text: string };

const QUESTIONS: Record<AboutAsked, string> = {
  interests: 'What do you enjoy doing in your free time?',
  style: 'Do you like my answers short and quick, or step by step?',
};

const lowerFirst = (text: string) => text.charAt(0).toLowerCase() + text.slice(1);

const STYLE_SAID: Record<ExplainStyle, string> = {
  short: 'short and quick',
  steps: 'step by step',
};

// The tutor's first chat with a student: it asks what the student skipped as the profile was
// made, as plain questions, answered like any question (typed or spoken). Asked once: a reply
// it cannot read, or a study question instead, moves on.
export default function FirstChat({
  name,
  animal,
  ask,
  voiceOn = true,
  isSpeaking = false,
  onStopSpeaking,
  onRead,
  onDone,
  onQuestion,
}: Props) {
  const say = useSay();
  const nextId = useRef(0);
  const line = (role: Line['role'], text: string): Line => ({ id: ++nextId.current, role, text });
  const [lines, setLines] = useState<Line[]>(() =>
    ask.length
      ? [line('tutor', `Hi ${name}! Before we start, ${lowerFirst(QUESTIONS[ask[0] as AboutAsked])}`)]
      : [],
  );
  const [index, setIndex] = useState(0);
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);

  const finish = async () => {
    setBusy(true);
    try {
      await onDone();
    } catch {
      setBusy(false);
    }
  };

  // Nothing to ask (both were given as the profile was made, before onboarding was saved).
  useEffect(() => {
    if (ask.length === 0) void finish();
    // Once, as it opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const lastTutor = lines.findLast((l) => l.role === 'tutor')?.text;
  useEffect(() => {
    if (voiceOn && lastTutor) say(lastTutor);
    end.current?.scrollIntoView?.({ block: 'end', behavior: 'smooth' });
    // Said as each tutor line appears.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lastTutor]);

  const send = async (text: string, mode: 'text' | 'voice' = 'text') => {
    const reply = text.trim();
    const asked = ask[index];
    if (!reply || !asked || busy) return;
    setLines((now) => [...now, line('student', reply)]);
    setBusy(true);
    let read: AboutReplyResult | null = null;
    try {
      read = await onRead(asked, reply);
    } catch {
      read = null; // the backend could not read it: move on, as for an unclear reply
    }
    if (read?.kind === 'question') {
      // Asked once, then on with what the student came for.
      await onQuestion(reply, mode).catch(() => setBusy(false));
      return;
    }
    const thanks =
      read?.kind !== 'answer'
        ? 'No problem!'
        : asked === 'interests' && read.interests.length
          ? `Nice, ${read.interests.map(interestLabel).join(' and ')}! I’ll use it for examples when it fits.`
          : asked === 'style' && read.explain_style
            ? `Got it, ${STYLE_SAID[read.explain_style]}.`
            : 'Thanks!';
    const next = ask[index + 1];
    if (next) {
      setLines((now) => [...now, line('tutor', `${thanks} ${QUESTIONS[next]}`)]);
      setIndex(index + 1);
      setBusy(false);
      return;
    }
    setLines((now) => [
      ...now,
      line('tutor', `${thanks} Now ask me anything from your books, by voice or by typing.`),
    ]);
    await finish();
  };

  return (
    <>
      <div className={conversation.scroller}>
        <div
          className={`${conversation.column} ${styles.getToKnow}`}
          role="log"
          aria-label="Getting to know you"
        >
          <div className={styles.skipRow}>
            <Button variant="text" onClick={() => void finish()} disabled={busy}>
              Skip for now
            </Button>
          </div>
          {lines.map((l) =>
            l.role === 'tutor' ? (
              <p key={l.id} className={`text weight-medium ${styles.tutorLine}`}>
                {l.text}
              </p>
            ) : (
              <MessageStudent
                key={l.id}
                perch={l.id === lines.findLast((x) => x.role === 'student')?.id ? animal : undefined}
                perchKey={String(l.id)}
              >
                {l.text}
              </MessageStudent>
            ),
          )}
          <div ref={end} />
        </div>
      </div>
      <MessageComposer
        onSend={(text, mode) => void send(text, mode)}
        busy={busy}
        profileName={name}
        isSpeaking={isSpeaking}
        onStopSpeaking={onStopSpeaking}
      />
    </>
  );
}
