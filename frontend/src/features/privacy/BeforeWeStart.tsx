import { useState } from 'react';
import { answerPrivacy } from '../../api/endpoints/privacy';
import Button from '../../shared/components/Button';
import { toUserProfile } from '../profiles/profileApi';
import { useProfileStore } from '../profiles/profileStore';
import type { UserProfile } from '../profiles/profileTypes';
import PrivacyPoints from './PrivacyPoints';
import { POLICY_VERSION } from './policy';
import styles from './Privacy.module.css';

type Choice = 'agreed' | 'skipped';

// "Before we start": the privacy points, shown before a profile's first chat and again whenever
// the policy version changes. The student agrees to the personal questions or skips them; either
// way they go on to the tutor, and the answer is saved on the profile with the version and date.
export default function BeforeWeStart({ profile }: { profile: UserProfile }) {
  const { replaceProfile } = useProfileStore();
  const [saving, setSaving] = useState<Choice | null>(null);
  const [failed, setFailed] = useState(false);
  const changed = profile.privacy !== null;

  const answer = async (choice: Choice) => {
    setSaving(choice);
    setFailed(false);
    try {
      const saved = await answerPrivacy(profile.id, { version: POLICY_VERSION, choice });
      replaceProfile(toUserProfile(saved));
    } catch {
      setFailed(true);
      setSaving(null);
    }
  };

  return (
    <div className={styles.page}>
      <section className={styles.column} aria-labelledby="before-we-start">
        <header className={styles.header}>
          <h1 id="before-we-start" className={styles.title}>
            {changed ? 'Our privacy promise has changed' : 'Before we start'}
          </h1>
          <p className={styles.lead}>
            {changed
              ? `Hi ${profile.name}, please read what is new before you carry on.`
              : `Hi ${profile.name}! Here is what happens to what you tell me.`}
          </p>
        </header>

        <PrivacyPoints />

        {failed && (
          <p className={styles.error} role="alert">
            I couldn’t save that. Please try again.
          </p>
        )}

        <div className={styles.actions}>
          <Button
            busy={saving === 'agreed'}
            disabled={saving === 'skipped'}
            onClick={() => void answer('agreed')}
          >
            I’m in
          </Button>
          <Button
            variant="text"
            busy={saving === 'skipped'}
            disabled={saving === 'agreed'}
            onClick={() => void answer('skipped')}
          >
            Let me explore first
          </Button>
        </div>
        <p className={styles.note}>
          Exploring first? You can still ask me anything, and tell me about yourself later from the
          Privacy page.
        </p>
      </section>
    </div>
  );
}
