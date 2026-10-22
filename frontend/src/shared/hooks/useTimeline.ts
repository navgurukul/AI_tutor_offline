import { useCallback, useEffect, useRef } from 'react'

// Timers for a motion sequence. Each one has a name, so starting it again
// replaces the last; all of them stop when the component goes.
export function useTimeline() {
  const timers = useRef(new Map<string, number>())

  useEffect(() => {
    const all = timers.current
    return () => {
      all.forEach((timer) => window.clearTimeout(timer))
      all.clear()
    }
  }, [])

  const at = useCallback((ms: number, run: () => void, name: string = `t${Math.random()}`) => {
    window.clearTimeout(timers.current.get(name))
    timers.current.set(
      name,
      window.setTimeout(() => {
        timers.current.delete(name)
        run()
      }, ms),
    )
  }, [])

  const cancel = useCallback((name: string) => {
    window.clearTimeout(timers.current.get(name))
    timers.current.delete(name)
  }, [])

  return { at, cancel }
}

// Reduced motion: sequences skip to their end with fades only (MOTION.md 8).
export const reducedMotion = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches
