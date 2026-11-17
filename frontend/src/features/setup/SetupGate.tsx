import { useCallback, useEffect, useState, type ReactNode } from 'react'
import SetupScreen from './SetupScreen'
import { askToTryAgain, fetchSetupStatus, tutorIsUp, type SetupStatus, type SetupState } from './setupStatus'
import styles from './SetupScreen.module.css'

type Phase = { kind: 'asking' } | { kind: 'app' } | { kind: 'setup'; status: SetupStatus }

const POLL_MS = 1000

/** Shows the first start's setup page while the launcher, not tutor-api, answers this address;
 *  otherwise the app. When the launcher hands the address to tutor-api, the page waits for its
 *  /health and reloads into the app, in the same window. */
export default function SetupGate({ children }: { children: ReactNode }) {
  const [phase, setPhase] = useState<Phase>(() => {
    const preview = previewStatus()
    return preview ? { kind: 'setup', status: preview } : { kind: 'asking' }
  })

  useEffect(() => {
    if (previewStatus()) return
    let stopped = false
    let timer = 0
    const poll = async (first: boolean) => {
      const status = await fetchSetupStatus().catch(() => null)
      if (stopped) return
      if (status) {
        setPhase({ kind: 'setup', status })
      } else if (first) {
        setPhase({ kind: 'app' })  // tutor-api answers: the app as usual
        return
      } else if (await tutorIsUp()) {
        window.location.reload()  // the launcher handed over: load the app from tutor-api
        return
      } else {
        // Between the launcher's server stopping and tutor-api answering.
        setPhase((now) => now.kind === 'setup'
          ? { kind: 'setup', status: { ...now.status, state: 'starting' } }
          : now)
      }
      timer = window.setTimeout(() => void poll(false), POLL_MS)
    }
    void poll(true)
    return () => {
      stopped = true
      window.clearTimeout(timer)
    }
  }, [])

  const tryAgain = useCallback(() => {
    void askToTryAgain()
    setPhase((now) => now.kind === 'setup'
      ? { kind: 'setup', status: { ...now.status, state: 'downloading', message: null } }
      : now)
  }, [])

  if (phase.kind === 'asking') return <div className={styles.screen} />  // the same calm background
  if (phase.kind === 'setup') return <SetupScreen status={phase.status} onTryAgain={tryAgain} />
  return <>{children}</>
}

/** Development only: ?setup-preview=downloading (or checking, retrying, stopped, starting)
 *  shows the page with made-up numbers, to look at without a download. */
function previewStatus(): SetupStatus | null {
  if (!import.meta.env.DEV) return null
  const state = new URLSearchParams(window.location.search).get('setup-preview') as SetupState | null
  if (!state) return null
  return {
    state,
    done_bytes: state === 'checking' ? 0 : 31 * 1024 ** 2,
    total_bytes: 2.2 * 1024 ** 3,
    seconds_left: state === 'downloading' ? 780 : null,
    item: 'the chat model',
    attempt: state === 'retrying' ? 2 : 1,
    attempts: 5,
    trouble: state === 'retrying' ? 'network' : null,
    message: state === 'stopped'
      ? 'The download stopped: the internet connection dropped, or is too slow. What has ' +
        'arrived is kept, and Try again carries on from there.'
      : state === 'starting' ? 'Loading your textbooks and voice…' : null,
  }
}
