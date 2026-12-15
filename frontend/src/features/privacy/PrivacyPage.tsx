import { ArrowLeft, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { deleteProfile } from '../../api/endpoints/profiles';
import Button from '../../shared/components/Button';
import { useProfileStore } from '../profiles/profileStore';
import PrivacyPoints from './PrivacyPoints';
import styles from './Privacy.module.css';
import { OPEN_ABOUT_ME, switchChoice } from './switchChoice';

const dateFormat = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'long', year: 'numeric' });

// Account & privacy, always in the sidebar: the student's choice (and changing it), what happens
// to what they tell the tutor (the full policy one tap away), and deleting the profile, last.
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
      const switched = await switchChoice(profile);
      replaceProfile(switched.profile);
      // Now "I'm in" with nothing told yet: straight to My Preferences to say what they enjoy.
      if (switched.askAboutMe) navigate('/chat', { state: OPEN_ABOUT_ME });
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
      <section className={`${styles.column} ${styles.wide}`} aria-labelledby="privacy-title">
        <Button
          variant="outline"
          icon={<ArrowLeft aria-hidden="true" />}
          className={styles.back}
          onClick={() => navigate('/chat')}
        >
          Back to Chat
        </Button>
        <h1 id="privacy-title" className={styles.title}>
          Account &amp; Privacy
        </h1>

        <div className={`${styles.card} ${styles.cardRow}`}>
          <div className={styles.cardText}>
            <h2 className={styles.cardTitle}>
              <span aria-hidden="true">🙋</span> Personal Questions
            </h2>
            <p>
              {privacy
                ? `${privacy.choice === 'agreed' ? 'You said okay to the personal questions' : 'You skipped the personal questions'} on ${dateFormat.format(privacy.answeredAt)}.`
                : 'You haven’t answered the privacy points yet. They show before your next chat.'}
            </p>
          </div>
          {privacy && (
            <div className={styles.actions}>
              <Button variant="outline" busy={busy === 'choice'} onClick={() => void changeChoice()}>
                {privacy.choice === 'agreed' ? 'Skip Personal Questions' : 'Answer Personal Questions'}
              </Button>
            </div>
          )}
        </div>

        <div className={styles.card}>
          <h2 className={styles.cardTitle}>
            <span aria-hidden="true">🔒</span> What Happens to What You Tell Me
          </h2>
          <PrivacyPoints />
        </div>

        <div className={`${styles.card} ${styles.cardRow} ${styles.dangerCard}`}>
          <div className={styles.cardText}>
            <h2 className={`${styles.cardTitle} ${styles.dangerTitle}`}>
              <Trash2 aria-hidden="true" /> Delete My Profile
            </h2>
            <p>
              {confirming
                ? `Are you sure? This deletes ${profile.name}, all your chats and everything I remember about you. It can’t be undone.`
                : `This deletes ${profile.name}, all your chats and everything I remember about you from this laptop. It can’t be undone.`}
            </p>
          </div>
          {confirming ? (
            <div className={styles.actions} role="group" aria-label="Confirm delete">
              <Button variant="text" disabled={busy === 'delete'} onClick={() => setConfirming(false)}>
                Cancel
              </Button>
              <Button busy={busy === 'delete'} className={styles.danger} onClick={() => void remove()}>
                Yes, Delete
              </Button>
            </div>
          ) : (
            <div className={styles.actions}>
              <Button variant="outline" className={styles.dangerOutline} onClick={() => setConfirming(true)}>
                Delete Profile
              </Button>
            </div>
          )}
        </div>

        {failed && (
          <p className={styles.error} role="alert">
            {failed}
          </p>
        )}
      </section>
    </div>
  );
}
