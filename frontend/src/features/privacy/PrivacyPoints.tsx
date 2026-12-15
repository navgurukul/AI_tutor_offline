import { ChevronRight, FileText, Globe, Laptop, ShieldCheck, Users } from 'lucide-react';
import { useState } from 'react';
import PolicyModal from './PolicyModal';
import { POLICY_POINTS } from './policy';
import styles from './Privacy.module.css';

const ICONS = [Laptop, Globe, Users, ShieldCheck];

// The privacy points, two by two, with the full policy one tap away in a modal: in the profile
// wizard, on "Before we start" and on Account & privacy, so all three say the same thing. The
// wizard centres the policy link; Account & Privacy keeps it at the start of its card.
export default function PrivacyPoints({ centered = false }: { centered?: boolean }) {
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
        className={centered ? `${styles.policyLink} ${styles.policyLinkCentered}` : styles.policyLink}
        aria-haspopup="dialog"
        onClick={() => setShowPolicy(true)}
      >
        <FileText aria-hidden="true" />
        Read Full Policy
        <ChevronRight aria-hidden="true" />
      </button>
      <PolicyModal open={showPolicy} onClose={() => setShowPolicy(false)} />
    </>
  );
}
