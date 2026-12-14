import { ArrowRight, Compass } from 'lucide-react';
import { PERSONAL_QUESTIONS } from './policy';
import styles from './Privacy.module.css';

export type PrivacyChoice = 'agreed' | 'skipped';

type Props = {
  // The choice being saved: both buttons wait for it.
  busy?: PrivacyChoice | null;
  onPick: (choice: PrivacyChoice) => void;
};

/** "What would you like to do?" under the privacy points: two buttons alike, neither picked
 * beforehand, and either one goes on. The same buttons and words as a profile is made and on
 * "Before we start" (#49). */
export default function PrivacyChoices({ busy = null, onPick }: Props) {
  const option = (choice: PrivacyChoice, label: string, Icon: typeof ArrowRight) => (
    <button
      type="button"
      className={styles.choice}
      aria-disabled={busy !== null || undefined}
      aria-busy={busy === choice || undefined}
      onClick={busy ? undefined : () => onPick(choice)}
    >
      {label}
      <Icon aria-hidden="true" />
    </button>
  );

  return (
    <div className={styles.choiceBlock}>
      <p className={styles.choicePrompt} id="personal-questions-prompt">
        {PERSONAL_QUESTIONS.prompt}
      </p>
      <div className={styles.choices} role="group" aria-labelledby="personal-questions-prompt">
        {option('agreed', PERSONAL_QUESTIONS.agree, ArrowRight)}
        {option('skipped', PERSONAL_QUESTIONS.skip, Compass)}
      </div>
      <p className={styles.note}>{PERSONAL_QUESTIONS.note}</p>
    </div>
  );
}
