import { useEffect, useState } from 'react'
import { getSystemInfo } from '../../api/endpoints/system'
import styles from './AppVersion.module.css'

// Asked once per window: the version cannot change while the app runs. A failed request is
// forgotten, so the next screen that shows the version asks again.
let request: Promise<string | null> | null = null

function appVersion(): Promise<string | null> {
  request ??= getSystemInfo().then(
    (info) => info.app_version,
    () => {
      request = null
      return null
    },
  )
  return request
}

/** "Version 0.1.0+e612ab0", so a tester can say which build they used. Nothing until it is known. */
export default function AppVersion({ className }: { className?: string }) {
  const [version, setVersion] = useState<string | null>(null)

  useEffect(() => {
    let shown = true
    void appVersion().then((value) => {
      if (shown) setVersion(value)
    })
    return () => {
      shown = false
    }
  }, [])

  if (!version) return null
  return <p className={['caption', styles.version, className].filter(Boolean).join(' ')}>Version {version}</p>
}
