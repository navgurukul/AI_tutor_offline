import styles from '../pages/CreateProfilePage.module.css';

// A face on a book: it blinks, but never follows the pointer (MOTION.md 6).
function Face({ x, y, delay }: { x: number; y: number; delay: number }) {
  return (
    <g transform={`translate(${x} ${y})`}>
      <g className={styles.faceEyes} style={{ animationDelay: `${delay}ms` }}>
        <rect x="-12" y="-8" width="8" height="14" rx="4" fill="var(--ink)" />
        <rect x="4" y="-8" width="8" height="14" rx="4" fill="var(--ink)" />
        <circle cx="-9.5" cy="-4.5" r="1.6" fill="var(--white)" />
        <circle cx="6.5" cy="-4.5" r="1.6" fill="var(--white)" />
      </g>
      <path d="M-6 10 Q0 15 6 10" fill="none" stroke="var(--ink)" strokeWidth="3" strokeLinecap="round" />
    </g>
  )
}

// The two flat stacks of books that rise from behind the mascot on the
// class step (MOTION.md 5.5), with the class on the top books. Flat
// drawings; the darker shades are drawing colours, not tokens.
export default function ClassBooks({ classNum, shown, bump }: { classNum?: number; shown: boolean; bump: number }) {
  const classes = [styles.books, shown && styles.booksOn, bump > 1 && (bump % 2 ? styles.bumpA : styles.bumpB)].filter(Boolean).join(' ')
  return (
    <div className={classes} aria-hidden="true">
      <svg className={`${styles.stack} ${styles.stackLeft}`} viewBox="0 0 170 190">
        <g className={`${styles.bk} ${styles.bk1}`}>
          <rect x="8" y="150" width="154" height="44" rx="10" fill="var(--blue)" />
          <rect x="24" y="150" width="12" height="44" fill="#4766D6" />
          <rect x="136" y="158" width="18" height="28" rx="5" fill="var(--blue-soft)" />
        </g>
        <g className={`${styles.bk} ${styles.bk2}`}>
          <rect x="18" y="110" width="136" height="40" rx="10" fill="var(--coral)" />
          <rect x="130" y="110" width="10" height="40" fill="#E5503F" />
          <rect x="28" y="117" width="16" height="26" rx="5" fill="#FFF1E6" />
          <Face x={86} y={128} delay={-1600} />
        </g>
        <g className={`${styles.bk} ${styles.bk3}`}>
          <g>
            <rect x="4" y="68" width="150" height="42" rx="10" fill="var(--green)" />
            <rect x="22" y="76" width="112" height="26" rx="6" fill="var(--white)" />
            <text className={styles.bookLabel} x="78" y="95" textAnchor="middle">
              Maths {classNum}
            </text>
          </g>
        </g>
      </svg>
      <svg className={`${styles.stack} ${styles.stackRight}`} viewBox="0 0 170 190">
        <g className={`${styles.bk} ${styles.bk1}`}>
          <rect x="8" y="150" width="154" height="44" rx="10" fill="var(--orange)" />
          <rect x="134" y="150" width="12" height="44" fill="#E06A00" />
          <rect x="18" y="158" width="18" height="28" rx="5" fill="var(--orange-soft)" />
        </g>
        <g className={`${styles.bk} ${styles.bk2}`}>
          <rect x="14" y="110" width="140" height="40" rx="10" fill="var(--green)" />
          <rect x="30" y="110" width="10" height="40" fill="#559A00" />
          <rect x="132" y="117" width="12" height="26" rx="5" fill="var(--green-soft)" />
        </g>
        <g className={`${styles.bk} ${styles.bk3}`}>
          <g>
            <rect x="10" y="68" width="152" height="42" rx="10" fill="var(--blue)" />
            <rect x="28" y="76" width="116" height="26" rx="6" fill="var(--white)" />
            <text className={styles.bookLabel} x="86" y="95" textAnchor="middle">
              Science {classNum}
            </text>
          </g>
        </g>
      </svg>
    </div>
  )
}
