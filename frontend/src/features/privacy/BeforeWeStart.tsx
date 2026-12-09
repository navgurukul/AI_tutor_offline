import { useState } from 'react';
import { answerPrivacy } from '../../api/endpoints/privacy';
import { toUserProfile } from '../profiles/profileApi';
import { useProfileStore } from '../profiles/profileStore';
import type { UserProfile } from '../profiles/profileTypes';
import PrivacyChoices, { type PrivacyChoice } from './PrivacyChoices';
import PrivacyPoints from './PrivacyPoints';
import { POLICY_VERSION } from './policy';
import styles from './Privacy.module.css';

// "Before we start": the privacy points, shown before a profile's first chat and again whenever
// the policy version changes. The student agrees to the personal questions or skips them; either
// way they go on to the tutor, and the answer is saved on the profile with the version and date.
export default function BeforeWeStart({ profile }: { profile: UserProfile }) {
  const { replaceProfile } = useProfileStore();
  const [saving, setSaving] = useState<PrivacyChoice | null>(null);
  const [failed, setFailed] = useState(false);
  const changed = profile.privacy !== null;

  const answer = async (choice: PrivacyChoice) => {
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
      <section className={`${styles.column} ${styles.wide}`} aria-labelledby="before-we-start">
        <header className={styles.header}>
          <h1 id="before-we-start" className={styles.title}>
            {changed ? 'Our Privacy Promise Has Changed' : 'Before We Start'}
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

        <PrivacyChoices busy={saving} onPick={(choice) => void answer(choice)} />
      </section>
    </div>
  );
}
