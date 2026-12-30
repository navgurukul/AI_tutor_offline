import { BookX } from 'lucide-react'
import styles from './NotFromBooksLine.module.css'

// In place of SourceLine: the online model was sent textbook pages and said it used none (#139).
export default function NotFromBooksLine() {
  return (
    <p className={`text-sm ${styles.notFromBooks}`} data-inspect="NotFromBooks">
      <BookX aria-hidden="true" />
      Not from your textbook. Check it with your book or teacher.
    </p>
  )
}
