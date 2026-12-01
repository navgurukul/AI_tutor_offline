import { ArrowLeft } from 'lucide-react';
import { useState } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { answerPrivacy } from '../../api/endpoints/privacy';
import { deleteProfile } from '../../api/endpoints/profiles';
import Button from '../../shared/components/Button';
import { toUserProfile } from '../profiles/profileApi';
import { useProfileStore } from '../profiles/profileStore';
import PolicyText from './PolicyText';
import { POLICY_VERSION } from './policy';
import styles from './Privacy.module.css';

const dateFormat = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'long', year: 'numeric' });

// Privacy, always in the sidebar: the student's choice (and changing it), deleting the profile,
// and the full policy.
export default function PrivacyPage() {
  const { activeProfile, isLoading, replaceProfile, removeProfile } = useProfileStore();
  const navigate = useNavigate();
  const [busy, setBusy] = useState<'choice' | 'delete' | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);

  if (isLoading) {
    return <div className={styles.page} aria-busy="true" aria-label="Loading profile" />;
  }

  if (!activeProfile) return <Navigate to="/profiles" replace />;
  const profile = activeProfile;
  const privacy = profile.privacy;

  const changeChoice = async () => {
    if (!privacy) return;
    setBusy('choice');
    setFailed(null);
    try {
      const choice = privacy.choice === 'agreed' ? 'skipped' : 'agreed';
      const saved = await answerPrivacy(profile.id, { version: POLICY_VERSION, choice });
      replaceProfile(toUserProfile(saved));
    } catch {
      setFailed('I couldn’t save that. Please try again.');
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    setBusy('delete');
    setFailed(null);
    try {
      await deleteProfile(profile.id);
      removeProfile(profile.id);
      navigate('/profiles', { replace: true });
    } catch {
      setFailed('I couldn’t delete the profile. Please try again.');
      setBusy(null);
    }
  };

  return (
    <div className={styles.page}>
      <section className={styles.column} aria-labelledby="privacy-title">
        <Button
          variant="text"
          icon={<ArrowLeft aria-hidden="true" />}
          className={styles.back}
          onClick={() => navigate('/chat')}
        >
          Back to chat
        </Button>
        <h1 id="privacy-title" className={styles.title}>
          Privacy
        </h1>

        <div className={styles.card}>
          <h2 className={styles.cardTitle}>Your choice</h2>
          {privacy ? (
            <>
              <p>
                {privacy.choice === 'agreed'
                  ? 'You said okay to the personal questions'
                  : 'You skipped the personal questions'}{' '}
                on {dateFormat.format(privacy.answeredAt)}.
              </p>
              <div className={styles.actions}>
                <Button variant="outline" busy={busy === 'choice'} onClick={() => void changeChoice()}>
                  {privacy.choice === 'agreed' ? 'Skip the personal questions' : 'Answer the personal questions'}
                </Button>
              </div>
            </>
          ) : (
            <p>You haven’t answered the privacy points yet. They show before your next chat.</p>
          )}
        </div>

        <div className={styles.card}>
          <h2 className={styles.cardTitle}>Delete my profile</h2>
          <p>
            This deletes {profile.name}, all your chats and everything I remember about you from
            this laptop. It can’t be undone.
          </p>
          {confirming ? (
            <div className={styles.actions} role="group" aria-label="Confirm delete">
              <Button busy={busy === 'delete'} className={styles.danger} onClick={() => void remove()}>
                Yes, delete {profile.name}
              </Button>
              <Button variant="text" disabled={busy === 'delete'} onClick={() => setConfirming(false)}>
                Cancel
              </Button>
            </div>
          ) : (
            <div className={styles.actions}>
              <Button variant="outline" onClick={() => setConfirming(true)}>
                Delete my profile
              </Button>
            </div>
          )}
        </div>

        {failed && (
          <p className={styles.error} role="alert">
            {failed}
          </p>
        )}

        <div className={styles.card}>
          <PolicyText />
        </div>
      </section>
    </div>
  );
}
