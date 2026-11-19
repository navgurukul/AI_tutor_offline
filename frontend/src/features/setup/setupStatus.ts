// The first start's setup page talks to the launcher, not to tutor-api: while the models
// download, the launcher answers on the app's address itself and serves this UI there
// (packaging/installer/launcher/aitutor_setup.py). tutor-api has no /api/setup routes, so
// when it answers instead, the app runs as usual.

export type SetupState = 'checking' | 'downloading' | 'retrying' | 'stopped' | 'starting'

export interface SetupStatus {
  state: SetupState
  done_bytes: number
  total_bytes: number
  seconds_left: number | null
  item: string | null
  attempt: number
  attempts: number
  // On a retry: what went wrong with the attempt before (network, busy).
  trouble: string | null
  // Why the download stopped (state stopped), or what is starting (state starting).
  message: string | null
}

export const SETUP_STATUS_PATH = '/api/setup/status'
export const SETUP_RETRY_PATH = '/api/setup/retry'

/** The launcher's status, or null when something else answers, as tutor-api does. */
export async function fetchSetupStatus(): Promise<SetupStatus | null> {
  const response = await fetch(SETUP_STATUS_PATH, { cache: 'no-store' })
  return response.ok ? ((await response.json()) as SetupStatus) : null
}

export async function askToTryAgain(): Promise<void> {
  await fetch(SETUP_RETRY_PATH, { method: 'POST' })
}

/** True once tutor-api answers on the address the launcher handed over. */
export async function tutorIsUp(): Promise<boolean> {
  try {
    return (await fetch('/health', { cache: 'no-store' })).ok
  } catch {
    return false
  }
}

export type PollResult =
  | { next: 'setup'; status: SetupStatus }  // the launcher answers: show (or update) the page
  | { next: 'app' }  // tutor-api answers and the page was never shown: the app as usual
  | { next: 'reload' }  // the launcher handed over to tutor-api: load the app from it
  | { next: 'wait' }  // neither answers yet: ask again

/** One poll of the setup page. Only tutor-api's /health decides for the app: a status request
 *  that fails or is refused can also mean the launcher's server has just stopped and tutor-api
 *  is not up yet, and the app mounted then would find no API. */
export async function pollSetup(shownSetup: boolean): Promise<PollResult> {
  const status = await fetchSetupStatus().catch(() => null)
  if (status) return { next: 'setup', status }
  if (await tutorIsUp()) return shownSetup ? { next: 'reload' } : { next: 'app' }
  return { next: 'wait' }
}

export function percentDone(status: SetupStatus): number {
  if (status.state === 'starting') return 100
  if (!status.total_bytes) return 0
  return Math.min(100, Math.floor((status.done_bytes * 100) / status.total_bytes))
}

/** As the launcher writes sizes: 820 KB, 31 MB, 2.2 GB. */
export function formatBytes(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`
  if (bytes >= 1024 ** 2) return `${Math.round(bytes / 1024 ** 2)} MB`
  return `${Math.round(bytes / 1024)} KB`
}

export function formatTimeLeft(seconds: number | null): string {
  if (seconds === null) return 'Working out the time left…'
  if (seconds < 60) return 'Less than a minute left'
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return `About ${minutes} ${minutes === 1 ? 'minute' : 'minutes'} left`
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  const hourText = `${hours} ${hours === 1 ? 'hour' : 'hours'}`
  return rest ? `About ${hourText} ${rest} min left` : `About ${hourText} left`
}

export function retryText(trouble: string | null): string {
  if (trouble === 'busy') return 'The server is busy. Trying again…'
  if (trouble === 'network') return 'Connection dropped. Trying again…'
  return 'Trying again…'
}
