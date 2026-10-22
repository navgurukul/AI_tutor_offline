import type { CSSProperties } from 'react'
import styles from './SpeechBubble.module.css'

// What the mascot says, popping from its side (MOTION.md 5.3). The parent
// places it; a new `key` replays the pop.
export default function SpeechBubble({ children, className, style }: { children: string; className?: string; style?: CSSProperties }) {
  return (
    <p className={[styles.bubble, 'body', className].filter(Boolean).join(' ')} style={style} role="status" data-inspect="SpeechBubble">
      {children}
    </p>
  )
}
