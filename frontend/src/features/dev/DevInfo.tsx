import { RefreshCw, X } from 'lucide-react'
import { useCallback, useEffect, useId, useRef, useState, useSyncExternalStore } from 'react'
import { getSystemInfo } from '../../api/endpoints/system'
import type { SystemInfo } from '../../api/types'
import IconButton from '../../shared/components/IconButton'
import { latestEngine, subscribeEngine } from '../voice/lastEngine'
import { hindiOnDeviceSpeech, onDeviceSpeech, type OnDeviceStatus } from '../voice/onDeviceSpeech'
import { devInfoSections } from './devInfoSections'
import styles from './DevInfo.module.css'

// For developers testing a build: a tab at the top right that opens which engine took the last
// dictation, whether Chrome's language pack is ready, which models the backend runs and whether
// the browser is online. Development builds only; ScreenLayout loads it behind
// import.meta.env.DEV, so a built app does not contain it.
export default function DevInfo() {
  const [open, setOpen] = useState(false)
  const [online, setOnline] = useState(() => navigator.onLine)
  const [info, setInfo] = useState<SystemInfo | null>(null)
  const [failure, setFailure] = useState<string>()
  const [pack, setPack] = useState<OnDeviceStatus | null>(null)
  const [hindiPack, setHindiPack] = useState<OnDeviceStatus | null>(null)
  const lastDictation = useSyncExternalStore(subscribeEngine, latestEngine)
  const request = useRef(0)
  const root = useRef<HTMLDivElement>(null)
  const tab = useRef<HTMLButtonElement>(null)
  const panelId = useId()
  const titleId = useId()

  useEffect(() => {
    const update = () => setOnline(navigator.onLine)
    window.addEventListener('online', update)
    window.addEventListener('offline', update)
    return () => {
      window.removeEventListener('online', update)
      window.removeEventListener('offline', update)
    }
  }, [])

  // Asked on every open and on Ask again: a restarted backend may run other models, and the pack
  // may have finished downloading.
  const load = useCallback(() => {
    const current = ++request.current
    setInfo(null)
    setFailure(undefined)
    setPack(null)
    setHindiPack(null)
    void onDeviceSpeech.status().then((status) => {
      if (request.current === current) setPack(status)
    })
    void hindiOnDeviceSpeech.status().then((status) => {
      if (request.current === current) setHindiPack(status)
    })
    getSystemInfo().then(
      (value) => {
        if (request.current === current) setInfo(value)
      },
      (error: unknown) => {
        if (request.current === current) setFailure(error instanceof Error ? error.message : 'No answer')
      },
    )
  }, [])

  useEffect(() => {
    if (open) load()
  }, [open, load])

  // Escape, or a click anywhere else, closes it.
  useEffect(() => {
    if (!open) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      setOpen(false)
      tab.current?.focus()
    }
    const onPointerDown = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('keydown', onKeyDown)
    document.addEventListener('pointerdown', onPointerDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.removeEventListener('pointerdown', onPointerDown)
    }
  }, [open])

  return (
    <div ref={root} className={styles.root} data-inspect="DevInfo">
      <button
        ref={tab}
        type="button"
        className={`label ${styles.tab}`}
        aria-expanded={open}
        aria-controls={panelId}
        title="Dictation, models and network (development builds only)"
        onClick={() => setOpen((value) => !value)}
      >
        <span className={online ? `${styles.dot} ${styles.online}` : styles.dot} aria-hidden="true" />
        Dev
      </button>
      {open && (
        <section id={panelId} className={styles.panel} role="dialog" aria-labelledby={titleId}>
          <header className={styles.header}>
            <h2 id={titleId} className={`label ${styles.title}`}>
              Developer info
            </h2>
            <IconButton label="Ask again" onClick={load}>
              <RefreshCw aria-hidden="true" />
            </IconButton>
            <IconButton label="Close" onClick={() => setOpen(false)}>
              <X aria-hidden="true" />
            </IconButton>
          </header>
          {devInfoSections(info, online, failure, {
            last: lastDictation,
            pack,
            hindiPack,
            disabledBy: onDeviceSpeech.disabledBy,
          }).map((section) => (
            <section key={section.title} className={styles.section}>
              <h3 className={`caption ${styles.sectionTitle}`}>{section.title}</h3>
              <dl className={styles.rows}>
                {section.rows.map((row) => (
                  <div key={row.label} className={styles.row}>
                    <dt className="caption">{row.label}</dt>
                    <dd className={styles.detail}>
                      <span className={[styles.value, row.tone && styles[row.tone]].filter(Boolean).join(' ')}>
                        {row.value}
                      </span>
                      {row.note && <span className={`caption ${styles.note}`}>{row.note}</span>}
                    </dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
          {info && (
            <p className={`caption ${styles.version}`}>
              Version {info.app_version}
              {info.packaged ? ', packaged' : ''}
            </p>
          )}
        </section>
      )}
    </div>
  )
}
