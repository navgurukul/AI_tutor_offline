import { useEffect, useRef, type RefObject } from 'react'

// Eyes that follow the pointer (MOTION.md 3.3 and 4.4). The pointer is read
// in one listener and applied in one animation frame for every pair of eyes
// on screen, straight to the element: React never re-renders on a move.

export type GazeOptions = {
  // How far the eyes move at most, in the drawing's own units.
  ampX: number
  ampY: number
  // How far from the eyes, in px, the pointer has to be for the full move.
  reach: number
  // Only follow while the pointer is over this element. Elsewhere the eyes
  // look straight ahead.
  area?: RefObject<Element | null>
  // Off: look straight ahead.
  active?: boolean
  // Look at this point (client px) instead of the pointer, while it gives one.
  target?: () => { x: number; y: number } | null
  // Hold the eyes here, in the drawing's units, whatever the pointer does.
  fixed?: { dx: number; dy: number }
  // Follow the pointer instead, whatever `fixed` or `target` say, while it
  // is within this many px of the eyes.
  near?: number
}

type Watcher = { eyes: RefObject<SVGGElement | null>; options: RefObject<GazeOptions> }

const watchers = new Set<Watcher>()
let pointer: { x: number; y: number } | null = null
let frame = 0

const clamp = (value: number) => Math.max(-1, Math.min(1, value))
const still = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches

const inside = (element: Element, x: number, y: number) => {
  const box = element.getBoundingClientRect()
  return x >= box.left && x <= box.right && y >= box.top && y <= box.bottom
}

function look(watcher: Watcher) {
  const eyes = watcher.eyes.current
  if (!eyes) return
  const { ampX, ampY, reach, area, active = true, target, fixed, near } = watcher.options.current
  let dx = 0
  let dy = 0
  // The middle of the eyes, measured where they are drawn now.
  const box = eyes.getBoundingClientRect()
  const middle = { x: box.left + box.width / 2, y: box.top + box.height / 2 }
  const close = near !== undefined && pointer !== null && Math.hypot(pointer.x - middle.x, pointer.y - middle.y) < near
  const point = active && !still() ? (close ? pointer : (target?.() ?? (fixed ? null : pointer))) : null
  if (active && fixed && !point) {
    dx = fixed.dx
    dy = fixed.dy
  } else if (point && (!area || target || close || (area.current && inside(area.current, point.x, point.y)))) {
    dx = clamp((point.x - middle.x) / reach) * ampX
    dy = clamp((point.y - middle.y) / reach) * ampY
  }
  eyes.style.transform = dx === 0 && dy === 0 ? '' : `translate(${dx.toFixed(2)}px, ${dy.toFixed(2)}px)`
  if (dx === 0 && dy === 0) {
    eyes.removeAttribute('transform')
  } else {
    eyes.setAttribute('transform', `translate(${dx.toFixed(2)} ${dy.toFixed(2)})`)
  }
}

function schedule() {
  if (frame) return
  frame = requestAnimationFrame(() => {
    frame = 0
    watchers.forEach(look)
  })
}

function onMove(event: PointerEvent | MouseEvent) {
  pointer = { x: event.clientX, y: event.clientY }
  schedule()
}

// The pointer left the window: everyone looks ahead again.
function onOut(event: PointerEvent | MouseEvent) {
  if (event.relatedTarget) return
  pointer = null
  schedule()
}

export function useGaze(eyes: RefObject<SVGGElement | null>, options: GazeOptions) {
  const latest = useRef(options)
  // A change of state (say, the tutor starts listening) moves the eyes at
  // once, without waiting for the pointer to move.
  useEffect(() => {
    latest.current = options
    schedule()
  })

  useEffect(() => {
    const watcher = { eyes, options: latest }
    if (watchers.size === 0) {
      window.addEventListener('pointermove', onMove, { passive: true })
      window.addEventListener('mousemove', onMove, { passive: true })
      document.addEventListener('pointerout', onOut)
    }
    watchers.add(watcher)
    schedule()
    return () => {
      watchers.delete(watcher)
      if (watchers.size === 0) {
        window.removeEventListener('pointermove', onMove)
        window.removeEventListener('mousemove', onMove)
        document.removeEventListener('pointerout', onOut)
      }
    }
  }, [eyes])
}
