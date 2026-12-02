import { Globe, Laptop, ShieldCheck, Users } from 'lucide-react';
import { useState } from 'react';
import PolicyText from './PolicyText';
import { POLICY_POINTS } from './policy';
import styles from './Privacy.module.css';

const ICONS = [Laptop, Globe, Users, ShieldCheck];

// The privacy points, with the full policy one tap away: on "Before we start" and in the
// profile wizard, so both say the same thing.
export default function PrivacyPoints() {
  const [showPolicy, setShowPolicy] = useState(false);
  return (
    <>
      <ul className={styles.points}>
        {POLICY_POINTS.map((point, index) => {
          const Icon = ICONS[index] ?? ShieldCheck;
          return (
            <li key={point.title} className={styles.point}>
              <Icon className={styles.pointIcon} aria-hidden="true" />
              <div>
                <p className={styles.pointTitle}>{point.title}</p>
                <p className={styles.pointBody}>{point.body}</p>
              </div>
            </li>
          );
        })}
      </ul>

      <button
        type="button"
        className={styles.more}
        aria-expanded={showPolicy}
        aria-controls="full-policy"
        onClick={() => setShowPolicy((open) => !open)}
      >
        {showPolicy ? 'Hide the full policy' : 'Read the full policy'}
      </button>
      {showPolicy && (
        <div id="full-policy" className={styles.policyBox}>
          <PolicyText />
        </div>
      )}
    </>
  );
}
