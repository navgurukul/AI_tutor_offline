import { useEffect, useRef, useState } from 'react';
import type { AboutReplyResult } from '../../api/types';
import Button from '../../shared/components/Button';
import { Chip } from '../../shared/components/Chip';
import { useSay } from '../../shared/hooks/useSay';
import type { Animal } from '../../shared/utils/animals';
import MessageComposer from '../chat/components/MessageComposer';
import MessageStudent from '../chat/components/MessageStudent';
import conversation from '../chat/components/Conversation.module.css';
import type { ClassNum, ExplainStyle, UserProfile } from '../profiles/profileTypes';
import { firstQuestions } from './firstQuestions';
import { interestLabel } from './learnText';
import styles from './Practice.module.css';

export type AboutAsked = 'interests' | 'style';

type AskedOf = Pick<
  UserProfile,
  'interests' | 'hobbies' | 'favouriteGames' | 'moviePreferences' | 'explainStyle' | 'privacy'
>;

/** What the first chat asks: what the student skipped as the profile was made, and only if they
 * agreed to the personal questions on the privacy points. Skipping them means not telling the
 * tutor what they enjoy or how they like things explained (privacy policy, "Your choices"), so
 * a student who skipped is asked neither (#32). */
export function firstChatAsks(profile: AskedOf): AboutAsked[] {
  if (profile.privacy?.choice !== 'agreed') return [];
  // Any of hobbies, interests, games or movies counts: what they enjoy was asked.
  const enjoys =
    profile.interests.length ||
    profile.hobbies.length ||
    profile.favouriteGames.length ||
    profile.moviePreferences.length;
  return [
    ...(enjoys ? [] : (['interests'] as const)),
    ...(profile.explainStyle ? [] : (['style'] as const)),
  ];
}

type Props = {
  name: string;
  animal?: Animal;
  // What the student skipped as the profile was made: asked here, once each.
  ask: AboutAsked[];
  // For the starter questions shown once the questions are answered.
  classNum: ClassNum;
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

// Said once the questions are answered, so the student knows what to do next; the starter
// questions for their class are shown under it to tap.
const READY =
  'You’re all set! Let’s start with your first question. Tap one below, or ask me anything from your books by typing or with the mic.';

const STYLE_SAID: Record<ExplainStyle, string> = {
  short: 'short and quick',
  steps: 'step by step',
};

// The tutor's first chat with a student: it asks what the student skipped as the profile was
// made, as plain questions, answered like any question (typed or spoken). Asked once: a reply
// it cannot read, or a study question instead, moves on. After the last answer the tutor says
// it is ready and invites a question; the student's next message is their first question.
export default function FirstChat({
  name,
  animal,
  ask: askedAtStart,
  classNum,
  voiceOn = true,
  isSpeaking = false,
  onStopSpeaking,
  onRead,
  onDone,
  onQuestion,
}: Props) {
  // The questions as the chat opened: saving an answer changes the profile, and with it the
  // list the page would pass now (hobbies saved: only the style left), which must not move the
  // questions under the student.
  const [ask] = useState(askedAtStart);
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
  // Every question answered: the next message is the student's first study question.
  const [ready, setReady] = useState(false);
  const end = useRef<HTMLDivElement>(null);

  const finish = async () => {
    setBusy(true);
    try {
      await onDone();
    } catch {
      setBusy(false);
    }
  };

  // Nothing to ask: both were given as the profile was made, or the student skipped the
  // personal questions. Onboarding is saved and the chat opens; should saving fail, the student
  // is told they are all set and can ask, rather than left on an empty screen.
  useEffect(() => {
    if (ask.length > 0) return;
    setBusy(true);
    onDone().catch(() => {
      setLines([line('tutor', `Hi ${name}! ${READY}`)]);
      setReady(true);
      setBusy(false);
    });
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
    if (!reply || busy) return;
    if (ready) {
      setBusy(true);
      await onQuestion(reply, mode).catch(() => setBusy(false));
      return;
    }
    const asked = ask[index];
    if (!asked) return;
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
    // Stays open, so the student reads (and hears) what to do next; their next message is
    // asked as their first question, and the chat opens with its answer.
    setLines((now) => [...now, line('tutor', `${thanks} ${READY}`)]);
    setReady(true);
    setBusy(false);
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
              {ready ? 'Go to chat' : 'Skip for now'}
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
          {ready && (
            <div className={styles.row} role="group" aria-label="Start with a question">
              {firstQuestions(classNum).map((question) => (
                <Chip key={question} onClick={() => void send(question)} disabled={busy}>
                  ➡️ {question}
                </Chip>
              ))}
            </div>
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
