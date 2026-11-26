import { AlertTriangle, BookOpen, Hourglass, RotateCw, ScanSearch, Sparkles } from 'lucide-react'
import Button from '../../shared/components/Button'
import Mascot from '../../shared/components/Mascot'
import { APP_NAME } from '../../shared/utils/config'
import { formatBytes, formatTimeLeft, percentDone, retryText, type SetupStatus } from './setupStatus'
import styles from './SetupScreen.module.css'

type Props = {
  status: SetupStatus
  onTryAgain: () => void
}

/** "Getting the AI Tutor ready": the first start, while the models download, in the app's own
 *  window. Once the tutor starts, the same window becomes the app. */
export default function SetupScreen({ status, onTryAgain }: Props) {
  const percent = percentDone(status)
  const showBytes = status.state !== 'starting' && status.total_bytes > 0

  return (
    <main className={styles.screen}>
      <p className={styles.brand}>
        <BookOpen aria-hidden="true" />
        {APP_NAME}
      </p>
      <h1 className={styles.heading}>Getting {APP_NAME} ready</h1>
      <p className={styles.lead}>This happens only once. Keep {APP_NAME} open.</p>

      <section className={styles.card} aria-live="polite">
        <div className={styles.top}>
          <p className={styles.percent}>{percent}%</p>
          {showBytes && (
            <p className={styles.bytes}>
              {formatBytes(status.done_bytes)} of {formatBytes(status.total_bytes)}
            </p>
          )}
        </div>
        <div
          className={styles.track}
          role="progressbar"
          aria-label="Download progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent}
        >
          <div
            className={[styles.fill, status.state === 'starting' && styles.pulsing].filter(Boolean).join(' ')}
            style={{ width: `${percent}%` }}
          />
        </div>
        <StatusLine status={status} onTryAgain={onTryAgain} />
      </section>

      <div className={styles.mascot} aria-hidden="true">
        <Mascot mood={status.state === 'stopped' ? 'worried' : 'idle'} />
      </div>
    </main>
  )
}

function StatusLine({ status, onTryAgain }: Props) {
  switch (status.state) {
    case 'checking':
      return (
        <p className={styles.line}>
          <ScanSearch aria-hidden="true" />
          Checking what is already on this laptop…
        </p>
      )
    case 'retrying':
      return (
        <p className={`${styles.line} ${styles.trouble}`}>
          <RotateCw aria-hidden="true" />
          {retryText(status.trouble)}
        </p>
      )
    case 'stopped':
      return (
        <div className={styles.stopped}>
          <p className={`${styles.line} ${styles.trouble}`}>
            <AlertTriangle aria-hidden="true" />
            <span>{status.message ?? 'The download stopped.'}</span>
          </p>
          <Button icon={<RotateCw aria-hidden="true" />} onClick={onTryAgain}>
            Try again
          </Button>
        </div>
      )
    case 'starting':
      return (
        <p className={styles.line}>
          <Sparkles aria-hidden="true" />
          {status.message ?? `Starting ${APP_NAME}…`}
        </p>
      )
    default:
      return (
        <p className={styles.line}>
          <Hourglass aria-hidden="true" />
          {formatTimeLeft(status.seconds_left)}
        </p>
      )
  }
}
