import { ArrowRight, BookOpen, WifiOff } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import Button from '../../../shared/components/Button';
import Mascot from '../../../shared/components/Mascot';
import { APP_NAME } from '../../../shared/utils/config';
import WelcomeShelf from '../components/WelcomeShelf';
import { useProfileStore } from '../profileStore';
import styles from './WelcomePage.module.css';

export default function WelcomePage() {
  const navigate = useNavigate();
  const { hasProfiles } = useProfileStore();
  const [hop, setHop] = useState(0);
  const [phase, setPhase] = useState<'rest' | 'leaving'>('rest');
  const [isExiting, setIsExiting] = useState(false);

  useEffect(() => {
    let timer = 0;
    const wait = (ms: number) => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        if (!document.querySelector(`.${styles.cta}:hover`)) {
          setHop((count) => count + 1);
        }
        wait(5000 + Math.random() * 3000);
      }, ms);
    };
    const reset = () => wait(3000);
    reset();
    window.addEventListener('pointermove', reset, { passive: true });
    window.addEventListener('keydown', reset);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('pointermove', reset);
      window.removeEventListener('keydown', reset);
    };
  }, []);

  const handleStartAsking = (e?: React.MouseEvent) => {
    if (e) {
      e.preventDefault();
      e.stopPropagation();
    }
    if (phase !== 'rest' || isExiting) return;
    setIsExiting(true);
    setPhase('leaving');
    window.setTimeout(() => {
      if (hasProfiles) {
        navigate('/profiles');
      } else {
        navigate('/new-profile');
      }
    }, 800);
  };

  const brand = (
    <p className={`title ${styles.brand}`}>
      <BookOpen aria-hidden="true" />
      {APP_NAME}
    </p>
  );

  const tagline = (
    <p className={`lead ${styles.tagline}`}>
      Answers come straight from the books you study in class
    </p>
  );

  const start = (
    <div className={styles.start}>
      <div className={styles.perch}>
        {/* White Mascot standing on the button, base tucked behind top edge */}
        <div className={styles.peek}>
          <div className={styles.lift}>
            <div
              className={[
                styles.hop,
                hop > 0 && (hop % 2 ? styles.hopA : styles.hopB),
              ]
                .filter(Boolean)
                .join(' ')}
            >
              <Mascot
                tone="white"
                gaze={{ ampX: 24, ampY: 18, reach: 420, active: true }}
              />
            </div>
          </div>
        </div>
        <Button className={styles.cta} onClick={handleStartAsking}>
          Start Asking
          <ArrowRight aria-hidden="true" />
        </Button>
      </div>

      <p className={`body-s ${styles.offline}`}>
        <WifiOff aria-hidden="true" />
        Works without internet
      </p>
    </div>
  );

  return (
    <main className={styles.welcome}>
      <div
        className={[
          styles.stage,
          (phase === 'leaving' || isExiting) && styles.isExiting,
        ]
          .filter(Boolean)
          .join(' ')}
      >
        <div className={styles.backdrop} aria-hidden="true">
          <div className={styles.purpleMountain}>
            <Mascot tone="purple" face={false} />
          </div>
        </div>
        {brand}
        <div className={styles.words}>
          <h1 className={styles.heading}>Ask Anything From Your Books</h1>
          {tagline}
          {start}
        </div>
        <WelcomeShelf className={styles.shelf} />
        <div className={styles.shelfBase} aria-hidden="true" />
      </div>
    </main>
  );
}
