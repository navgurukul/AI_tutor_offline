import { X } from 'lucide-react';
import Mascot from '../../../shared/components/Mascot';
import type { UserProfile } from '../../profiles/profileTypes';
import styles from './Sidebar.module.css';

type Asked = Pick<
  UserProfile,
  'interests' | 'hobbies' | 'favouriteGames' | 'moviePreferences' | 'explainStyle' | 'privacy'
>;

/** True when the student said "I'm in" but has told the tutor nothing about themselves: nothing
 * they enjoy and no way to explain. Never for a student who chose to explore first (#32). */
export function asksForPreferences(profile: Asked): boolean {
  if (profile.privacy?.choice !== 'agreed') return false;
  return (
    profile.explainStyle === null &&
    profile.interests.length === 0 &&
    profile.hobbies.length === 0 &&
    profile.favouriteGames.length === 0 &&
    profile.moviePreferences.length === 0
  );
}

type Props = { onDismiss: () => void };

// The mascot, small and round, over My Preferences in the sidebar: a quick ask, pointing down at
// the link. Opening My Preferences or the cross puts it away.
export default function PreferencesNudge({ onDismiss }: Props) {
  return (
    <div className={styles.nudge} role="status" data-inspect="PreferencesNudge">
      <div className={styles.nudgeBubble}>
        <p className="text-sm">
          Before your next question, tell me what you enjoy! <span aria-hidden="true">👇</span>
        </p>
        <button type="button" className={styles.nudgeClose} aria-label="Not now" onClick={onDismiss}>
          <X aria-hidden="true" />
        </button>
      </div>
      <div className={styles.nudgeMascot} aria-hidden="true">
        <Mascot tone="purple" face mood="happy" className={styles.nudgeMascotImg} />
      </div>
    </div>
  );
}
