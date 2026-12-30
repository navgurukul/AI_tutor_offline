import { useState } from 'react';
import { Chip } from '../../shared/components/Chip';
import { formatLatexToUnicode } from '../../shared/utils/formatLatexToUnicode';
import {
  ANOTHER_WAY_QUESTION,
  MORE_QUESTION,
  exampleQuestion,
  interestFor,
  interestLabel,
} from './learnText';
import styles from './Practice.module.css';

// What a chip asks, and how: on the pages of the answer it follows, not searched again.
export type Ask = (question: string, options?: { keepPages?: boolean }) => void;

type Props = {
  interests: string[];
  // How many answers came before this one: the example chip turns through the interests with
  // it, starting from the first.
  answerCount: number;
  onAsk: Ask;
  // This answer explained the student's practice answer: ask whether they had it.
  onSelfCheck?: (gotIt: boolean) => void;
  // Their answer, shown again beside the question so they can compare.
  reply?: string;
  onProgress?: () => void;
  // The answer ends with a practice question, shown as its own card: no "Got it" then.
  hasPractice?: boolean;
  // The next answer comes from the laptop's model: no example, other way or more. Asked for
  // one, the 2B bends facts to fit ("gravitational pole" as Earth's magnetism, 2 Dec 2026).
  offline?: boolean;
  busy?: boolean;
};

// Under the latest answer: something to do next, so the student does not only read.
export default function LearnActions({
  interests,
  answerCount,
  onAsk,
  onSelfCheck,
  reply,
  onProgress,
  hasPractice = false,
  offline = false,
  busy = false,
}: Props) {
  const [said, setSaid] = useState<'got_it' | 'missed' | null>(null);
  const interest = interestFor(interests, answerCount);
  const keep = { keepPages: true };

  return (
    <div className={styles.learn} data-inspect="LearnActions">
      {onSelfCheck && said === null && (
        <div className={styles.compare} role="group" aria-label="Did you have it?">
          {reply && (
            <p className={`text-sm ${styles.yours}`}>
              <span className={styles.yoursLabel}>Your answer was:</span> {formatLatexToUnicode(reply)}
            </p>
          )}
          <span className="text-sm weight-bold">
            Compare it with the answer above. Did you have it?
          </span>
          <div className={styles.row}>
            <Chip
              className={styles.primaryChip}
              onClick={() => {
                onSelfCheck(true);
                setSaid('got_it');
              }}
            >
              👍 I had it
            </Chip>
            <Chip
              onClick={() => {
                onSelfCheck(false);
                setSaid('missed');
              }}
            >
              🤔 I missed something
            </Chip>
          </div>
        </div>
      )}

      <div className={styles.row} role="group" aria-label="What next">
        {!onSelfCheck && !hasPractice && said === null && (
          <Chip onClick={() => setSaid('got_it')} disabled={busy}>
            👍 Got it
          </Chip>
        )}
        {!offline && (
          <>
            <Chip onClick={() => onAsk(exampleQuestion(interest), keep)} disabled={busy}>
              💡 {interest ? `Example from ${interestLabel(interest)}` : 'Show an example'}
            </Chip>
            <Chip onClick={() => onAsk(ANOTHER_WAY_QUESTION, keep)} disabled={busy}>
              🤔 Explain another way
            </Chip>
            <Chip onClick={() => onAsk(MORE_QUESTION, keep)} disabled={busy}>
              ➕ Tell me more
            </Chip>
          </>
        )}
      </div>

      {said && (
        <p className={`text-sm ${styles.status}`} role="status">
          {said === 'got_it'
            ? '🌟 Great! Ask me the next thing you want to understand.'
            : 'That’s how we learn. Try “' + (offline ? 'Make It Simpler' : 'Explain another way') + '” to see it differently.'}
        </p>
      )}
      {said && onProgress && onSelfCheck && (
        <button type="button" className={styles.linkButton} onClick={onProgress}>
          📈 See my practice
        </button>
      )}
    </div>
  );
}
