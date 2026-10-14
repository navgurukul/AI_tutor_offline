import { ArrowRight, BookOpen, WifiOff } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import AppVersion from '../../../shared/components/AppVersion';
import Button from '../../../shared/components/Button';
import { APP_NAME } from '../../../shared/utils/config';
import WelcomeShelf from '../components/WelcomeShelf';
import { useProfileStore } from '../profileStore';
import styles from './WelcomePage.module.css';

export default function WelcomePage() {
  const navigate = useNavigate();
  const { hasProfiles } = useProfileStore();

  const handleStartAsking = () => {
    if (hasProfiles) {
      navigate('/profiles');
    } else {
      navigate('/new-profile');
    }
  };

  const brand = (
    <p className={`h5 ${styles.brand}`}>
      <BookOpen aria-hidden="true" />
      {APP_NAME}
    </p>
  );

  const tagline = (
    <p className={`text-lg ${styles.tagline}`}>
      Answers come straight from the books you study in class.
    </p>
  );

  const start = (
    <div className={styles.start}>
      <Button className={styles.cta} onClick={handleStartAsking}>
        Start Asking
        <ArrowRight aria-hidden="true" />
      </Button>
      <p className={`text-sm ${styles.offline}`}>
        <WifiOff aria-hidden="true" />
        Works without internet
      </p>
      <AppVersion />
    </div>
  );

  return (
    <main className={`${styles.welcome} ${styles.centred}`}>
      {brand}
      <div className={styles.words}>
        <h1 className={`display ${styles.heading}`}>Ask anything from your books.</h1>
        {tagline}
        {start}
      </div>
      <WelcomeShelf className={styles.shelf} />
    </main>
  );
}
